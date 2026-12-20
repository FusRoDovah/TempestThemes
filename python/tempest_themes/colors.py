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
