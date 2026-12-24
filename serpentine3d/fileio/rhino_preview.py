"""The preview picture in a .3dm, the one Rhino shows in its Open dialog
and Windows Explorer and Finder show as the file's thumbnail (#257).

rhino3dm has no way to set it, in 8 or 9, so it is written here, into the
file rhino3dm has just written. openNURBS keeps it in the properties
table, the second chunk of the file, as a TCODE_PROPERTIES_COMPRESSED_
PREVIEWIMAGE record (ON_3dmProperties::Write, ON_WindowsBitmap::
WriteCompressed): a Windows BITMAPINFOHEADER as eleven numbers, then the
pixels as an openNURBS compressed buffer (their length, their CRC, a
method byte, and the zlib stream at its best compression in an anonymous
chunk). The pixels are a bottom-up 24 bit DIB, each row padded to a whole
number of four bytes. The record carries a CRC of its own bytes, which
leaves out the chunk nested in it.

Putting a record into the table makes the table longer, and the file's
last chunk keeps the file's length, so both are rewritten; nothing else
in a .3dm says where anything is. Every chunk of the file is walked
before a byte is written and again after, and anything laid out other
than expected is refused with a ValueError, so a preview can never cost
anyone their file.
"""

from __future__ import annotations

import io
import os
import struct
import zlib
from typing import NamedTuple

_SIGNATURE = b"3D Geometry File Format "
_SHORT = 0x80000000                    # TCODE_SHORT: a value, no body
_PROPERTIES = 0x10000014               # TCODE_PROPERTIES_TABLE
_PREVIEW = 0x20008025                  # ..._COMPRESSED_PREVIEWIMAGE
_OLD_PREVIEW = 0x20008023              # ..._PREVIEWIMAGE, before Rhino 3
_APPLICATION = 0x20008024              # TCODE_PROPERTIES_APPLICATION
_END_OF_TABLE = 0xFFFFFFFF
_END_OF_FILE = 0x00007FFF
_ANONYMOUS = 0x40008000                # TCODE_ANONYMOUS_CHUNK, CRC'd


class Preview(NamedTuple):
    width: int
    height: int          # positive: the rows run from the bottom up
    bit_count: int
    bits: bytes          # the palette, if any, then the rows


def chunk(width: int, height: int, bits: bytes) -> bytes:
    """The whole record for a 24 bit bottom-up DIB, as openNURBS writes it."""
    head = struct.pack("<iiihhiiiiii", 40, width, height, 1, 24, 0,
                       len(bits), 0, 0, 0, 0)
    # ON_BinaryArchive::WriteCompressedBuffer compresses only past 128
    # bytes, and then into an anonymous chunk with a CRC of its own.
    method = 1 if len(bits) > 128 else 0
    own = head + struct.pack("<IIB", len(bits), zlib.crc32(bits), method)
    if method:
        z = zlib.compressobj(9)
        stream = z.compress(bits) + z.flush()
        nested = (struct.pack("<Iq", _ANONYMOUS, len(stream) + 4) + stream
                  + struct.pack("<I", zlib.crc32(stream)))
    else:
        own += bits
        nested = b""
    body = own + nested + struct.pack("<I", zlib.crc32(own))
    return struct.pack("<Iq", _PREVIEW, len(body)) + body


def dib(png: bytes) -> tuple[int, int, bytes]:
    """A picture as the width, height and rows a preview record holds."""
    from PySide6.QtGui import QImage
    img = QImage.fromData(png)
    if img.isNull():
        raise ValueError("the preview is not a picture")
    img = img.convertToFormat(QImage.Format.Format_BGR888)
    w, h = img.width(), img.height()
    line = img.bytesPerLine()
    data = bytes(img.constBits())
    pad = bytes(-(w * 3) % 4)
    # A QImage runs from the top down, a DIB from the bottom up.
    return w, h, b"".join(data[y * line:y * line + w * 3] + pad
                          for y in reversed(range(h)))


def add(path: str, png: bytes):
    """Give the .3dm at path this picture as its preview."""
    splice_file(path, chunk(*dib(png)))


def splice(data: bytes, record: bytes) -> bytes:
    """The file with record as its preview, in place of any it had."""
    dst = io.BytesIO()
    _rewrite(io.BytesIO(data), dst, len(data), record)
    out = dst.getvalue()
    _check(io.BytesIO(out), len(out))
    return out


