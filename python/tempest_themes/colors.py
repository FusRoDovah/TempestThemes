"""Color helpers: parse, mix and measure contrast of #RRGGBB / #RRGGBBAA colors."""
from __future__ import annotations

import re
from typing import NamedTuple

_HEX = re.compile(r"^#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")


class RGBA(NamedTuple):
    r: int
    g: int
    b: int
    a: float = 1.0


def is_color(value: object) -> bool:
    return isinstance(value, str) and bool(_HEX.match(value))


def parse(value: str) -> RGBA:
    if not is_color(value):
        raise ValueError(f"not a #RRGGBB or #RRGGBBAA color: {value!r}")
    h = value[1:]
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return RGBA(r, g, b, a)


def to_hex(c: RGBA) -> str:
    base = f"#{c.r:02X}{c.g:02X}{c.b:02X}"
    if c.a >= 0.999:
        return base
    return base + f"{round(c.a * 255):02X}"


def mix(a: RGBA, b: RGBA, t: float, alpha: float | None = None) -> RGBA:
    """Blend a toward b by t (0 = a, 1 = b). Alpha is taken from a unless given."""
    def ch(x: int, y: int) -> int:
        return max(0, min(255, round(x + (y - x) * t)))
    return RGBA(ch(a.r, b.r), ch(a.g, b.g), ch(a.b, b.b), a.a if alpha is None else alpha)


def over(fg: RGBA, bg: RGBA) -> RGBA:
    """Composite a translucent color over an opaque one."""
    return RGBA(*(round(f * fg.a + k * (1 - fg.a)) for f, k in zip(fg[:3], bg[:3])), 1.0)


def _lum(c: RGBA) -> float:
    def lin(v: int) -> float:
        s = v / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b)


def contrast(fg: RGBA, bg: RGBA) -> float:
    """WCAG 2 contrast ratio. Translucent fg is composited over bg first."""
    if fg.a < 1:
        fg = over(fg, bg)
    l1, l2 = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


# --- colors from a picture ---------------------------------------------------------
# tint_colors() is mirrored step for step by TempestTheme.tint in web/tempest-theme.js, so that
# a theme tinted in Python and in a page come out the same. Change both together.

TINTED = ("primary", "onPrimary", "secondary", "onSecondary", "accent")


def _round(v: float) -> int:
    return int(v * 255 + 0.5)


def to_hsl(c: RGBA) -> tuple[float, float, float]:
    r, g, b = c.r / 255, c.g / 255, c.b / 255
    hi, lo = max(r, g, b), min(r, g, b)
    light = (hi + lo) / 2
    if hi == lo:
        return 0.0, 0.0, light
    d = hi - lo
    sat = d / (2 - hi - lo) if light > 0.5 else d / (hi + lo)
    if hi == r:
        hue = (g - b) / d + (6 if g < b else 0)
    elif hi == g:
        hue = (b - r) / d + 2
    else:
        hue = (r - g) / d + 4
    return hue * 60, sat, light


def from_hsl(hue: float, sat: float, light: float) -> RGBA:
    sat, light = max(0.0, min(1.0, sat)), max(0.0, min(1.0, light))
    q = light * (1 + sat) if light < 0.5 else light + sat - light * sat
    p = 2 * light - q

    def channel(t: float) -> int:
        t = t % 1
        if t < 1 / 6:
            v = p + (q - p) * 6 * t
        elif t < 1 / 2:
            v = q
        elif t < 2 / 3:
            v = p + (q - p) * (2 / 3 - t) * 6
        else:
            v = p
        return _round(v)

    h = (hue % 360) / 360
    return RGBA(channel(h + 1 / 3), channel(h), channel(h - 1 / 3))


def _card(colors: dict, mode: str) -> RGBA:
    """The card color text and accents sit on, translucency resolved (as accessibility_report measures it)."""
    bg = parse(colors["background"])
    if bg.a < 1:
        bg = over(bg, RGBA(255, 255, 255) if mode == "light" else RGBA(0, 0, 0))
    card = parse(colors["surface"])
    return over(card, bg) if card.a < 1 else card


def _reach(hue: float, sat: float, light: float, back: RGBA, minimum: float, up: bool) -> RGBA:
    """The color of this hue nearest to the given lightness with enough contrast to back."""
    c = from_hsl(hue, sat, light)
    for _ in range(50):
        if contrast(c, back) >= minimum:
            break
        light = min(1.0, light + 0.02) if up else max(0.0, light - 0.02)
        c = from_hsl(hue, sat, light)
    return c


def _text_on(c: RGBA, hue: float, sat: float) -> RGBA:
    dark, light = from_hsl(hue, min(sat, 0.6), 0.12), from_hsl(hue, min(sat, 0.3), 0.96)
    best = dark if contrast(dark, c) >= contrast(light, c) else light
    if contrast(best, c) >= 4.5:
        return best
    black, white = RGBA(0, 0, 0), RGBA(255, 255, 255)
    return black if contrast(black, c) >= contrast(white, c) else white


def tint_colors(colors: dict, mode: str, seed: str) -> dict:
    """New primary, secondary and accent colors (with their text colors) taken from one picture color.

    The rest of the theme stays. Accents keep at least 3:1 against cards and button text 4.5:1,
    the minimums of accessibility_report. A gray seed gives gray accents.
    """
    hue, sat, light = to_hsl(parse(seed))
    up = mode != "light"
    back = _card(colors, mode)
    if sat >= 0.12:
        sat = max(sat, 0.35)
    light = max(light, 0.55) if up else min(light, 0.45)
    primary = _reach(hue, sat, light, back, 3.0, up)
    accent = _reach(hue, sat * 0.85, min(1.0, light + 0.2) if up else max(0.0, light - 0.15), back, 3.0, up)
    secondary = _reach(hue, sat * 0.45, 0.72 if up else 0.35, back, 3.0, up)
    return {"primary": to_hex(primary), "onPrimary": to_hex(_text_on(primary, hue, sat)),
            "secondary": to_hex(secondary), "onSecondary": to_hex(_text_on(secondary, hue, sat)),
            "accent": to_hex(accent)}
