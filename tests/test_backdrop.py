"""Background pictures (theme.backdrop) and colors from a picture (tint_colors)."""
from __future__ import annotations

import base64
import json
import random
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from tempest_themes import (ConfigWatcher, PictureError, ThemeError, ThemeStore, accessibility_report,  # noqa: E402
                            check_picture, compatibility, features_of, load_theme, picture_info, tint_colors,
                            validate_theme)
from tempest_themes.picture import MAX_BACKDROP_BYTES, data_url  # noqa: E402


def png(width: int = 4, height: int = 3, rgb: tuple[int, int, int] = (200, 30, 90)) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def jpeg(width: int = 640, height: int = 480, exif: int = 0) -> bytes:
    app1 = b"\xff\xe1" + struct.pack(">H", exif + 2) + b"\x00" * exif if exif else b""
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app1 + sof + b"\xff\xda\x00\x02" + b"\x00" * 16 + b"\xff\xd9"


def webp(width: int = 1920, height: int = 1080) -> bytes:
    bits = (width - 1) | ((height - 1) << 14)
    body = b"VP8L" + struct.pack("<I", 5) + b"\x2f" + struct.pack("<I", bits)
    return b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body


def default_theme() -> dict:
    return json.loads((ROOT / "themes" / "default" / "theme.json").read_text(encoding="utf-8"))


class Pictures(unittest.TestCase):
    def test_types_and_sizes_are_read_from_the_header(self):
        self.assertEqual(picture_info(png(4, 3)), ("png", 4, 3))
        self.assertEqual(picture_info(jpeg(640, 480)), ("jpg", 640, 480))
        self.assertEqual(picture_info(jpeg(800, 600, exif=5000)), ("jpg", 800, 600))
        self.assertEqual(picture_info(webp(1920, 1080)), ("webp", 1920, 1080))

    def test_name_must_match_the_type(self):
        self.assertEqual(check_picture(png()), "backdrop.png")
        self.assertEqual(check_picture(jpeg(), "backdrop.jpg"), "backdrop.jpg")
        with self.assertRaises(PictureError):
            check_picture(png(), "backdrop.jpg")

    def test_refuses_other_files_and_oversized_pictures(self):
        cases = {
            "svg": b'<svg xmlns="http://www.w3.org/2000/svg"/>',
            "gif": b"GIF89a" + b"\x00" * 20,
            "html": b"<html><script>alert(1)</script></html>",
            "empty": b"",
            "cut png": png()[:20],
            "jpeg without size": b"\xff\xd8\xff\xda\x00\x02",
            "huge side": png(20000, 10),
            "bomb": png(9000, 9000),
            "zero": jpeg(0, 10),
            "too many bytes": png() + b"\x00" * MAX_BACKDROP_BYTES,
        }
        for name, raw in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(PictureError):
                    picture_info(raw)

    def test_data_url(self):
        self.assertTrue(data_url(webp()).startswith("data:image/webp;base64,UklGR"))


