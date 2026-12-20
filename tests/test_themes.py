"""Run from the repository root:  python -m unittest discover -s tests -v"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from tempest_themes import ThemeError, accessibility_report, load_theme, validate_theme  # noqa: E402
from tempest_themes.motif import MotifError, check_motif, load_allowlist  # noqa: E402

ALLOW = load_allowlist(str(ROOT / "schema" / "motif-allowlist.json"))
GOOD_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 900" fill="none"><g class="tm-spin"><circle cx="1" cy="1" r="2" fill="url(#a)"/></g></svg>'
THEME_DIRS = sorted(p for p in (ROOT / "themes").iterdir() if p.is_dir())


def default_theme() -> dict:
    return json.loads((ROOT / "themes" / "default" / "theme.json").read_text(encoding="utf-8"))


class BuiltInThemes(unittest.TestCase):
    def test_twelve_built_in_themes(self):
        self.assertEqual(len(THEME_DIRS), 12)

    def test_every_built_in_theme_is_valid(self):
        for folder in THEME_DIRS:
            with self.subTest(theme=folder.name):
                theme = load_theme(folder)
                self.assertTrue(theme.data["builtIn"])
                self.assertTrue(theme.animations, "motif should use at least one animation")

    def test_every_built_in_theme_passes_contrast(self):
        for folder in THEME_DIRS:
            data = load_theme(folder).data
            for row in accessibility_report(data):
                with self.subTest(theme=folder.name, pair=row["pair"]):
                    self.assertTrue(row["ok"], f"{row['ratio']} < {row['minimum']}")

    def test_default_keeps_stitch_palette(self):
        c = default_theme()["colors"]
        self.assertEqual((c["primary"], c["background"], c["onSurface"]), ("#00E5FF", "#080F11", "#DCE4E5"))

    def test_bundled_fonts_exist(self):
        registry = json.loads((ROOT / "fonts" / "fonts.json").read_text(encoding="utf-8"))
        for font in registry["fonts"]:
            for f in font["files"]:
                with self.subTest(font=font["id"]):
                    self.assertTrue((ROOT / "fonts" / font["id"] / f["file"]).is_file())


class ThemeValidation(unittest.TestCase):
    def assertRejected(self, mutate):
        data = default_theme()
        mutate(data)
        with self.assertRaises(ThemeError):
            validate_theme(data)

    def test_valid_copy_passes(self):
        validate_theme(default_theme())

    def test_rejects_bad_colors(self):
        for bad in ("red", "#FFF", "#GGGGGG", "url(javascript:x)", "rgb(0,0,0)", 123, None):
            with self.subTest(value=bad):
                self.assertRejected(lambda d, b=bad: d["colors"].__setitem__("primary", b))

    def test_rejects_missing_or_unknown_color(self):
        self.assertRejected(lambda d: d["colors"].pop("surface"))
        self.assertRejected(lambda d: d["colors"].__setitem__("sneaky", "#000000"))

    def test_rejects_unbundled_font_and_wrong_role(self):
        self.assertRejected(lambda d: d["typography"].__setitem__("heading", "Comic Sans MS"))
        self.assertRejected(lambda d: d["typography"].__setitem__("body", "bungee"))  # heading-only font
        self.assertRejected(lambda d: d["typography"].__setitem__("mono", "space-mono"))

    def test_rejects_shape_out_of_range(self):
        self.assertRejected(lambda d: d["shape"].__setitem__("roundness", 21))
        self.assertRejected(lambda d: d["shape"].__setitem__("roundness", 4.5))
        self.assertRejected(lambda d: d["shape"].__setitem__("borderWidth", 3))
        self.assertRejected(lambda d: d["shape"].__setitem__("borderWidth", True))

    def test_rejects_bad_identity(self):
        self.assertRejected(lambda d: d.__setitem__("schemaVersion", 2))
        self.assertRejected(lambda d: d.__setitem__("id", "../escape"))
        self.assertRejected(lambda d: d.__setitem__("name", ""))
        self.assertRejected(lambda d: d.__setitem__("version", "1"))
        self.assertRejected(lambda d: d.__setitem__("mode", "neon"))

    def test_rejects_motif_with_other_file(self):
        self.assertRejected(lambda d: d["motif"].__setitem__("file", "../../evil.svg"))

    def test_folder_must_match_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "not-default"
            folder.mkdir()
            (folder / "theme.json").write_text(json.dumps(default_theme()), encoding="utf-8")
            (folder / "motif.svg").write_text(GOOD_SVG, encoding="utf-8")
            with self.assertRaises(ThemeError):
                load_theme(folder)


class MotifSafety(unittest.TestCase):
    def test_good_motif(self):
        self.assertEqual(check_motif(GOOD_SVG, ALLOW), ["tm-spin"])

    def test_rejects_dangerous_svg(self):
        head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 900">'
        cases = {
            "script": head + "<script>alert(1)</script></svg>",
            "style": head + "<style>*{}</style></svg>",
            "event": head + '<rect onload="alert(1)"/></svg>',
            "image": head + '<image href="http://x/y.png"/></svg>',
            "use": head + '<use href="#a"/></svg>',
            "foreignObject": head + "<foreignObject><div/></foreignObject></svg>",
            "external url": head + '<rect fill="url(http://x/y#a)"/></svg>',
            "javascript": head + '<a href="javascript:alert(1)"/></svg>',
            "inline style": head + '<rect style="fill:red"/></svg>',
            "unknown class": head + '<g class="evil"/></svg>',
            "xlink": '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1280 900"><rect xlink:href="#a"/></svg>',
            "doctype": '<!DOCTYPE svg [<!ENTITY a "aaaa">]>' + head + "<rect/></svg>",
            "wrong viewBox": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"></svg>',
            "html root": '<html xmlns="http://www.w3.org/1999/xhtml"></html>',
            "broken": head + "<rect",
        }
        for name, svg in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(MotifError):
                    check_motif(svg, ALLOW)

    def test_rejects_oversized(self):
        big = copy.deepcopy(ALLOW)
        big["maxBytes"] = 10
        with self.assertRaises(MotifError):
            check_motif(GOOD_SVG, big)


if __name__ == "__main__":
    unittest.main()
