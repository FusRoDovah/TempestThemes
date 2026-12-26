"""The shared Tempest theme folder and configuration.

Layout (Windows: %APPDATA%\\Tempest, elsewhere ~/.config/tempest; override with TEMPEST_DIR):

    themes/<id>/theme.json + motif.svg + backdrop.*   built-in copies, custom and imported themes
    history/<id>/<stamp>.tempest-theme   earlier saved versions of custom themes (newest 20)
    history/<id>/pictures/<sha256>.*     their background pictures, each kept once
    theme-config.json                    mode, global theme, per-app settings
    last-good/<app>/theme.json + motif.svg + backdrop.*   each app's last theme that loaded correctly

No app owns this folder. Whichever Tempest app starts first creates it; every app may
read and write it. If it is missing or broken, an app falls back to its last good theme,
then to the themes bundled with this package. TempestHome is never required.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

from .motif import MotifError, check_motif, load_allowlist
from .paths import data_dir
from .picture import FILES as BACKDROP_FILES
from .picture import MAX_BACKDROP_BYTES, PictureError, check_picture, data_url, read_picture
from .validate import Theme, ThemeError, load_theme, validate_theme, without_lost_picture

CONFIG_VERSION = 1
MODES = ("global-with-overrides", "global", "individual")
DEFAULT_MODE = "global-with-overrides"
DEFAULT_THEME = "default"
MAX_THEME_FILE_BYTES = 512 * 1024  # a theme file without a background picture
MAX_IMPORT_BYTES = MAX_THEME_FILE_BYTES + (MAX_BACKDROP_BYTES + 2) // 3 * 4  # with one, as base64
HISTORY_KEEP = 20
_STAMP = re.compile(r"^\d{8}T\d{12}Z$")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_APP_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_PICTURE_NAME = re.compile(r"^[0-9a-f]{64}\.(png|jpg|webp)$")


class StoreError(RuntimeError):
    pass


# --- locations ------------------------------------------------------------------

def store_dir() -> Path:
    override = os.environ.get("TEMPEST_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "Tempest"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "tempest"


def bundled_themes_dir() -> Path:
    return data_dir() / "themes"


def known_apps() -> list[dict]:
    return json.loads((data_dir() / "schema" / "apps.json").read_text(encoding="utf-8"))["apps"]


def _semver(v: str) -> tuple[int, int, int]:
    try:
        a, b, c = (int(x) for x in v.split("."))
        return a, b, c
    except (ValueError, AttributeError):
        return (0, 0, 0)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- file safety ------------------------------------------------------------------

def _atomic_write(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content.encode("utf-8") if isinstance(content, str) else content)
            fh.flush()
            os.fsync(fh.fileno())
        for attempt in range(20):  # Windows: a reader may briefly hold the file open
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.05 * (attempt + 1))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


@contextmanager
def _lock(root: Path, timeout: float = 5.0) -> Iterator[None]:
    """A simple cross-process lock so two apps never write the config at the same moment."""
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".lock"
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 30:  # left behind by a crashed app
                    lock.unlink()
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() > deadline:
                raise StoreError("the Tempest theme folder is busy; try again")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.unlink()
        except FileNotFoundError:
            pass


# --- config -------------------------------------------------------------------------

def default_config() -> dict:
    return {"configVersion": CONFIG_VERSION, "mode": DEFAULT_MODE, "global": DEFAULT_THEME,
            "apps": {}, "recent": [], "favorites": []}


def normalize_config(raw: object) -> dict:
    """Return a clean config. Unknown or invalid parts are dropped, never fatal."""
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg
    if raw.get("mode") in MODES:
        cfg["mode"] = raw["mode"]
    if isinstance(raw.get("global"), str) and _ID.match(raw["global"]):
        cfg["global"] = raw["global"]
    apps = raw.get("apps")
    if isinstance(apps, dict):
        for app_id, entry in apps.items():
            if not (isinstance(app_id, str) and _APP_ID.match(app_id) and isinstance(entry, dict)):
                continue
            clean = {}
            if isinstance(entry.get("theme"), str) and _ID.match(entry["theme"]):
                clean["theme"] = entry["theme"]
            if isinstance(entry.get("override"), bool):
                clean["override"] = entry["override"]
            cfg["apps"][app_id] = clean
    for key, limit in (("recent", 20), ("favorites", 200)):
        items = raw.get(key)
        if isinstance(items, list):
            cfg[key] = [t for t in items if isinstance(t, str) and _ID.match(t)][:limit]
    for key in ("updatedAt", "updatedBy"):
        if isinstance(raw.get(key), str):
            cfg[key] = raw[key][:64]
    return cfg


def assigned_theme_id(cfg: dict, app_id: str) -> tuple[str, str]:
    """Which theme an app should use, and why. Precedence: override > global > app default."""
    entry = cfg["apps"].get(app_id, {})
    mode = cfg["mode"]
    if mode == "global":
        return cfg["global"], "global"
    if mode == "individual":
        if "theme" in entry:
            return entry["theme"], "individual"
        return DEFAULT_THEME, "app-default"
    if entry.get("override") and "theme" in entry:
        return entry["theme"], "override"
    return cfg["global"], "global"


@dataclass
class Resolved:
    theme: Theme
    motif_svg: str | None
    source: str          # "store", "last-good" or "bundled"
    reason: str          # "global", "override", "individual", "app-default" or a fallback note
    requested: str       # the theme id the config asked for
    backdrop_file: Path | None = None  # the theme's background picture, if it has one

    def backdrop_data_url(self) -> str | None:
        """The background picture as a data: URL for the app's page (TempestTheme.apply's backdropSrc)."""
        if self.backdrop_file is None:
            return None
        try:
            return data_url(read_picture(self.backdrop_file))
        except (OSError, PictureError):
            return None


def _backdrop_name(data: dict) -> str | None:
    backdrop = data.get("backdrop")
    return backdrop["file"] if isinstance(backdrop, dict) else None


def _decode_picture(text: object, file: str) -> bytes:
    """A background picture carried as base64 in a theme file, checked."""
    if not isinstance(text, str) or len(text) > (MAX_BACKDROP_BYTES + 2) // 3 * 4:
        raise ThemeError("theme names a background picture but the file does not contain it")
    try:
        raw = base64.b64decode(text, validate=True)
        check_picture(raw, file)
    except (binascii.Error, ValueError) as exc:
        raise ThemeError(f"background picture: {exc}") from exc
    return raw


class ThemeStore:
    """Access to the shared folder for one app."""

    def __init__(self, app_id: str, root: Path | None = None):
        if not _APP_ID.match(app_id):
            raise ValueError("app id must be lowercase letters, digits and dashes")
        self.app_id = app_id
        self.root = Path(root) if root else store_dir()

    # paths
    @property
    def themes_dir(self) -> Path:
        return self.root / "themes"

    @property
    def config_path(self) -> Path:
        return self.root / "theme-config.json"

    def _last_good_dir(self) -> Path:
        return self.root / "last-good" / self.app_id

    # setup -------------------------------------------------------------------------
    def ensure(self) -> None:
        """Create the folder if needed and refresh built-in themes. Never touches custom themes."""
        try:
            with _lock(self.root):
                self.themes_dir.mkdir(parents=True, exist_ok=True)
                for src in sorted(bundled_themes_dir().iterdir()):
                    if src.is_dir():
                        self._refresh_builtin(src)
                if not self.config_path.exists():
                    self._write_config(default_config())
        except (OSError, StoreError):
            # A read-only or broken folder must never stop an app from starting.
            pass

    def _refresh_builtin(self, src: Path) -> None:
        bundled = json.loads((src / "theme.json").read_text(encoding="utf-8"))
        dest = self.themes_dir / src.name
        if dest.exists():
            try:
                current = json.loads((dest / "theme.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                current = None
            if isinstance(current, dict) and not current.get("builtIn"):
                return  # a user theme with this id: leave it alone
            if isinstance(current, dict) and _semver(current.get("version", "")) >= _semver(bundled["version"]):
                return  # already this version or newer (another app shipped a newer pack)
        tmp = self.themes_dir / f".tmp-{src.name}"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(tmp, dest)

    # config ----------------------------------------------------------------------------
    def read_config(self) -> dict:
        try:
            return normalize_config(json.loads(self.config_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return default_config()

    def _write_config(self, cfg: dict) -> None:
        cfg = normalize_config(cfg)
        cfg["updatedAt"] = _now()
        cfg["updatedBy"] = self.app_id
        _atomic_write(self.config_path, json.dumps(cfg, indent=2) + "\n")

    def update_config(self, change: Callable[[dict], None]) -> dict:
        """Read, change and write the config under the lock."""
        with _lock(self.root):
            cfg = self.read_config()
            change(cfg)
            self._write_config(cfg)
            return self.read_config()

    def set_mode(self, mode: str) -> dict:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        return self.update_config(lambda c: c.__setitem__("mode", mode))

    def set_global(self, theme_id: str) -> dict:
        self._require_theme(theme_id)
        def change(c):
            c["global"] = theme_id
            _touch_recent(c, theme_id)
        return self.update_config(change)

    def set_app_theme(self, theme_id: str | None, app_id: str | None = None, override: bool = True) -> dict:
        """Give an app its own theme (override=True), or follow the global theme again (theme_id=None)."""
        target = app_id or self.app_id
        if theme_id is not None:
            self._require_theme(theme_id)
        def change(c):
            entry = c["apps"].setdefault(target, {})
            if theme_id is None:
                entry["override"] = False
            else:
                entry["theme"] = theme_id
                entry["override"] = override
                _touch_recent(c, theme_id)
        return self.update_config(change)

    # themes ------------------------------------------------------------------------------
    def list_themes(self) -> list[Theme]:
        """Every valid theme in the shared folder (invalid ones are skipped)."""
        out = []
        if self.themes_dir.is_dir():
            for folder in sorted(self.themes_dir.iterdir()):
                if folder.is_dir() and not folder.name.startswith("."):
                    try:
                        out.append(load_theme(folder))
                    except (ThemeError, OSError, ValueError):
                        continue
        return out

    def _require_theme(self, theme_id: str) -> None:
        if not _ID.match(theme_id):
            raise ValueError("invalid theme id")
        folder = self.themes_dir / theme_id
        if not folder.is_dir() and not (bundled_themes_dir() / theme_id).is_dir():
            raise ValueError(f"unknown theme {theme_id!r}")

    def resolve(self) -> Resolved:
        """The theme this app should show right now, with safe fallbacks."""
        cfg = self.read_config()
        wanted, reason = assigned_theme_id(cfg, self.app_id)
        for folder, source in ((self.themes_dir / wanted, "store"), (bundled_themes_dir() / wanted, "bundled")):
            resolved = self._try(folder, source, reason, wanted)
            if resolved:
                self._save_last_good(resolved)
                return resolved
        resolved = self._try(self._last_good_dir(), "last-good",
                             f"'{wanted}' is unavailable; using the last theme that worked", wanted, by_id=False)
        if resolved:
            return resolved
        return self._try(bundled_themes_dir() / DEFAULT_THEME, "bundled",
                         f"'{wanted}' is unavailable; using Default", wanted)  # type: ignore[return-value]

    def _try(self, folder: Path, source: str, reason: str, wanted: str, by_id: bool = True) -> Resolved | None:
        """by_id: the folder must be named after the theme (true everywhere except last-good/<app>)."""
        try:
            theme = load_theme(folder) if by_id else self._load_last_good(folder)
        except (ThemeError, OSError, ValueError):
            return None
        motif = None
        if theme.data.get("motif"):
            motif = (folder / "motif.svg").read_text(encoding="utf-8")
        picture = _backdrop_name(theme.data)
        return Resolved(theme=theme, motif_svg=motif, source=source, reason=reason, requested=wanted,
                        backdrop_file=folder / picture if picture else None)

    @staticmethod
    def _load_last_good(folder: Path) -> Theme:
        data = without_lost_picture(json.loads((folder / "theme.json").read_text(encoding="utf-8")), folder)
        animations = validate_theme(data, folder)
        return Theme(data=data, folder=folder, animations=animations)

    def _save_last_good(self, resolved: Resolved) -> None:
        try:
            dest = self._last_good_dir()
            current = dest / "theme.json"
            text = json.dumps(resolved.theme.data, indent=2, ensure_ascii=False) + "\n"
            picture = resolved.backdrop_file.read_bytes() if resolved.backdrop_file else None
            name = resolved.backdrop_file.name if resolved.backdrop_file else None
            same_text = current.exists() and current.read_text(encoding="utf-8") == text
            same_picture = picture is None or ((dest / name).is_file() and (dest / name).read_bytes() == picture)
            if same_text and same_picture:
                return
            if picture is not None:  # the picture first: theme.json names it
                _atomic_write(dest / name, picture)
            _atomic_write(current, text)
            if resolved.motif_svg is not None:
                _atomic_write(dest / "motif.svg", resolved.motif_svg)
            for other in BACKDROP_FILES:
                if other != name:
                    (dest / other).unlink(missing_ok=True)
        except OSError:
            pass

    # import / export ------------------------------------------------------------------------
    def export_theme(self, theme_id: str, dest_file: Path) -> Path:
        """Write a portable .tempest-theme file (one JSON file: motif as text, background picture as base64)."""
        folder = self.themes_dir / theme_id
        if not folder.is_dir():
            folder = bundled_themes_dir() / theme_id
        theme = load_theme(folder)
        data = dict(theme.data)
        data.pop("builtIn", None)
        data.pop("$schema", None)
        if data.get("motif"):
            data["motifSvg"] = (folder / "motif.svg").read_text(encoding="utf-8")
        picture = _backdrop_name(data)
        if picture:
            data["backdropImage"] = base64.b64encode((folder / picture).read_bytes()).decode("ascii")
        payload = {"tempestThemeFile": 1, "theme": data}
        _atomic_write(Path(dest_file), json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return Path(dest_file)

    def import_theme(self, src_file: Path) -> Theme:
        """Validate a .tempest-theme file and add it to the shared folder. Never executes anything."""
        raw = Path(src_file).read_bytes()
        if len(raw) > MAX_IMPORT_BYTES:
            raise ThemeError("theme file is larger than allowed")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ThemeError("not a Tempest theme file") from exc
        if not isinstance(payload, dict) or payload.get("tempestThemeFile") != 1 or not isinstance(payload.get("theme"), dict):
            raise ThemeError("not a Tempest theme file (or an unsupported version)")
        data = dict(payload["theme"])
        motif_svg = data.pop("motifSvg", None)
        picture_text = data.pop("backdropImage", None)
        data["builtIn"] = False
        if picture_text is None and isinstance(data.get("backdrop"), dict):
            data.pop("backdrop")  # exported by an app that did not know pictures: keep the rest
        if len(raw) > MAX_THEME_FILE_BYTES and not isinstance(picture_text, str):
            raise ThemeError("theme file is larger than allowed")
        if data.get("motif"):
            if not isinstance(motif_svg, str) or len(motif_svg.encode("utf-8")) > MAX_THEME_FILE_BYTES:
                raise ThemeError("theme names a motif but the file does not contain it")
            allow = load_allowlist(str(data_dir() / "schema" / "motif-allowlist.json"))
            try:
                check_motif(motif_svg, allow)
            except MotifError as exc:
                raise ThemeError(str(exc)) from exc
        validate_theme(data)
        picture_name = _backdrop_name(data)
        picture = _decode_picture(picture_text, picture_name) if picture_name else None

        with _lock(self.root):
            data["id"] = self._free_id(data["id"])
            dest = self.themes_dir / data["id"]
            tmp = self.themes_dir / f".tmp-{data['id']}"
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            (tmp / "theme.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            if motif_svg is not None and data.get("motif"):
                (tmp / "motif.svg").write_text(motif_svg, encoding="utf-8")
            if picture is not None:
                (tmp / picture_name).write_bytes(picture)
            try:
                load_theme_as(tmp, data["id"])
            except ThemeError:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            os.replace(tmp, dest)
        return load_theme(dest)

    # saving (theme editors) -----------------------------------------------------------------
    @property
    def history_dir(self) -> Path:
        return self.root / "history"

    def new_theme_id(self, name: str) -> str:
        """A free id made from a theme name, for a theme that does not exist yet."""
        slug = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:56] or "theme"
        return self._free_id(slug)

    def save_theme(self, data: dict, motif_svg: str | None = None,
                   backdrop: bytes | str | Path | None = None) -> Theme:
        """Write a custom theme: a new one, or a new version of the custom theme with the same id.

        Built-in themes are never changed; save a copy with another id instead. The theme is
        validated (and its motif checked against the allowlist) before anything is written,
        then swapped in whole, so other apps never see half a theme. The replaced version is
        kept in history/<id>/.

        backdrop is the background picture (bytes or a file path) when data has a "backdrop".
        Leave it out to keep the picture the saved theme already has, for example when only
        its opacity changed. A new picture's file name is set from its type (backdrop.png, .jpg, .webp).
        """
        if not isinstance(data, dict):
            raise ThemeError("theme must be a JSON object")
        data = dict(data)
        data.pop("$schema", None)
        data.pop("motifSvg", None)
        data.pop("backdropImage", None)
        data["builtIn"] = False
        validate_theme(data)
        if data.get("motif"):
            if not isinstance(motif_svg, str):
                raise ThemeError("theme names a motif but none was given")
            if len(motif_svg.encode("utf-8")) > MAX_THEME_FILE_BYTES:
                raise ThemeError("motif is larger than allowed")
            try:
                check_motif(motif_svg, load_allowlist(str(data_dir() / "schema" / "motif-allowlist.json")))
            except MotifError as exc:
                raise ThemeError(str(exc)) from exc
        theme_id = data["id"]
        if (bundled_themes_dir() / theme_id).exists():
            raise ThemeError("built-in themes cannot be changed; save a copy under another name")
        picture_name = _backdrop_name(data)
        picture = None
        if picture_name:
            kept = None
            try:
                if backdrop is None:
                    kept = self.themes_dir / theme_id / picture_name
                    if not kept.is_file():
                        raise ThemeError("theme names a background picture but none was given")
                    backdrop = kept
                picture = read_picture(backdrop)
                if backdrop is kept:
                    check_picture(picture, picture_name)
                else:  # a new picture: its file is named after its type
                    picture_name = check_picture(picture)
                    data["backdrop"] = dict(data["backdrop"], file=picture_name)
            except (OSError, PictureError) as exc:
                raise ThemeError(f"background picture: {exc}") from exc

        with _lock(self.root):
            self.themes_dir.mkdir(parents=True, exist_ok=True)
            dest = self.themes_dir / theme_id
            if dest.exists():
                try:
                    current = json.loads((dest / "theme.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    current = None
                if isinstance(current, dict) and current.get("builtIn"):
                    raise ThemeError("built-in themes cannot be changed; save a copy under another name")
            tmp = self.themes_dir / f".tmp-{theme_id}"
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            (tmp / "theme.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            if data.get("motif"):
                (tmp / "motif.svg").write_text(motif_svg, encoding="utf-8")
            if picture is not None:
                (tmp / picture_name).write_bytes(picture)
            try:
                load_theme_as(tmp, theme_id)
            except ThemeError:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
            if dest.exists():
                self._keep_version(dest)
                old = self.themes_dir / f".old-{theme_id}"
                shutil.rmtree(old, ignore_errors=True)
                os.replace(dest, old)
                os.replace(tmp, dest)
                shutil.rmtree(old, ignore_errors=True)
            else:
                os.replace(tmp, dest)
        return load_theme(dest)

    def _keep_version(self, folder: Path) -> None:
        try:
            theme = load_theme(folder)
        except (ThemeError, OSError, ValueError):
            return  # a broken version is not worth keeping
        data = dict(theme.data)
        data.pop("builtIn", None)
        data.pop("$schema", None)
        if data.get("motif"):
            data["motifSvg"] = (folder / "motif.svg").read_text(encoding="utf-8")
        target = self.history_dir / theme.id
        target.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond:06d}Z"
        payload = {"tempestThemeFile": 1, "savedAt": now.isoformat(timespec="seconds").replace("+00:00", "Z"), "theme": data}
        picture_name = _backdrop_name(data)
        if picture_name:  # kept once in pictures/, however many versions use it
            raw = (folder / picture_name).read_bytes()
            kept = f"{hashlib.sha256(raw).hexdigest()}{Path(picture_name).suffix}"
            if not (target / "pictures" / kept).is_file():
                _atomic_write(target / "pictures" / kept, raw)
            payload["backdropPicture"] = kept
        _atomic_write(target / f"{stamp}.tempest-theme", json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        for old in sorted(target.glob("*.tempest-theme"))[:-HISTORY_KEEP]:
            old.unlink(missing_ok=True)
        self._prune_pictures(target)

    @staticmethod
    def _prune_pictures(target: Path) -> None:
        """Remove kept pictures that no remaining version uses."""
        pictures = target / "pictures"
        if not pictures.is_dir():
            return
        used = set()
        for file in target.glob("*.tempest-theme"):
            try:
                used.add(json.loads(file.read_text(encoding="utf-8")).get("backdropPicture"))
            except (OSError, ValueError, AttributeError):
                return  # unsure what is used: keep everything
        for picture in pictures.iterdir():
            if picture.name not in used:
                picture.unlink(missing_ok=True)

    def theme_history(self, theme_id: str) -> list[dict]:
        """Earlier saved versions of a custom theme, newest first."""
        if not _ID.match(theme_id):
            raise ValueError("invalid theme id")
        folder = self.history_dir / theme_id
        out = []
        for file in sorted(folder.glob("*.tempest-theme"), reverse=True) if folder.is_dir() else []:
            try:
                payload = json.loads(file.read_text(encoding="utf-8"))
                theme = payload["theme"]
                out.append({"version": file.stem, "savedAt": payload.get("savedAt"), "name": theme.get("name"),
                            "themeVersion": theme.get("version"), "hasBackdrop": bool(theme.get("backdrop"))})
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return out

    def read_version(self, theme_id: str, version: str) -> tuple[dict, str | None]:
        """An earlier saved version, checked like an import: (theme data, motif SVG text or None)."""
        if not _ID.match(theme_id) or not isinstance(version, str) or not _STAMP.match(version):
            raise ValueError("invalid theme version")
        file = self.history_dir / theme_id / f"{version}.tempest-theme"
        try:
            payload = json.loads(file.read_text(encoding="utf-8"))
            data = dict(payload["theme"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ThemeError("this saved version cannot be read") from exc
        motif_svg = data.pop("motifSvg", None)
        data["builtIn"] = False
        if "backdropPicture" not in payload:
            data.pop("backdrop", None)  # saved by an older app, which did not keep the picture
        validate_theme(data)
        if data["id"] != theme_id:
            raise ThemeError("this saved version belongs to another theme")
        return data, motif_svg

    def version_backdrop(self, theme_id: str, version: str) -> bytes | None:
        """The background picture of an earlier saved version, checked, or None if it had none.

        Restoring a version with a picture: store.save_theme(data, svg, store.version_backdrop(id, version)).
        """
        data, _ = self.read_version(theme_id, version)
        name = _backdrop_name(data)
        if not name:
            return None
        try:
            payload = json.loads((self.history_dir / theme_id / f"{version}.tempest-theme").read_text(encoding="utf-8"))
            kept = payload.get("backdropPicture")
            if not isinstance(kept, str) or not _PICTURE_NAME.match(kept):
                raise ThemeError("the background picture of this saved version is missing")
            raw = read_picture(self.history_dir / theme_id / "pictures" / kept)
            check_picture(raw, name)
        except (OSError, ValueError, AttributeError) as exc:
            raise ThemeError("the background picture of this saved version cannot be read") from exc
        return raw

    def _free_id(self, wanted: str) -> str:
        """Imported themes never replace an existing theme: add -2, -3... instead."""
        if not (self.themes_dir / wanted).exists() and not (bundled_themes_dir() / wanted).exists():
            return wanted
        base = wanted[:58]
        n = 2
        while (self.themes_dir / f"{base}-{n}").exists() or (bundled_themes_dir() / f"{base}-{n}").exists():
            n += 1
        return f"{base}-{n}"

    def delete_theme(self, theme_id: str) -> None:
        """Delete a custom or imported theme. Built-in themes cannot be deleted."""
        folder = self.themes_dir / theme_id
        theme = load_theme(folder)
        if theme.data.get("builtIn"):
            raise ValueError("built-in themes cannot be deleted")
        with _lock(self.root):
            shutil.rmtree(folder)
            shutil.rmtree(self.history_dir / theme_id, ignore_errors=True)


def load_theme_as(folder: Path, theme_id: str) -> Theme:
    """Validate a theme in a temporary folder whose name differs from its id."""
    data = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
    if data.get("id") != theme_id:
        raise ThemeError("theme id mismatch")
    return Theme(data=data, folder=folder, animations=validate_theme(data, folder))


def _touch_recent(cfg: dict, theme_id: str) -> None:
    cfg["recent"] = [theme_id] + [t for t in cfg.get("recent", []) if t != theme_id][:19]


# --- live updates ---------------------------------------------------------------------------

class ConfigWatcher:
    """Calls on_change(resolved) whenever the shared config or the app's theme files change.

    Polls file modification times (no dependencies). Call start() once and stop() on exit.
    """

    def __init__(self, store: ThemeStore, on_change: Callable[[Resolved], None], interval: float = 1.0):
        self.store, self.on_change, self.interval = store, on_change, interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: tuple | None = None

    def _signature(self) -> tuple:
        cfg = self.store.read_config()
        wanted, _ = assigned_theme_id(cfg, self.store.app_id)
        parts = []
        folder = self.store.themes_dir / wanted
        for p in (self.store.config_path, folder / "theme.json", folder / "motif.svg",
                  *(folder / name for name in BACKDROP_FILES)):
            try:
                st = p.stat()
                parts.append((str(p), st.st_mtime_ns, st.st_size))
            except OSError:
                parts.append((str(p), None, None))
        return tuple(parts)

    def _run(self) -> None:
        self._last = self._signature()
        while not self._stop.wait(self.interval):
            try:
                sig = self._signature()
                if sig != self._last:
                    self._last = sig
                    self.on_change(self.store.resolve())
            except Exception:  # noqa: BLE001 - a watcher must never crash its app
                continue

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="tempest-theme-watch", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
