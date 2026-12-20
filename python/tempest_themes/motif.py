"""Check a theme's motif.svg against schema/motif-allowlist.json.

The motif is decorative SVG data. It is parsed, never executed, and rejected if it
uses anything outside the allowlist (scripts, styles, event handlers, external links...).
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"
_LOCAL_URL = re.compile(r"^url\(#[A-Za-z][A-Za-z0-9_-]*\)$")
_FORBIDDEN_TEXT = ("<!doctype", "<!entity", "<?xml-stylesheet", "javascript:", "data:")


class MotifError(ValueError):
    pass


@lru_cache(maxsize=None)
def load_allowlist(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _local(tag: str) -> str:
    return tag.split("}", 1)[1] if tag.startswith("{") else tag


def check_motif(svg_text: str, allowlist: dict) -> list[str]:
    """Return the animation classes the motif uses. Raise MotifError if it is not allowed."""
    if len(svg_text.encode("utf-8")) > allowlist["maxBytes"]:
        raise MotifError("motif.svg is larger than allowed")
    lowered = svg_text.lower()
    for bad in _FORBIDDEN_TEXT:
        if bad in lowered:
            raise MotifError(f"motif.svg contains forbidden text {bad!r}")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise MotifError(f"motif.svg is not well-formed XML: {exc}") from exc

    if _local(root.tag) != "svg":
        raise MotifError("motif.svg root element must be <svg>")
    if root.get("viewBox") != allowlist["viewBox"]:
        raise MotifError(f"motif.svg viewBox must be {allowlist['viewBox']!r}")

    elements = set(allowlist["elements"])
    attributes = set(allowlist["attributes"])
    paint = set(allowlist["paintAttributes"])
    classes = set(allowlist["animationClasses"])
    used: set[str] = set()
    count = 0
    for el in root.iter():
        count += 1
        if count > allowlist["maxElements"]:
            raise MotifError("motif.svg has too many elements")
        if not isinstance(el.tag, str):
            raise MotifError("motif.svg contains comments or processing instructions")
        if el.tag.startswith("{") and not el.tag.startswith("{" + SVG_NS + "}"):
            raise MotifError(f"element from foreign namespace: {el.tag}")
        name = _local(el.tag)
        if name not in elements:
            raise MotifError(f"element <{name}> is not allowed")
        for attr, value in el.attrib.items():
            if attr.startswith("{"):
                raise MotifError(f"namespaced attribute {attr} is not allowed")
            if attr not in attributes:
                raise MotifError(f"attribute {attr!r} on <{name}> is not allowed")
            if "url(" in value and not (attr in paint and _LOCAL_URL.match(value.strip())):
                raise MotifError(f"attribute {attr!r} may only reference url(#local-id)")
            if attr == "class":
                for cls in value.split():
                    if cls not in classes:
                        raise MotifError(f"class {cls!r} is not an allowed animation class")
                    used.add(cls)
    return sorted(used)
