"""One-time conversion of the Stitch reference pages (reference/*/code.html) into theme files.

Run from the repository root:  python tools/convert_reference.py
Writes themes/<id>/theme.json, themes/<id>/motif.svg and motifs/animations.css.
Existing themes are skipped, because they may have been improved by hand since
(for example the Retrowave DeLorean); pass --force to overwrite them. reference/ is never changed.
"""
from __future__ import annotations

import json
import re
import sys
import textwrap
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from tempest_themes import colors as C  # noqa: E402
from tempest_themes.validate import accessibility_report, load_theme  # noqa: E402

REF = ROOT / "reference"
OUT = ROOT / "themes"

# reference folder -> (id, display name, roundness, borderWidth, heading font, body font)
THEMES = {
    "tempestref_default":              ("default",       "Default",                   8, 1, "space-grotesk",      "ubuntu"),
    "tempestref_es_oblivion":          ("oblivion",      "Elder Scrolls: Oblivion",   4, 1, "im-fell-english-sc", "alegreya-sans"),
    "tempestref_es_sheogorath":        ("sheogorath",    "Elder Scrolls: Sheogorath", 12, 1, "almendra",          "alegreya-sans"),
    "tempestref_hotline_miami":        ("hotline-miami", "Hotline Miami",             2, 2, "bungee",             "ubuntu"),
    "tempestref_jura_tempest":         ("jura-tempest",  "Jura Tempest",              8, 1, "space-grotesk",      "ubuntu"),
    "tempestref_manas_ciel":           ("manas-ciel",    "Manas: Ciel",               12, 1, "exo-2",             "inter"),
    "tempestref_retrowave":            ("retrowave",     "Retrowave",                 4, 1, "orbitron",           "inter"),
    "tempestref_saints_row_iv":        ("saints-row-iv", "Saints Row IV",             6, 2, "bebas-neue",         "inter"),
    "tempestref_silver_wolf_lvl_999":  ("silver-wolf",   "Silver Wolf // LVL 999",    0, 2, "pixelify-sans",      "inter"),
    "tempestref_skyrim_dovahkiin":     ("skyrim",        "Skyrim: Dovahkiin",         3, 1, "cinzel",             "alegreya-sans"),
    "tempestref_ultrakill":            ("ultrakill",     "ULTRAKILL",                 0, 2, "black-ops-one",      "inter"),
    "tempestref_youjo_senki":          ("youjo-senki",   "Youjo Senki",               2, 1, "grenze",             "ubuntu"),
}

# The Stitch design system's own dark palette: used unchanged for Default.
DEFAULT_BASE = {
    "background": "#080F11", "surfaceLowest": "#080F11", "surfaceHigh": "#242B2D",
    "surfaceHighest": "#2E3638", "onSurface": "#DCE4E5", "onSurfaceVariant": "#BAC9CC",
    "outline": "#849396",
}
SHARED = {"onDanger": "#0B0514", "success": "#34D399", "warning": "#FEC931"}

BLACK = C.RGBA(0, 0, 0)
NEAR_WHITE = C.RGBA(0xEC, 0xEC, 0xEC)


def css_color(value: str) -> C.RGBA:
    value = value.strip()
    m = re.fullmatch(r"rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\s*\)", value)
    if m:
        return C.RGBA(int(m[1]), int(m[2]), int(m[3]), float(m[4]))
    return C.parse(value)


def opaque(c: C.RGBA) -> C.RGBA:
    return C.RGBA(c.r, c.g, c.b, 1.0)


