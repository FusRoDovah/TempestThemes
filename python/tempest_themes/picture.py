"""Check a theme's background picture (backdrop.png, backdrop.jpg or backdrop.webp).

A picture is never decoded here. Its first bytes must say it is a PNG, JPEG or WebP file of the
type its name says, and its header must give a size within limits, so that a small file cannot
unpack into a picture too large to show. Browsers decode it later, as they do any image.
"""
from __future__ import annotations

import base64
import struct
from pathlib import Path

FORMATS = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
FILES = tuple(f"backdrop.{ext}" for ext in FORMATS)
MAX_BACKDROP_BYTES = 6 * 1024 * 1024
MAX_SIDE = 10000
MAX_PIXELS = 40_000_000


class PictureError(ValueError):
    pass


def _png(raw: bytes) -> tuple[int, int]:
    if len(raw) < 24 or raw[12:16] != b"IHDR":
        raise PictureError("the PNG file is damaged")
    return struct.unpack(">II", raw[16:24])


def _jpeg(raw: bytes) -> tuple[int, int]:
    at = 2
    while at + 4 <= len(raw):
        if raw[at] != 0xFF:
            raise PictureError("the JPEG file is damaged")
        marker = raw[at + 1]
        if marker == 0xFF:  # fill byte
            at += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:  # markers without a length
            at += 2
            continue
        length = struct.unpack(">H", raw[at + 2:at + 4])[0]
        if length < 2:
            raise PictureError("the JPEG file is damaged")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if at + 9 > len(raw):
                break
            height, width = struct.unpack(">HH", raw[at + 5:at + 9])
            return width, height
        if marker == 0xDA:  # image data starts before any size was given
            break
        at += 2 + length
    raise PictureError("the JPEG file does not say how large it is")


def _webp(raw: bytes) -> tuple[int, int]:
    kind = raw[12:16]
    if kind == b"VP8 " and len(raw) >= 30 and raw[23:26] == b"\x9d\x01\x2a":
        width, height = struct.unpack("<HH", raw[26:30])
        return width & 0x3FFF, height & 0x3FFF
    if kind == b"VP8L" and len(raw) >= 25 and raw[20] == 0x2F:
        bits = struct.unpack("<I", raw[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X" and len(raw) >= 30:
        return int.from_bytes(raw[24:27], "little") + 1, int.from_bytes(raw[27:30], "little") + 1
    raise PictureError("the WebP file is damaged")


def picture_info(raw: bytes) -> tuple[str, int, int]:
    """(extension, width, height) of a PNG, JPEG or WebP picture. Raises PictureError for anything else."""
    if not isinstance(raw, (bytes, bytearray)):
        raise PictureError("the picture must be bytes")
    if len(raw) > MAX_BACKDROP_BYTES:
        raise PictureError(f"the picture is larger than {MAX_BACKDROP_BYTES // (1024 * 1024)} MB")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        ext, (width, height) = "png", _png(raw)
    elif raw.startswith(b"\xff\xd8\xff"):
        ext, (width, height) = "jpg", _jpeg(raw)
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ext, (width, height) = "webp", _webp(raw)
    else:
        raise PictureError("the picture must be a PNG, JPEG or WebP file")
    if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE) or width * height > MAX_PIXELS:
        raise PictureError(f"the picture is {width}x{height}; at most {MAX_SIDE} on a side and 40 megapixels are allowed")
    return ext, width, height


def check_picture(raw: bytes, file: str | None = None) -> str:
    """Check a picture, and that it matches its file name if one is given. Returns the file name it needs."""
    ext = picture_info(raw)[0]
    needed = f"backdrop.{ext}"
    if file is not None and file != needed:
        raise PictureError(f"the picture is a {ext.upper()} file, so it must be called {needed}")
    return needed


def read_picture(source: bytes | str | Path) -> bytes:
    """The bytes of a picture given as bytes or as a file path; a file is size-checked before it is read."""
    if isinstance(source, (bytes, bytearray)):
        return bytes(source)
    path = Path(source)
    if path.stat().st_size > MAX_BACKDROP_BYTES:
        raise PictureError(f"the picture is larger than {MAX_BACKDROP_BYTES // (1024 * 1024)} MB")
    return path.read_bytes()


def data_url(raw: bytes) -> str:
    """The picture as a data: URL, for an app's page."""
    return f"data:{FORMATS[picture_info(raw)[0]]};base64," + base64.b64encode(raw).decode("ascii")
