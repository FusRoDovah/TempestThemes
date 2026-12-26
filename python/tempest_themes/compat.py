"""Theme features and app capabilities (spec 21.7).

A theme uses some features; an app supports some capabilities. Anything a theme uses
that an app does not support is ignored safely by that app and reported here, so the
Theme Manager can show it. The theme data itself is never changed.
"""
from __future__ import annotations

from . import colors as C

FEATURES = {
    "colors": "Color palette",
    "shape": "Corner roundness and border width",
    "typography": "Heading and body fonts",
    "motif": "Background art",
    "motif-animation": "Animated background art",
    "transparency": "Translucent surfaces",
    "backdrop": "Background picture",
}


def features_of(theme_data: dict, animations: list[str] | None = None) -> list[str]:
    used = ["colors", "shape", "typography"]
    if theme_data.get("motif"):
        used.append("motif")
        if animations:
            used.append("motif-animation")
    if any(C.parse(v).a < 1 for v in theme_data["colors"].values()):
        used.append("transparency")
    if theme_data.get("backdrop"):
        used.append("backdrop")
    return used


def compatibility(theme_data: dict, capabilities: list[str], animations: list[str] | None = None) -> dict:
    """{'status': 'full'|'partial'|'none', 'supported': [...], 'unsupported': [...]}"""
    used = features_of(theme_data, animations)
    supported = [f for f in used if f in capabilities]
    unsupported = [f for f in used if f not in capabilities]
    status = "full" if not unsupported else ("none" if not supported else "partial")
    return {"status": status, "supported": supported, "unsupported": unsupported,
            "labels": {f: FEATURES[f] for f in used}}