class Validation(unittest.TestCase):
    def theme(self, **backdrop) -> dict:
        data = default_theme()
        data["backdrop"] = {"file": "backdrop.png", **backdrop}
        return data

    def test_valid_settings_pass(self):
        validate_theme(self.theme(opacity=0.4, blur=12, dim=0.5, fit="contain", position="top left", label="Iroha"))
        validate_theme(self.theme(opacity=1, dim=0))

    def test_bad_settings_are_refused(self):
        for bad in ({"file": "../x.png"}, {"file": "backdrop.gif"}, {"opacity": 1.5}, {"opacity": True},
                    {"dim": -0.1}, {"blur": 41}, {"blur": 2.5}, {"fit": "stretch"}, {"position": "middle"},
                    {"label": "x" * 121}, {"url": "http://example.invalid/x.png"}):
            with self.subTest(bad=bad):
                data = default_theme()
                data["backdrop"] = {"file": "backdrop.png", **bad}
                with self.assertRaises(ThemeError):
                    validate_theme(data)

    def test_folder_must_hold_a_matching_picture(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "default"
            shutil.copytree(ROOT / "themes" / "default", folder)
            data = self.theme()
            (folder / "theme.json").write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ThemeError):
                validate_theme(data, folder)                        # missing: refused when saving or importing
            self.assertNotIn("backdrop", load_theme(folder).data)   # but a stored theme stays usable
            (folder / "backdrop.png").write_bytes(jpeg())
            with self.assertRaises(ThemeError):
                load_theme(folder)                                  # a JPEG called .png
            (folder / "backdrop.png").write_bytes(png())
            self.assertEqual(load_theme(folder).data["backdrop"]["file"], "backdrop.png")

    def test_jpeg_with_large_metadata_is_read_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "default"
            shutil.copytree(ROOT / "themes" / "default", folder)
            data = default_theme()
            data["backdrop"] = {"file": "backdrop.jpg"}
            (folder / "theme.json").write_text(json.dumps(data), encoding="utf-8")
            raw = b"\xff\xd8" + (b"\xff\xe2" + struct.pack(">H", 65000) + b"\x00" * 64998) * 5 + jpeg()[2:]
            (folder / "backdrop.jpg").write_bytes(raw)
            load_theme(folder)

    def test_feature_is_reported(self):
        data = self.theme()
        self.assertIn("backdrop", features_of(data))
        report = compatibility(data, ["colors", "shape", "typography", "motif", "transparency"])
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["unsupported"], ["backdrop"])


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="tempest-test-"))
        self.home = ThemeStore("tempesthome", self.tmp)
        self.track = ThemeStore("tempestwatch", self.tmp)
        self.home.ensure()
        base = load_theme(self.tmp / "themes" / "default")
        self.motif = (base.folder / "motif.svg").read_text(encoding="utf-8")
        self.data = dict(base.data, id="iroha", name="Iroha")
        self.data["backdrop"] = {"file": "backdrop.png", "opacity": 0.5, "blur": 6}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_and_resolve(self):
        self.home.save_theme(self.data, self.motif, png())
        self.assertEqual((self.tmp / "themes" / "iroha" / "backdrop.png").read_bytes(), png())
        self.track.set_app_theme("iroha")
        resolved = self.track.resolve()
        self.assertEqual(resolved.backdrop_file.name, "backdrop.png")
        self.assertTrue(resolved.backdrop_data_url().startswith("data:image/png;base64,"))
        self.assertIsNone(self.home.resolve().backdrop_data_url())  # Default has no picture

    def test_picture_from_a_file_and_kept_when_only_settings_change(self):
        source = self.tmp / "mine.png"
        source.write_bytes(png(8, 8))
        self.home.save_theme(self.data, self.motif, source)
        self.home.save_theme(dict(self.data, backdrop=dict(self.data["backdrop"], opacity=0.9)), self.motif)
        folder = self.tmp / "themes" / "iroha"
        self.assertEqual((folder / "backdrop.png").read_bytes(), png(8, 8))
        self.assertEqual(load_theme(folder).data["backdrop"]["opacity"], 0.9)

    def test_a_new_picture_is_named_after_its_type(self):
        saved = self.home.save_theme(self.data, self.motif, jpeg())  # data says backdrop.png
        self.assertEqual(saved.data["backdrop"]["file"], "backdrop.jpg")
        self.assertTrue((saved.folder / "backdrop.jpg").is_file())

    def test_changing_the_type_replaces_the_old_file(self):
        self.home.save_theme(self.data, self.motif, png())
        self.home.save_theme(dict(self.data, backdrop={"file": "backdrop.webp"}), self.motif, webp())
        folder = self.tmp / "themes" / "iroha"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["backdrop.webp", "motif.svg", "theme.json"])
        no_picture = dict(self.data)
        no_picture.pop("backdrop")
        self.home.save_theme(no_picture, self.motif)
        self.assertFalse(any(p.name.startswith("backdrop") for p in folder.iterdir()))

    def test_bad_pictures_are_refused_before_writing(self):
        for picture, name in ((b"<svg/>", "backdrop.png"), (png(20000, 10), "backdrop.png"), (None, "backdrop.png")):
            with self.subTest(name=name, picture=picture[:6] if picture else None):
                with self.assertRaises(ThemeError):
                    self.home.save_theme(dict(self.data, backdrop={"file": name}), self.motif, picture)
        self.assertFalse((self.tmp / "themes" / "iroha").exists())

    def test_export_and_import_carry_the_picture(self):
        self.home.save_theme(self.data, self.motif, webp())
        out = self.tmp / "iroha.tempest-theme"
        self.home.export_theme("iroha", out)
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(base64.b64decode(payload["theme"]["backdropImage"]), webp())
        theme = self.home.import_theme(out)
        self.assertEqual(theme.id, "iroha-2")
        self.assertEqual((theme.folder / "backdrop.webp").read_bytes(), webp())
        self.assertNotIn("backdropImage", theme.data)

    def test_import_refuses_bad_or_missing_pictures(self):
        self.home.save_theme(self.data, self.motif, png())
        out = self.tmp / "iroha.tempest-theme"
        self.home.export_theme("iroha", out)
        good = json.loads(out.read_text(encoding="utf-8"))
        for change in ({"backdropImage": 5}, {"backdropImage": "not base64!"},
                       {"backdropImage": base64.b64encode(b"<html><script>x</script></html>").decode()},
                       {"backdropImage": base64.b64encode(jpeg()).decode()}):
            with self.subTest(change=str(change)[:40]):
                payload = json.loads(json.dumps(good))
                payload["theme"].update(change)
                payload["theme"]["id"] = "evil"
                out.write_text(json.dumps(payload), encoding="utf-8")
                with self.assertRaises(ThemeError):
                    self.home.import_theme(out)
        self.assertFalse((self.tmp / "themes" / "evil").exists())

    def test_file_from_an_older_app_imports_without_its_picture(self):
        self.home.save_theme(self.data, self.motif, png())
        out = self.tmp / "iroha.tempest-theme"
        self.home.export_theme("iroha", out)
        payload = json.loads(out.read_text(encoding="utf-8"))
        del payload["theme"]["backdropImage"]  # older apps do not export the picture
        out.write_text(json.dumps(payload), encoding="utf-8")
        theme = self.home.import_theme(out)
        self.assertNotIn("backdrop", theme.data)
        self.assertEqual(theme.data["colors"], self.data["colors"])

    def test_large_file_without_a_picture_is_still_refused(self):
        self.home.export_theme("default", self.tmp / "d.tempest-theme")
        payload = json.loads((self.tmp / "d.tempest-theme").read_text(encoding="utf-8"))
        payload["theme"]["description"] = "x"
        payload["padding"] = "x" * (600 * 1024)
        (self.tmp / "d.tempest-theme").write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaises(ThemeError):
            self.home.import_theme(self.tmp / "d.tempest-theme")

    def test_history_keeps_each_picture_once_and_restores_it(self):
        self.home.save_theme(self.data, self.motif, png(4, 4))
        self.home.save_theme(dict(self.data, name="Iroha 2"), self.motif)            # same picture
        self.home.save_theme(dict(self.data, name="Iroha 3"), self.motif, png(5, 5))  # a new one
        pictures = self.tmp / "history" / "iroha" / "pictures"
        self.assertEqual(len(list(pictures.iterdir())), 1)  # both old versions had the first picture
        history = self.home.theme_history("iroha")
        self.assertEqual([h["name"] for h in history], ["Iroha 2", "Iroha"])
        self.assertTrue(all(h["hasBackdrop"] for h in history))
        data, svg = self.home.read_version("iroha", history[-1]["version"])
        picture = self.home.version_backdrop("iroha", history[-1]["version"])
        self.assertEqual(picture, png(4, 4))
        self.home.save_theme(data, svg, picture)
        self.assertEqual((self.tmp / "themes" / "iroha" / "backdrop.png").read_bytes(), png(4, 4))

    def test_history_drops_pictures_no_version_uses(self):
        from tempest_themes import store as store_module
        keep, store_module.HISTORY_KEEP = store_module.HISTORY_KEEP, 2
        try:
            for n in range(5):
                self.home.save_theme(dict(self.data, name=f"Iroha {n}"), self.motif, png(4 + n, 4))
        finally:
            store_module.HISTORY_KEEP = keep
        pictures = self.tmp / "history" / "iroha" / "pictures"
        self.assertEqual(len(list(pictures.iterdir())), 2)

    def test_last_good_keeps_the_picture(self):
        self.home.save_theme(self.data, self.motif, png())
        self.track.set_app_theme("iroha")
        self.track.resolve()
        self.home.save_theme(dict(self.data, backdrop={"file": "backdrop.jpg"}), self.motif, jpeg())
        self.track.resolve()
        last = self.tmp / "last-good" / "tempestwatch"
        self.assertEqual(sorted(p.name for p in last.iterdir()), ["backdrop.jpg", "motif.svg", "theme.json"])
        (self.tmp / "themes" / "iroha" / "backdrop.jpg").write_bytes(b"broken")
        resolved = self.track.resolve()
        self.assertEqual((resolved.source, resolved.backdrop_file.read_bytes()), ("last-good", jpeg()))

    def test_theme_saved_by_an_older_app_stays_usable(self):
        """Before 0.3.0, saving kept the backdrop entry in theme.json and in history but not the picture."""
        self.home.save_theme(self.data, self.motif, png())
        self.home.save_theme(dict(self.data, name="Iroha 2"), self.motif)
        self.track.set_app_theme("iroha")
        (self.tmp / "themes" / "iroha" / "backdrop.png").unlink()
        version = self.home.theme_history("iroha")[0]["version"]
        file = self.tmp / "history" / "iroha" / f"{version}.tempest-theme"
        payload = json.loads(file.read_text(encoding="utf-8"))
        del payload["backdropPicture"]
        file.write_text(json.dumps(payload), encoding="utf-8")
        self.assertIn("iroha", [t.id for t in self.home.list_themes()])
        resolved = self.track.resolve()
        self.assertEqual((resolved.source, resolved.theme.data["name"]), ("store", "Iroha 2"))
        self.assertIsNone(resolved.backdrop_file)
        self.assertNotIn("backdrop", self.home.read_version("iroha", version)[0])
        self.assertIsNone(self.home.version_backdrop("iroha", version))

    def test_watcher_notices_a_new_picture(self):
        self.home.save_theme(self.data, self.motif, png())
        self.track.set_app_theme("iroha")
        watcher = ConfigWatcher(self.track, lambda r: None)
        before = watcher._signature()
        (self.tmp / "themes" / "iroha" / "backdrop.png").write_bytes(png(9, 9))
        self.assertNotEqual(before, watcher._signature())


