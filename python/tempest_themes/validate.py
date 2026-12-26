"""Validate Tempest theme files (schema version 1) without third-party dependencies.

validate_theme() raises ThemeError for anything that would make the theme unsafe or
unloadable. accessibility_report() returns readability warnings; it never changes a theme.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import colors as C
from .motif import MotifError, check_motif, load_allowlist
from .paths import data_dir
from .picture import FILES as BACKDROP_FILES
from .picture import MAX_BACKDROP_BYTES, PictureError, check_picture

SCHEMA_VERSION = 1
MAX_THEME_BYTES = 64 * 1024
COLOR_KEYS = (
    "primary", "onPrimary", "secondary", "onSecondary", "accent", "danger", "onDanger",
    "success", "warning", "background", "surfaceLowest", "surfaceLow", "surface",
    "surfaceHigh", "surfaceHighest", "onSurface", "onSurfaceVariant", "outline", "border",
)
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
BACKDROP_FITS = ("cover", "contain")
BACKDROP_POSITIONS = ("center", "top", "bottom", "left", "right", "top left", "top right", "bottom left", "bottom right")
MAX_BACKDROP_BLUR = 40
HEADER_BYTES = 256 * 1024


class ThemeError(ValueError):
    pass


@dataclass
class Theme:
    data: dict
    folder: Path
    animations: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.data["id"]


def _fonts() -> dict[str, dict]:
    registry = json.loads((data_dir() / "fonts" / "fonts.json").read_text(encoding="utf-8"))
    return {f["id"]: f for f in registry["fonts"]}


def validate_theme(data: object, folder: Path | None = None) -> list[str]:
    """Check a parsed theme.json. Returns the motif's animation classes (if any)."""
    if not isinstance(data, dict):
        raise ThemeError("theme must be a JSON object")
    if data.get("schemaVersion") != SCHEMA_VERSION:
        raise ThemeError(f"unsupported schemaVersion {data.get('schemaVersion')!r}")
    for key in ("id", "name", "version", "mode", "colors", "shape", "typography"):
        if key not in data:
            raise ThemeError(f"missing {key!r}")
    if not isinstance(data["id"], str) or not _ID.match(data["id"]):
        raise ThemeError("id must be lowercase letters, digits and dashes")
    if not isinstance(data["name"], str) or not 0 < len(data["name"]) <= 64:
        raise ThemeError("name must be 1-64 characters")
    if not isinstance(data["version"], str) or not _SEMVER.match(data["version"]):
        raise ThemeError("version must look like 1.0.0")
    for key, limit in (("author", 64), ("description", 200)):
        if key in data and (not isinstance(data[key], str) or len(data[key]) > limit):
            raise ThemeError(f"{key} must be text of at most {limit} characters")
    if data["mode"] not in ("dark", "light"):
        raise ThemeError("mode must be 'dark' or 'light'")

    cols = data["colors"]
    if not isinstance(cols, dict):
        raise ThemeError("colors must be an object")
    for key in COLOR_KEYS:
        if not C.is_color(cols.get(key)):
            raise ThemeError(f"colors.{key} must be #RRGGBB or #RRGGBBAA")
    extra = set(cols) - set(COLOR_KEYS)
    if extra:
        raise ThemeError(f"unknown colors: {sorted(extra)}")

    shape = data["shape"]
    if not isinstance(shape, dict) or set(shape) != {"roundness", "borderWidth"}:
        raise ThemeError("shape must contain exactly roundness and borderWidth")
    if type(shape["roundness"]) is not int or not 0 <= shape["roundness"] <= 20:
        raise ThemeError("shape.roundness must be a whole number 0-20")
    if type(shape["borderWidth"]) is not int or shape["borderWidth"] not in (1, 2):
        raise ThemeError("shape.borderWidth must be 1 or 2")

    typo = data["typography"]
    fonts = _fonts()
    if not isinstance(typo, dict) or set(typo) != {"heading", "body"}:
        raise ThemeError("typography must contain exactly heading and body")
    for role in ("heading", "body"):
        font = fonts.get(typo[role]) if isinstance(typo[role], str) else None
        if font is None or role not in font["roles"]:
            raise ThemeError(f"typography.{role} must be a bundled {role} font id")

    animations: list[str] = []
    motif = data.get("motif")
    if motif is not None:
        if not isinstance(motif, dict) or motif.get("file") != "motif.svg":
            raise ThemeError("motif.file must be 'motif.svg'")
        if set(motif) - {"file", "label", "opacity"}:
            raise ThemeError("motif has unknown properties")
        if "label" in motif and (not isinstance(motif["label"], str) or len(motif["label"]) > 120):
            raise ThemeError("motif.label must be text of at most 120 characters")
        op = motif.get("opacity", 1)
        if isinstance(op, bool) or not isinstance(op, (int, float)) or not 0 <= op <= 1:
            raise ThemeError("motif.opacity must be between 0 and 1")
        if folder is not None:
            svg = folder / "motif.svg"
            if not svg.is_file():
                raise ThemeError("motif.svg is missing")
            allow = load_allowlist(str(data_dir() / "schema" / "motif-allowlist.json"))
            try:
                animations = check_motif(svg.read_text(encoding="utf-8"), allow)
            except MotifError as exc:
                raise ThemeError(str(exc)) from exc
    _check_backdrop(data.get("backdrop"), folder)
    return animations