def splice_file(path: str, record: bytes):
    """splice() on a file, copied through a sibling so a .3dm of hundreds
    of megabytes is never held in memory; it replaces the file only once
    the copy has been walked end to end."""
    size = os.path.getsize(path)
    tmp = path + ".preview"
    try:
        with open(path, "rb") as src, open(tmp, "w+b") as dst:
            _rewrite(src, dst, size, record)
            dst.flush()
            _check(dst, dst.tell())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read(data: bytes) -> Preview | None:
    """The preview a .3dm holds, or None if it has none."""
    f = io.BytesIO(data)
    pos, end = _properties(f, len(data))
    for p, tc, value, n in _walk(f, pos + 12, end):
        if tc == _PREVIEW:
            return _decode(data[p + 12:n])
    return None


def _decode(body: bytes) -> Preview:
    _, w, h, _, bit_count, _, _, _, _, _, _ = struct.unpack_from(
        "<iiihhiiiiii", body)
    size, crc, method = struct.unpack_from("<IIB", body, 40)
    if method:
        _, length = struct.unpack_from("<Iq", body, 49)
        bits = zlib.decompress(body[61:61 + length - 4])
    else:
        bits = body[49:49 + size]
    if len(bits) != size or zlib.crc32(bits) != crc:
        raise ValueError("the preview's pixels fail their CRC")
    return Preview(w, h, bit_count, bits)


def _walk(f, pos: int, end: int):
    """(offset, typecode, value, next offset) for each chunk from pos to end."""
    while pos < end:
        f.seek(pos)
        head = f.read(12)
        if len(head) < 12:
            raise ValueError("the file ends inside a chunk")
        tc, value = struct.unpack("<Iq", head)
        nxt = pos + 12 if tc & _SHORT else pos + 12 + value
        if not pos + 12 <= nxt <= end:
            raise ValueError(f"chunk {tc:#x} at {pos} runs past its end")
        yield pos, tc, value, nxt
        pos = nxt


def _properties(f, size: int) -> tuple[int, int]:
    """Where the properties table starts and ends, once the header has
    said this is a Rhino 5 or later file (eight byte chunk lengths)."""
    f.seek(0)
    head = f.read(32)
    if head[:24] != _SIGNATURE or not head[24:].strip().isdigit():
        raise ValueError("not a .3dm")
    if int(head[24:]) < 50:
        raise ValueError("a .3dm from before Rhino 5")
    for pos, tc, _, end in _walk(f, 32, size):
        if tc == _PROPERTIES:
            return pos, end
    raise ValueError("no properties table")


def _check(f, size: int):
    """Every chunk of the file in its place: the properties table ending
    in its end-of-table mark, and the end-of-file chunk last, holding the
    file's length."""
    pos, end = _properties(f, size)
    *_, (_, tc, _, nxt) = _walk(f, pos + 12, end)
    if tc != _END_OF_TABLE or nxt != end:
        raise ValueError("the properties table does not end as it should")
    *_, (pos, tc, value, nxt) = _walk(f, 32, size)
    f.seek(pos + 12)
    if (tc, value, nxt) != (_END_OF_FILE, 8, size) or \
            struct.unpack("<q", f.read(8))[0] != size:
        raise ValueError("the file does not end with its length")


def _rewrite(src, dst, size: int, record: bytes):
    _check(src, size)
    pos, end = _properties(src, size)
    body = bytearray()
    placed = False
    # openNURBS writes the preview after the notes and before the
    # application's name, so it goes where Rhino would put it.
    for p, tc, _, n in _walk(src, pos + 12, end):
        if tc in (_PREVIEW, _OLD_PREVIEW):
            continue
        if not placed and tc in (_APPLICATION, _END_OF_TABLE):
            body += record
            placed = True
        src.seek(p)
        body += src.read(n - p)
    src.seek(0)
    dst.write(src.read(pos))
    dst.write(struct.pack("<Iq", _PROPERTIES, len(body)))
    dst.write(body)
    src.seek(end)
    left = size - 8 - end          # all but the old length, written anew
    while left:
        block = src.read(min(left, 1 << 20))
        if not block:
            raise ValueError("the file is shorter than its chunks say")
        dst.write(block)
        left -= len(block)
    dst.write(struct.pack("<q", dst.tell() + 8))
