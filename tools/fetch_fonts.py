"""Download the bundled fonts listed in fonts/fonts.json from the google/fonts repository.

Run from the repository root:  python tools/fetch_fonts.py
Existing files are kept; pass --force to download again.
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT / "fonts"
BASE = "https://raw.githubusercontent.com/google/fonts/main/"
LICENSE_FILES = {"OFL-1.1": ["OFL.txt"], "UFL-1.0": ["UFL.txt"]}


def download(url: str, dest: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as resp:
        data = resp.read()
    if not data:
        raise RuntimeError(f"empty download: {url}")
    dest.write_bytes(data)


def main() -> int:
    force = "--force" in sys.argv
    registry = json.loads((FONTS_DIR / "fonts.json").read_text(encoding="utf-8"))
    for font in registry["fonts"]:
        target = FONTS_DIR / font["id"]
        target.mkdir(parents=True, exist_ok=True)
        names = [f["file"] for f in font["files"]] + LICENSE_FILES[font["license"]]
        for name in names:
            dest = target / name
            if dest.exists() and not force:
                continue
            url = BASE + font["source"] + "/" + urllib.parse.quote(name)
            print(f"fetch {font['id']}/{name}")
            download(url, dest)
    print("fonts ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
