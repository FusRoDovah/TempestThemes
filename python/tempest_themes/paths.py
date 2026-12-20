"""Where the bundled theme data lives.

Installed as a package, the data is copied into tempest_themes/_data. Run from a
checkout of the repository, it is the repository root.
"""
from __future__ import annotations

from pathlib import Path

_PKG = Path(__file__).resolve().parent


def data_dir() -> Path:
    bundled = _PKG / "_data"
    if (bundled / "schema").is_dir():
        return bundled
    return _PKG.parent.parent