def _fraction(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and 0 <= value <= 1


def _check_backdrop(backdrop: object, folder: Path | None) -> None:
    """The optional background picture: drawn under the motif, with its own opacity, blur and darkening."""
    if backdrop is None:
        return
    if not isinstance(backdrop, dict) or backdrop.get("file") not in BACKDROP_FILES:
        raise ThemeError("backdrop.file must be backdrop.png, backdrop.jpg or backdrop.webp")
    if set(backdrop) - {"file", "label", "opacity", "blur", "dim", "fit", "position"}:
        raise ThemeError("backdrop has unknown properties")
    if "label" in backdrop and (not isinstance(backdrop["label"], str) or len(backdrop["label"]) > 120):
        raise ThemeError("backdrop.label must be text of at most 120 characters")
    for key in ("opacity", "dim"):
        if key in backdrop and not _fraction(backdrop[key]):
            raise ThemeError(f"backdrop.{key} must be between 0 and 1")
    if "blur" in backdrop and (type(backdrop["blur"]) is not int or not 0 <= backdrop["blur"] <= MAX_BACKDROP_BLUR):
        raise ThemeError(f"backdrop.blur must be a whole number 0-{MAX_BACKDROP_BLUR}")
    if "fit" in backdrop and backdrop["fit"] not in BACKDROP_FITS:
        raise ThemeError("backdrop.fit must be 'cover' or 'contain'")
    if "position" in backdrop and backdrop["position"] not in BACKDROP_POSITIONS:
        raise ThemeError(f"backdrop.position must be one of {', '.join(BACKDROP_POSITIONS)}")
    if folder is not None:
        picture = folder / backdrop["file"]
        if not picture.is_file():
            raise ThemeError(f"{backdrop['file']} is missing")
        if picture.stat().st_size > MAX_BACKDROP_BYTES:
            raise ThemeError("the background picture is larger than allowed")
        with picture.open("rb") as fh:  # the header is enough, and themes are listed often
            head = fh.read(HEADER_BYTES)
            try:
                check_picture(head, backdrop["file"])
            except PictureError as exc:
                rest = fh.read()
                if not rest:
                    raise ThemeError(str(exc)) from exc
                try:  # a JPEG with much metadata gives its size later
                    check_picture(head + rest, backdrop["file"])
                except PictureError as exc2:
                    raise ThemeError(str(exc2)) from exc2


def without_lost_picture(data: object, folder: Path) -> object:
    """The theme without its backdrop if the picture file is gone.

    Apps with tempest-themes before 0.3.0 share the folder. When they save a theme that has a
    picture, they keep the entry but not the file; the rest of the theme must stay usable.
    """
    if isinstance(data, dict):
        backdrop = data.get("backdrop")
        file = backdrop.get("file") if isinstance(backdrop, dict) else None
        if file in BACKDROP_FILES and not (folder / file).exists():
            return {k: v for k, v in data.items() if k != "backdrop"}
    return data


def load_theme(folder: Path) -> Theme:
    path = folder / "theme.json"
    raw = path.read_bytes()
    if len(raw) > MAX_THEME_BYTES:
        raise ThemeError("theme.json is larger than allowed")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ThemeError(f"theme.json is not valid JSON: {exc}") from exc
    data = without_lost_picture(data, folder)
    animations = validate_theme(data, folder)
    if folder.name != data["id"]:
        raise ThemeError(f"folder name {folder.name!r} must equal theme id {data['id']!r}")
    return Theme(data=data, folder=folder, animations=animations)


# --- accessibility -------------------------------------------------------------

CHECKS = (
    # (foreground, background, minimum, what it is)
    ("onSurface", "surface", 7.0, "Main text on cards"),
    ("onSurface", "background", 7.0, "Main text on page background"),
    ("onSurfaceVariant", "surface", 4.5, "Secondary text on cards"),
    ("outline", "surface", 3.0, "Muted text and icons on cards"),
    ("onPrimary", "primary", 4.5, "Text on primary buttons"),
    ("onSecondary", "secondary", 4.5, "Text on secondary buttons"),
    ("onDanger", "danger", 4.5, "Text on danger buttons"),
    ("primary", "surface", 3.0, "Primary accent / focus ring on cards"),
    ("accent", "surface", 3.0, "Accent highlights on cards"),
    ("danger", "surface", 3.0, "Error color on cards"),
)


def accessibility_report(data: dict) -> list[dict]:
    """Contrast of each important color pair. Translucent surfaces are measured over the background."""
    cols = {k: C.parse(v) for k, v in data["colors"].items()}
    bg = cols["background"]
    if bg.a < 1:
        bg = C.over(bg, C.RGBA(0, 0, 0)) if data["mode"] == "dark" else C.over(bg, C.RGBA(255, 255, 255))
    out = []
    for fg_key, bg_key, minimum, label in CHECKS:
        back = cols[bg_key]
        back = bg if bg_key == "background" else (C.over(back, bg) if back.a < 1 else back)
        ratio = C.contrast(cols[fg_key], back)
        out.append({"pair": f"{fg_key} / {bg_key}", "label": label, "ratio": round(ratio, 2),
                    "minimum": minimum, "ok": ratio >= minimum})
    return out