class Tint(unittest.TestCase):
    def test_every_theme_keeps_readable_contrast(self):
        rng = random.Random(3)
        seeds = ["#%06X" % rng.randrange(0x1000000) for _ in range(150)] + ["#000000", "#FFFFFF", "#808080"]
        for folder in sorted(p for p in (ROOT / "themes").iterdir() if p.is_dir()):
            data = json.loads((folder / "theme.json").read_text(encoding="utf-8"))
            light = json.loads(json.dumps(data))
            light["mode"] = "light"
            light["colors"].update(background="#F4F4F4", surface="#FFFFFFE0")
            for theme in (data, light):
                for seed in seeds:
                    tinted = dict(theme, colors=dict(theme["colors"], **tint_colors(theme["colors"], theme["mode"], seed)))
                    for row in accessibility_report(tinted):
                        if row["pair"].split(" / ")[0] in ("primary", "accent", "onPrimary", "onSecondary"):
                            with self.subTest(theme=folder.name, mode=theme["mode"], seed=seed, pair=row["pair"]):
                                self.assertTrue(row["ok"], f"{row['ratio']} < {row['minimum']}")

    def test_keeps_the_hue_and_changes_only_the_accents(self):
        data = default_theme()
        out = tint_colors(data["colors"], "dark", "#E83F6F")
        self.assertEqual(set(out), {"primary", "onPrimary", "secondary", "onSecondary", "accent"})
        self.assertEqual(out["primary"], "#E83F6F")  # already readable: used as it is
        gray = tint_colors(data["colors"], "dark", "#808080")
        self.assertTrue(all(gray[k][1:3] == gray[k][3:5] == gray[k][5:7] for k in ("primary", "secondary", "accent")))

    def test_same_result_as_the_web_adapter(self):
        """Fixed results that tests/web/adapter-test.html expects from TempestTheme.tint too."""
        data = default_theme()
        self.assertEqual(tint_colors(data["colors"], "dark", "#7A5CFF"),
                         {"primary": "#7A5CFF", "onPrimary": "#000000", "secondary": "#A397D8",
                          "onSecondary": "#130C31", "accent": "#D0C7FA"})
        self.assertEqual(tint_colors(data["colors"], "dark", "#0A1A10")["primary"], "#59BF80")


if __name__ == "__main__":
    unittest.main()
