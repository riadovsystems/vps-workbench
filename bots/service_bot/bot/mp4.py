"""Width, height and duration of an MP4 file, without ffprobe.

Without them Telegram guesses the shape of a video, and a vertical one looks wrong in some applications. The numbers are
in the boxes of the file: `moov/mvhd` has the duration, `moov/trak/tkhd` the size and the rotation.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator


def _boxes(data: bytes, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """(type, start of the content, end) of every box; stops at a broken size."""
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        header = 8
        if size == 1:
            size, header = struct.unpack_from(">Q", data, start + 8)[0], 16
        elif size == 0:
            size = end - start
        if size < header or start + size > end:
            return
        yield kind, start + header, start + size
        start += size


def _find(data: bytes, start: int, end: int, *path: bytes) -> tuple[int, int] | None:
    for kind, body, stop in _boxes(data, start, end):
        if kind == path[0]:
            return _find(data, body, stop, *path[1:]) if len(path) > 1 else (body, stop)
    return None


def _duration(data: bytes, body: int) -> int:
    form, place = (">IQ", body + 20) if data[body] == 1 else (">II", body + 12)
    scale, length = struct.unpack_from(form, data, place)
    unknown = not scale or length in (0, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF)
    return 0 if unknown else max(1, round(length / scale))


def video_info(data: bytes) -> dict[str, int]:
    """`width`, `height` and, if it is known, `duration`; empty if the file could not be read."""
    try:
        moov = _find(data, 0, len(data), b"moov")
        for kind, body, stop in _boxes(data, *moov) if moov else ():
            handler = _find(data, body, stop, b"mdia", b"hdlr") if kind == b"trak" else None
            track = _find(data, body, stop, b"tkhd")
            if not handler or not track or data[handler[0] + 8 : handler[0] + 12] != b"vide":
                continue
            matrix = track[0] + (52 if data[track[0]] == 1 else 40)
            a, _, _, _, d = struct.unpack_from(">5i", data, matrix)
            width, height = (side >> 16 for side in struct.unpack_from(">II", data, matrix + 36))
            if not width or not height:
                continue
            if a == d == 0:  # turned by 90 or 270 degrees
                width, height = height, width
            info = {"width": width, "height": height}
            header = _find(data, *moov, b"mvhd")
            duration = _duration(data, header[0]) if header else 0
            return info | ({"duration": duration} if duration else {})
    except struct.error, IndexError:
        pass
    return {}