def build_colors(v: dict[str, C.RGBA], is_default: bool) -> dict[str, str]:
    S, L = v["surface"], v["surface-low"]
    cols = {
        "primary": v["primary"], "onPrimary": v["on-primary"],
        "secondary": v["secondary"], "onSecondary": v["on-secondary"],
        "accent": v["accent"], "danger": v["danger"],
        "surfaceLow": L, "surface": S, "border": v["border"],
    }
    if is_default:
        cols.update({k: C.parse(x) for k, x in DEFAULT_BASE.items()})
    else:
        on_surface = C.mix(NEAR_WHITE, opaque(v["primary"]), 0.08)
        cols.update({
            "background": C.mix(opaque(L), BLACK, 0.35),
            "surfaceLowest": C.mix(opaque(L), BLACK, 0.2),
            "surfaceHigh": C.mix(opaque(S), on_surface, 0.07),
            "surfaceHighest": C.mix(opaque(S), on_surface, 0.12),
            "onSurface": on_surface,
            "onSurfaceVariant": C.mix(on_surface, opaque(S), 0.18),
            "outline": C.mix(on_surface, opaque(S), 0.42),
        })
    cols.update({k: C.parse(x) for k, x in SHARED.items()})
    order = ["primary", "onPrimary", "secondary", "onSecondary", "accent", "danger", "onDanger",
             "success", "warning", "background", "surfaceLowest", "surfaceLow", "surface",
             "surfaceHigh", "surfaceHighest", "onSurface", "onSurfaceVariant", "outline", "border"]
    return {k: C.to_hex(cols[k]) for k in order}


def extract_motif(html: str) -> tuple[str, float]:
    m = re.search(r'<svg id="bg-motif-svg"([^>]*)>(.*?)</svg>', html, re.S)
    if not m:
        raise SystemExit("motif svg not found")
    attrs, body = m.group(1), m.group(2)
    op = re.search(r"opacity-(\d+)", attrs)
    opacity = int(op.group(1)) / 100 if op else 1.0
    lines = textwrap.dedent(body.strip("\n").rstrip()).splitlines()
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 900" fill="none">\n'
           + "\n".join("  " + ln for ln in lines) + "\n</svg>\n")
    return svg, opacity


def extract_animations(html: str) -> str:
    style = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
    start = style.index("@keyframes")
    body = style[start:].strip()
    lines = [ln[4:] if ln.startswith("    ") else ln for ln in body.splitlines()]
    return ("/* Tempest motif animation library. A motif may only use these classes\n"
            "   (see schema/motif-allowlist.json). Extracted from the Stitch reference pages. */\n"
            + "\n".join(lines) + "\n")


def main() -> int:
    OUT.mkdir(exist_ok=True)
    animations = None
    for folder, (tid, name, roundness, border_w, heading, body) in THEMES.items():
        html = (REF / folder / "code.html").read_text(encoding="utf-8")
        block = re.search(r"#app-shell \{(.*?)\}", html, re.S).group(1)
        v = {k: css_color(x) for k, x in re.findall(r"--t-([a-z-]+):\s*([^;]+);", block)}
        label = unescape(re.search(r"MOTIF // ([^<]+)", html).group(1)).strip()
        svg, opacity = extract_motif(html)
        anim = extract_animations(html)
        if animations is None:
            animations = anim
        elif anim != animations:
            raise SystemExit(f"{folder}: animation library differs from the others")

        theme = {
            "$schema": "../../schema/tempest-theme.v1.schema.json",
            "schemaVersion": 1,
            "id": tid,
            "name": name,
            "version": "1.0.0",
            "author": "Tempest",
            "mode": "dark",
            "builtIn": True,
            "colors": build_colors(v, tid == "default"),
            "shape": {"roundness": roundness, "borderWidth": border_w},
            "typography": {"heading": heading, "body": body},
            "motif": {"file": "motif.svg", "label": label.title(), "opacity": opacity},
        }
        dest = OUT / tid
        if (dest / "theme.json").exists() and "--force" not in sys.argv:
            print(f"{tid:14} skipped (already converted; themes may have been edited by hand, use --force to overwrite)")
            continue
        dest.mkdir(exist_ok=True)
        (dest / "theme.json").write_text(json.dumps(theme, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (dest / "motif.svg").write_text(svg, encoding="utf-8")

        loaded = load_theme(dest)  # validates, including the motif allowlist
        weak = [f"{r['pair']} {r['ratio']}<{r['minimum']}" for r in accessibility_report(loaded.data) if not r["ok"]]
        print(f"{tid:14} ok  anims={len(loaded.animations):2}  " + ("contrast: " + "; ".join(weak) if weak else "contrast ok"))

    anim_file = ROOT / "motifs" / "animations.css"
    if not anim_file.exists() or "--force" in sys.argv:
        anim_file.parent.mkdir(exist_ok=True)
        anim_file.write_text(animations, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
