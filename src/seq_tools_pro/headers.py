"""Read width, height and bit depth from common image headers.

The readers use the standard library only. They look for a complete header
and for data ranges the header declares. They do not fully decode pixels.

Limits, so a pass here is not a guarantee that the picture is valid:

- PNG: chunk CRCs are checked. The IDAT stream is inflated when the
  uncompressed image is at most 512 MiB. Interlaced PNG is inflated, but
  only non-interlaced images have their reconstructed size checked.
- JPEG: a start-of-frame marker and an end-of-image marker must be present.
  The entropy-coded scan is not decoded.
- TIFF: classic TIFF only. Strip and tile byte ranges must fall inside the
  file. Compressed strips are not inflated. BigTIFF is reported unchecked.
- EXR: single-part scanline chunk ranges, and one-level tiled ranges, are
  checked. Multipart files are checked through their offset tables, not
  through chunk bodies. Deep payloads are not validated. Headers larger
  than 4 MiB are reported truncated.
- DPX: the header file size and the image-data offset are checked.
  Uncompressed 8, 16 and 32-bit elements must contain at least
  width * height * components * bytes-per-sample. 10-bit and 12-bit
  packing is not reconstructed.
- WebP is reported unchecked.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

_PNG_LIMIT = 512 * 1024 * 1024
_EXR_HEADER_CAP = 4 * 1024 * 1024
_EXR_MAGIC = b"\x76\x2f\x31\x01"
_EXR_TILED = 0x200
_EXR_LONG_NAMES = 0x400
_EXR_DEEP = 0x800
_EXR_MULTIPART = 0x1000
# Scanlines stored in one chunk, from the OpenEXR compressors.
_EXR_LINES = {
    0: 1,
    1: 1,
    2: 1,
    3: 16,
    4: 32,
    5: 16,
    6: 32,
    7: 32,
    8: 32,
    9: 256,
}
_SOF = {
    0xC0, 0xC1, 0xC2, 0xC3,
    0xC5, 0xC6, 0xC7,
    0xC9, 0xCA, 0xCB,
    0xCD, 0xCE, 0xCF,
}
# SMPTE 268 descriptor byte -> sample count per pixel.
_DPX_COMPONENTS = {
    1: 1,
    2: 1,
    3: 1,
    4: 1,
    6: 1,
    7: 1,
    8: 1,
    9: 1,
    50: 3,
    51: 4,
    52: 4,
    100: 2,
    102: 3,
    103: 4,
}
_TIFF_TYPE_SIZE = {1: 1, 3: 2, 4: 4}
_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


class _ShortRead(Exception):
    pass


@dataclass
class ImageHeader:
    width: int | None = None
    height: int | None = None
    bit_depth: int | None = None
    sample_format: str = ""
    checked: bool = False
    truncated: bool = False
    reason: str = ""

    def signature(self) -> tuple:
        return (self.width, self.height, self.bit_depth, self.sample_format)

    def describe(self) -> str:
        if self.width is None or self.height is None:
            dims = "?x?"
        else:
            dims = f"{self.width}x{self.height}"
        if self.sample_format and self.bit_depth is not None:
            bits = f"{self.sample_format} {self.bit_depth}-bit"
        elif self.bit_depth is not None:
            bits = f"{self.bit_depth}-bit"
        elif self.sample_format:
            bits = self.sample_format
        else:
            bits = "unknown bit depth"
        return f"{dims} {bits}"


def _trunc(reason: str) -> ImageHeader:
    return ImageHeader(checked=True, truncated=True, reason=reason)


def _unchecked(reason: str) -> ImageHeader:
    return ImageHeader(checked=False, reason=reason)


def _read_exact(fh, count: int) -> bytes:
    data = fh.read(count)
    if len(data) != count:
        raise _ShortRead()
    return data


def read_header(path: Path) -> ImageHeader:
    reader = _READERS.get(path.suffix.lower())
    if reader is None:
        return _unchecked(f"unsupported {path.suffix or 'file'}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        return _trunc(f"unreadable ({exc})")
    try:
        with path.open("rb") as handle:
            return reader(handle, size)
    except OSError as exc:
        return _trunc(f"unreadable ({exc})")


def _read_png(handle, size: int) -> ImageHeader:
    try:
        if _read_exact(handle, 8) != b"\x89PNG\r\n\x1a\n":
            return _trunc("incomplete png")
        width = height = bit_depth = color_type = interlace = None
        idat = bytearray()
        while True:
            header = handle.read(8)
            if len(header) != 8:
                return _trunc("incomplete png")
            length = struct.unpack(">I", header[:4])[0]
            tag = header[4:]
            if length > size:
                return _trunc("incomplete png")
            data = _read_exact(handle, length)
            crc = struct.unpack(">I", _read_exact(handle, 4))[0]
            if (zlib.crc32(tag + data) & 0xFFFFFFFF) != crc:
                return _trunc("png crc mismatch")
            if tag == b"IHDR":
                if length < 13:
                    return _trunc("incomplete png")
                (
                    width,
                    height,
                    bit_depth,
                    color_type,
                    compression,
                    png_filter,
                    interlace,
                ) = struct.unpack(">IIBBBBB", data[:13])
                if compression != 0 or png_filter != 0 or interlace not in (0, 1):
                    return _trunc("incomplete png")
                if width <= 0 or height <= 0:
                    return _trunc("incomplete png")
            elif tag == b"IDAT":
                idat += data
            elif tag == b"IEND":
                break
        if width is None or bit_depth is None or color_type is None or interlace is None:
            return _trunc("incomplete png")
        channels = _PNG_CHANNELS.get(color_type)
        if channels is None or bit_depth not in (1, 2, 4, 8, 16):
            return _trunc("incomplete png")
        row_bytes = (width * channels * bit_depth + 7) // 8
        expected = height * (1 + row_bytes)
        if expected <= _PNG_LIMIT and len(idat) <= _PNG_LIMIT:
            try:
                raw = zlib.decompress(bytes(idat))
            except zlib.error:
                return _trunc("truncated png")
            if len(raw) > _PNG_LIMIT:
                return ImageHeader(width=width, height=height, bit_depth=bit_depth, checked=True)
            if interlace == 0 and len(raw) != expected:
                return _trunc("truncated png")
        return ImageHeader(width=width, height=height, bit_depth=bit_depth, checked=True)
    except _ShortRead:
        return _trunc("incomplete png")


def _next_jpeg_marker(handle) -> int | None:
    byte = handle.read(1)
    if byte != b"\xff":
        return None
    while True:
        byte = handle.read(1)
        if not byte:
            return None
        if byte != b"\xff":
            return byte[0]


def _jpeg_scan_has_eoi(handle, chunk_size: int = 65536) -> bool:
    pending = b""
    while True:
        chunk = handle.read(chunk_size)
        if not chunk:
            return False
        data = pending + chunk
        pending = b""
        index = 0
        limit = len(data)
        while index < limit:
            if data[index] != 0xFF:
                index += 1
                continue
            marker_at = index + 1
            if marker_at >= limit:
                pending = data[index:]
                break
            while marker_at < limit and data[marker_at] == 0xFF:
                marker_at += 1
            if marker_at >= limit:
                pending = data[index:]
                break
            if data[marker_at] == 0xD9:
                return True
            index = marker_at + 1


def _read_jpeg(handle, size: int) -> ImageHeader:
    try:
        if size < 4 or _read_exact(handle, 2) != b"\xff\xd8":
            return _trunc("incomplete jpeg")
        width = height = precision = None
        while True:
            marker = _next_jpeg_marker(handle)
            if marker is None:
                return _trunc("incomplete jpeg")
            if marker == 0xD9:
                return _trunc("incomplete jpeg")
            if marker == 0x01 or 0xD0 <= marker <= 0xD7:
                continue
            segment_length = struct.unpack(">H", _read_exact(handle, 2))[0]
            if segment_length < 2:
                return _trunc("incomplete jpeg")
            payload = _read_exact(handle, segment_length - 2)
            if marker in _SOF:
                if len(payload) < 6:
                    return _trunc("incomplete jpeg")
                precision = payload[0]
                height, width = struct.unpack(">HH", payload[1:5])
                if width <= 0 or height <= 0 or precision <= 0:
                    return _trunc("incomplete jpeg")
            if marker == 0xDA:
                if width is None or height is None or precision is None:
                    return _trunc("incomplete jpeg")
                if not _jpeg_scan_has_eoi(handle):
                    return _trunc("jpeg missing eoi")
                return ImageHeader(
                    width=width,
                    height=height,
                    bit_depth=precision,
                    checked=True,
                )
    except _ShortRead:
        return _trunc("incomplete jpeg")


def _tiff_values(handle, size: int, endian: str, type_code: int, count: int, raw: bytes):
    type_size = _TIFF_TYPE_SIZE.get(type_code)
    if type_size is None or count <= 0 or count > 1_000_000:
        return None
    total = type_size * count
    if total <= 4:
        blob = raw[:total]
    else:
        (offset,) = struct.unpack(endian + "I", raw)
        if offset < 0 or offset + total > size:
            return None
        position = handle.tell()
        handle.seek(offset)
        blob = handle.read(total)
        handle.seek(position)
        if len(blob) != total:
            return None
    code = {1: "B", 3: "H", 4: "I"}[type_code]
    return list(struct.unpack(endian + code * count, blob))


def _read_tiff(handle, size: int) -> ImageHeader:
    try:
        if size < 8:
            return _trunc("incomplete tiff")
        byte_order = _read_exact(handle, 2)
        if byte_order == b"II":
            endian = "<"
        elif byte_order == b"MM":
            endian = ">"
        else:
            return _trunc("incomplete tiff")
        magic = struct.unpack(endian + "H", _read_exact(handle, 2))[0]
        if magic == 43:
            return _unchecked("bigtiff")
        if magic != 42:
            return _trunc("incomplete tiff")
        ifd_offset = struct.unpack(endian + "I", _read_exact(handle, 4))[0]
        if ifd_offset < 8 or ifd_offset + 2 > size:
            return _trunc("incomplete tiff")
        handle.seek(ifd_offset)
        count = struct.unpack(endian + "H", _read_exact(handle, 2))[0]
        if count <= 0 or count > 10000 or ifd_offset + 2 + count * 12 + 4 > size:
            return _trunc("incomplete tiff")
        width = height = None
        bits = None
        strip_offsets = strip_counts = None
        tile_offsets = tile_counts = None
        for _entry in range(count):
            tag, type_code, nvals, raw = struct.unpack(endian + "HHI4s", _read_exact(handle, 12))
            values = None
            if tag in (256, 257, 258, 273, 279, 324, 325):
                values = _tiff_values(handle, size, endian, type_code, nvals, raw)
                if values is None:
                    return _trunc("incomplete tiff")
            if tag == 256 and values:
                width = values[0]
            elif tag == 257 and values:
                height = values[0]
            elif tag == 258 and values:
                bits = tuple(values)
            elif tag == 273 and values:
                strip_offsets = values
            elif tag == 279 and values:
                strip_counts = values
            elif tag == 324 and values:
                tile_offsets = values
            elif tag == 325 and values:
                tile_counts = values
        next_ifd = struct.unpack(endian + "I", _read_exact(handle, 4))[0]
        if next_ifd and (next_ifd < 8 or next_ifd >= size):
            return _trunc("incomplete tiff")
        if not width or not height or not bits:
            return _trunc("incomplete tiff")
        ranges = None
        if strip_offsets is not None or strip_counts is not None:
            if not strip_offsets or not strip_counts or len(strip_offsets) != len(strip_counts):
                return _trunc("incomplete tiff")
            ranges = list(zip(strip_offsets, strip_counts))
        elif tile_offsets is not None or tile_counts is not None:
            if not tile_offsets or not tile_counts or len(tile_offsets) != len(tile_counts):
                return _trunc("incomplete tiff")
            ranges = list(zip(tile_offsets, tile_counts))
        else:
            return _trunc("incomplete tiff")
        for offset, nbytes in ranges:
            if nbytes < 0 or offset < 0 or offset + nbytes > size:
                return _trunc("tiff data exceeds file")
        if any(bit <= 0 or bit > 64 for bit in bits):
            return _trunc("incomplete tiff")
        if all(bit == bits[0] for bit in bits):
            return ImageHeader(width=width, height=height, bit_depth=bits[0], checked=True)
        mixed = "mixed:" + ",".join(str(bit) for bit in bits)
        return ImageHeader(width=width, height=height, sample_format=mixed, checked=True)
    except _ShortRead:
        return _trunc("incomplete tiff")


def _cstring(buf: bytes, pos: int, limit: int) -> tuple[str | None, int]:
    if pos >= len(buf):
        return None, pos
    end = buf.find(b"\x00", pos, pos + limit + 1)
    if end < 0:
        return None, pos
    try:
        text = buf[pos:end].decode("utf-8")
    except UnicodeError:
        return None, pos
    return text, end + 1


def _exr_attributes(buf: bytes, pos: int, max_name: int):
    attributes: dict[str, tuple[str, bytes]] = {}
    while True:
        name, next_pos = _cstring(buf, pos, max_name)
        if name is None:
            return None, pos
        pos = next_pos
        if name == "":
            return attributes, pos
        type_name, next_pos = _cstring(buf, pos, max_name)
        if not type_name:
            return None, pos
        pos = next_pos
        if pos + 4 > len(buf):
            return None, pos
        (length,) = struct.unpack_from("<I", buf, pos)
        pos += 4
        if length < 0 or length > 32 * 1024 * 1024 or pos + length > len(buf):
            return None, pos
        attributes[name] = (type_name, buf[pos : pos + length])
        pos += length


def _exr_chlist(data: bytes) -> list[tuple[str, int]] | None:
    pos = 0
    channels: list[tuple[str, int]] = []
    while pos < len(data):
        if data[pos] == 0:
            return channels or None
        end = data.find(b"\x00", pos)
        if end < 0 or end + 1 + 16 > len(data):
            return None
        name = data[pos:end].decode("ascii", "replace")
        pos = end + 1
        pixel_type = struct.unpack_from("<i", data, pos)[0]
        pos += 16
        channels.append((name, pixel_type))
    return None


def _exr_info(attributes: dict):
    window = attributes.get("dataWindow")
    channels = attributes.get("channels")
    if window is None or channels is None:
        return None
    if window[0] != "box2i" or len(window[1]) != 16:
        return None
    if channels[0] != "chlist":
        return None
    x0, y0, x1, y1 = struct.unpack("<iiii", window[1])
    width = x1 - x0 + 1
    height = y1 - y0 + 1
    if width <= 0 or height <= 0:
        return None
    parsed = _exr_chlist(channels[1])
    if not parsed:
        return None
    formats: list[str] = []
    depths: list[int] = []
    for _name, pixel_type in parsed:
        if pixel_type == 1:
            formats.append("half")
            depths.append(16)
        elif pixel_type == 2:
            formats.append("float")
            depths.append(32)
        elif pixel_type == 0:
            formats.append("uint")
            depths.append(32)
        else:
            return None
    if all(item == formats[0] for item in formats) and all(item == depths[0] for item in depths):
        return width, height, depths[0], formats[0]
    return width, height, None, "mixed"


def _exr_offsets(handle, size: int, pos: int, count: int) -> list[int] | None:
    if count < 0 or count > 50_000_000:
        return None
    need = count * 8
    if pos < 0 or pos + need > size:
        return None
    handle.seek(pos)
    raw = handle.read(need)
    if len(raw) != need:
        return None
    return list(struct.unpack("<" + "Q" * count, raw))


def _bounded_chunks(handle, size: int, offsets: list[int], header_bytes: int) -> str | None:
    for offset in offsets:
        if offset < 8 or offset + header_bytes > size:
            return "exr data exceeds file"
        handle.seek(offset + header_bytes - 4)
        raw = handle.read(4)
        if len(raw) != 4:
            return "exr data exceeds file"
        (packed,) = struct.unpack("<I", raw)
        if offset + header_bytes + packed > size:
            return "exr data exceeds file"
    return None


def _compression_code(attributes: dict) -> int | None:
    item = attributes.get("compression")
    if item is None or item[0] != "compression" or len(item[1]) != 1:
        return None
    return item[1][0]


def _chunk_count_attr(attributes: dict) -> int | None:
    item = attributes.get("chunkCount")
    if item is None or item[0] != "int" or len(item[1]) != 4:
        return None
    (count,) = struct.unpack("<i", item[1])
    return count


def _one_level_tile_count(attributes: dict, width: int, height: int) -> int | None:
    item = attributes.get("tiles")
    if item is None or item[0] != "tiledesc" or len(item[1]) < 9:
        return None
    x_size, y_size = struct.unpack_from("<II", item[1], 0)
    level_mode = item[1][8] & 0x0F
    if x_size <= 0 or y_size <= 0 or level_mode != 0:
        return None
    return ((width + x_size - 1) // x_size) * ((height + y_size - 1) // y_size)


def _exr_payload(handle, size: int, header_end: int, parts: list[dict], width: int, height: int, tiled: bool, deep: bool, multipart: bool) -> str | None:
    if size < header_end:
        return "incomplete exr"
    if deep:
        if size <= header_end:
            return "incomplete exr"
        return None
    if multipart:
        pos = header_end
        for part in parts:
            count = _chunk_count_attr(part)
            if count is None or count < 0:
                return "incomplete exr"
            offsets = _exr_offsets(handle, size, pos, count)
            if offsets is None:
                return "incomplete exr"
            for offset in offsets:
                if offset < 8 or offset >= size:
                    return "exr data exceeds file"
            pos += count * 8
        return None
    part = parts[0]
    compression = _compression_code(part)
    if compression is None or compression not in _EXR_LINES:
        if size <= header_end:
            return "incomplete exr"
        return None
    if tiled:
        count = _one_level_tile_count(part, width, height)
        if count is None:
            if size <= header_end:
                return "incomplete exr"
            return None
        offsets = _exr_offsets(handle, size, header_end, count)
        if offsets is None:
            return "incomplete exr"
        # tileCoord (4 x int32) + packed size (int32) = 20 bytes.
        return _bounded_chunks(handle, size, offsets, 20)
    count = (height + _EXR_LINES[compression] - 1) // _EXR_LINES[compression]
    offsets = _exr_offsets(handle, size, header_end, count)
    if offsets is None:
        return "incomplete exr"
    # y (int32) + packed size (int32) = 8 bytes.
    return _bounded_chunks(handle, size, offsets, 8)


def _read_exr(handle, size: int) -> ImageHeader:
    if size < 8:
        return _trunc("incomplete exr")
    handle.seek(0)
    blob = handle.read(min(size, _EXR_HEADER_CAP))
    if len(blob) < 8 or blob[:4] != _EXR_MAGIC:
        return _trunc("incomplete exr")
    version = struct.unpack_from("<I", blob, 4)[0]
    if (version & 0xFF) != 2:
        return _trunc("incomplete exr")
    tiled = bool(version & _EXR_TILED)
    deep = bool(version & _EXR_DEEP)
    multipart = bool(version & _EXR_MULTIPART)
    max_name = 255 * 255 if (version & _EXR_LONG_NAMES) else 255
    pos = 8
    parts: list[dict] = []
    if multipart:
        while True:
            attributes, pos = _exr_attributes(blob, pos, max_name)
            if attributes is None:
                return _trunc("incomplete exr")
            if not attributes:
                break
            parts.append(attributes)
            if len(parts) > 10000:
                return _trunc("incomplete exr")
        if not parts:
            return _trunc("incomplete exr")
    else:
        attributes, pos = _exr_attributes(blob, pos, max_name)
        if not attributes:
            return _trunc("incomplete exr")
        parts = [attributes]
    info = _exr_info(parts[0])
    if info is None:
        return _trunc("incomplete exr")
    width, height, bit_depth, sample_format = info
    problem = _exr_payload(
        handle, size, pos, parts, width, height, tiled, deep, multipart
    )
    if problem:
        return _trunc(problem)
    return ImageHeader(
        width=width,
        height=height,
        bit_depth=bit_depth,
        sample_format=sample_format,
        checked=True,
    )


def _read_dpx(handle, size: int) -> ImageHeader:
    # Image element 0 encoding ends at byte 808.
    if size < 808:
        return _trunc("incomplete dpx")
    try:
        handle.seek(0)
        magic = _read_exact(handle, 4)
        if magic == b"SDPX":
            endian = ">"
        elif magic == b"XPDS":
            endian = "<"
        else:
            return _trunc("incomplete dpx")
        handle.seek(4)
        image_offset = struct.unpack(endian + "I", _read_exact(handle, 4))[0]
        handle.seek(16)
        file_size = struct.unpack(endian + "I", _read_exact(handle, 4))[0]
        if file_size and size < file_size:
            return _trunc("dpx shorter than header file size")
        handle.seek(772)
        width = struct.unpack(endian + "I", _read_exact(handle, 4))[0]
        height = struct.unpack(endian + "I", _read_exact(handle, 4))[0]
        handle.seek(800)
        descriptor = _read_exact(handle, 1)[0]
        handle.seek(803)
        bit_depth = _read_exact(handle, 1)[0]
        handle.seek(806)
        encoding = struct.unpack(endian + "H", _read_exact(handle, 2))[0]
        if width <= 0 or height <= 0 or bit_depth <= 0 or bit_depth > 64:
            return _trunc("incomplete dpx")
        if image_offset > size or image_offset == size:
            return _trunc("dpx image data exceeds file")
        components = _DPX_COMPONENTS.get(descriptor)
        if components and encoding == 0 and bit_depth in (8, 16, 32):
            expected = width * height * components * (bit_depth // 8)
            if image_offset + expected > size:
                return _trunc("dpx image data exceeds file")
        return ImageHeader(width=width, height=height, bit_depth=bit_depth, checked=True)
    except _ShortRead:
        return _trunc("incomplete dpx")


def _read_webp(_handle, _size: int) -> ImageHeader:
    return _unchecked("webp")


_READERS = {
    ".png": _read_png,
    ".jpg": _read_jpeg,
    ".jpeg": _read_jpeg,
    ".tif": _read_tiff,
    ".tiff": _read_tiff,
    ".exr": _read_exr,
    ".dpx": _read_dpx,
    ".webp": _read_webp,
}
