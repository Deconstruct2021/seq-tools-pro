"""Tiny synthetic images for tests. Nothing here is a captured frame."""

from __future__ import annotations

import struct
import zlib


def make_png(width: int, height: int, bit_depth: int = 8, color_type: int = 0, fill: int = 0) -> bytes:
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    if bit_depth not in (8, 16):
        raise ValueError("test png bit depth must be 8 or 16")
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    pixel = bytes([fill & 0xFF]) * (bit_depth // 8)
    row = b"\x00" + pixel * (width * channels)
    raw = row * height

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    return signature + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def make_jpeg(width: int, height: int, precision: int = 8, eoi: bool = True) -> bytes:
    """A structural JPEG. It has a start-of-frame and, optionally, an end marker.

    The scan payload is synthetic. It is enough for the header reader and is
    not a picture a browser can show.
    """

    def segment(marker: int, payload: bytes) -> bytes:
        return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload

    sof = struct.pack(">BHHB", precision, height, width, 1) + bytes([1, 0x11, 0])
    sos = bytes([1, 1, 0x00, 0, 63, 0])
    # 0xFF 0x00 is a stuffed byte and must not be treated as an end marker.
    entropy = bytes([0x11, 0xFF, 0x00, 0x22, 0x33])
    data = b"\xff\xd8" + segment(0xC0, sof) + segment(0xDA, sos) + entropy
    if eoi:
        data += b"\xff\xd9"
    return data


def make_tiff(
    width: int,
    height: int,
    bit_depth: int = 8,
    rgb: bool = False,
    big_endian: bool = False,
) -> bytes:
    if bit_depth not in (8, 16):
        raise ValueError("test tiff bit depth must be 8 or 16")
    endian = ">" if big_endian else "<"
    samples = 3 if rgb else 1
    strip = bytes(width * height * samples * (bit_depth // 8))
    photometric = 2 if rgb else 1
    entry_count = 9
    ifd_size = 2 + entry_count * 12 + 4
    extra_at = 8 + ifd_size
    if rgb:
        bits = struct.pack(endian + "HHH", bit_depth, bit_depth, bit_depth)
        strip_at = extra_at + len(bits)
    else:
        bits = b""
        strip_at = extra_at

    def entry(tag: int, type_code: int, count: int, value: bytes) -> bytes:
        if len(value) != 4:
            raise ValueError("tiff inline value must be 4 bytes")
        return struct.pack(endian + "HHI", tag, type_code, count) + value

    def short_inline(value: int) -> bytes:
        return struct.pack(endian + "H", value) + b"\x00\x00"

    def long_inline(value: int) -> bytes:
        return struct.pack(endian + "I", value)

    bits_value = short_inline(bit_depth) if not rgb else long_inline(extra_at)
    entries = [
        entry(256, 4, 1, long_inline(width)),
        entry(257, 4, 1, long_inline(height)),
        entry(258, 3, samples, bits_value),
        entry(259, 3, 1, short_inline(1)),
        entry(262, 3, 1, short_inline(photometric)),
        entry(273, 4, 1, long_inline(strip_at)),
        entry(277, 3, 1, short_inline(samples)),
        entry(278, 4, 1, long_inline(height)),
        entry(279, 4, 1, long_inline(len(strip))),
    ]
    ifd = struct.pack(endian + "H", len(entries)) + b"".join(entries) + struct.pack(endian + "I", 0)
    order = b"MM" if big_endian else b"II"
    header = order + struct.pack(endian + "H", 42) + struct.pack(endian + "I", 8)
    return header + ifd + bits + strip


def _exr_attr(name: str, type_name: str, value: bytes) -> bytes:
    return (
        name.encode("ascii")
        + b"\x00"
        + type_name.encode("ascii")
        + b"\x00"
        + struct.pack("<I", len(value))
        + value
    )


def _exr_chlist(channels: list[tuple[str, int]]) -> bytes:
    parts: list[bytes] = []
    for name, pixel_type in channels:
        parts.append(name.encode("ascii") + b"\x00")
        parts.append(struct.pack("<i", pixel_type))
        parts.append(b"\x00\x00\x00\x00")  # pLinear + 3 reserved bytes
        parts.append(struct.pack("<ii", 1, 1))
    parts.append(b"\x00")
    return b"".join(parts)


def make_exr(
    width: int,
    height: int,
    pixel_type: int = 1,
    compression: int = 0,
    channels: tuple[str, ...] = ("R",),
) -> bytes:
    """Uncompressed or dummy-compressed single-part scanline EXR.

    Chunk payloads are sized to match the header. They are not real
    compressed samples when compression is not 0.
    """

    bytes_per_sample = {0: 4, 1: 2, 2: 4}[pixel_type]
    lines = {0: 1, 1: 1, 2: 1, 3: 16, 4: 32, 5: 16, 6: 32, 7: 32, 8: 32, 9: 256}[compression]
    body = b"".join(
        [
            _exr_attr("channels", "chlist", _exr_chlist([(name, pixel_type) for name in channels])),
            _exr_attr("compression", "compression", bytes([compression])),
            _exr_attr("dataWindow", "box2i", struct.pack("<iiii", 0, 0, width - 1, height - 1)),
            _exr_attr("displayWindow", "box2i", struct.pack("<iiii", 0, 0, width - 1, height - 1)),
            _exr_attr("lineOrder", "lineOrder", bytes([0])),
            _exr_attr("pixelAspectRatio", "float", struct.pack("<f", 1.0)),
            _exr_attr("screenWindowCenter", "v2f", struct.pack("<ff", 0.0, 0.0)),
            _exr_attr("screenWindowWidth", "float", struct.pack("<f", 1.0)),
        ]
    )
    header = b"\x76\x2f\x31\x01" + struct.pack("<I", 2) + body + b"\x00"
    chunk_count = (height + lines - 1) // lines
    chunks: list[bytes] = []
    for index in range(chunk_count):
        y = index * lines
        row_count = min(lines, height - y)
        pixels = bytes(row_count * width * bytes_per_sample * len(channels))
        chunks.append(struct.pack("<iI", y, len(pixels)) + pixels)
    data_at = len(header) + 8 * chunk_count
    offsets = []
    cursor = data_at
    for chunk in chunks:
        offsets.append(cursor)
        cursor += len(chunk)
    table = b"".join(struct.pack("<Q", offset) for offset in offsets)
    return header + table + b"".join(chunks)


def make_exr_tiled(width: int = 4, height: int = 4, tile: int = 2) -> bytes:
    channels = _exr_chlist([("R", 1)])
    tiledesc = struct.pack("<II", tile, tile) + bytes([0])
    body = b"".join(
        [
            _exr_attr("channels", "chlist", channels),
            _exr_attr("compression", "compression", bytes([0])),
            _exr_attr("dataWindow", "box2i", struct.pack("<iiii", 0, 0, width - 1, height - 1)),
            _exr_attr("displayWindow", "box2i", struct.pack("<iiii", 0, 0, width - 1, height - 1)),
            _exr_attr("lineOrder", "lineOrder", bytes([0])),
            _exr_attr("tiles", "tiledesc", tiledesc),
        ]
    )
    # Version 2 with the tiled bit (0x200).
    header = b"\x76\x2f\x31\x01" + struct.pack("<I", 2 | 0x200) + body + b"\x00"
    nx = (width + tile - 1) // tile
    ny = (height + tile - 1) // tile
    chunks: list[bytes] = []
    for y in range(ny):
        for x in range(nx):
            payload = bytes(tile * tile * 2)
            chunks.append(struct.pack("<iiiiI", x, y, 0, 0, len(payload)) + payload)
    data_at = len(header) + 8 * len(chunks)
    cursor = data_at
    offsets = []
    for chunk in chunks:
        offsets.append(cursor)
        cursor += len(chunk)
    table = b"".join(struct.pack("<Q", offset) for offset in offsets)
    return header + table + b"".join(chunks)


def make_exr_multipart(width: int = 2, height: int = 2) -> bytes:
    chunk = b"\x00" * 24
    channels = _exr_chlist([("R", 2)])
    part = b"".join(
        [
            _exr_attr("channels", "chlist", channels),
            _exr_attr("compression", "compression", bytes([0])),
            _exr_attr("chunkCount", "int", struct.pack("<i", 1)),
            _exr_attr("dataWindow", "box2i", struct.pack("<iiii", 0, 0, width - 1, height - 1)),
            _exr_attr("displayWindow", "box2i", struct.pack("<iiii", 0, 0, width - 1, height - 1)),
            _exr_attr("name", "string", b"part\x00"),
            _exr_attr("type", "string", b"scanlineimage\x00"),
        ]
    )
    # One part header, then an empty header, then the offset table.
    # Version 2 with the multipart bit (0x1000).
    header = b"\x76\x2f\x31\x01" + struct.pack("<I", 2 | 0x1000) + part + b"\x00\x00"
    offset = len(header) + 8
    return header + struct.pack("<Q", offset) + chunk


def make_dpx(
    width: int,
    height: int,
    bit_depth: int = 8,
    little: bool = False,
    descriptor: int = 6,
) -> bytes:
    endian = "<" if little else ">"
    components = {6: 1, 50: 3, 51: 4}.get(descriptor, 1)
    image = bytes(width * height * components * (bit_depth // 8))
    header = bytearray(2048)
    header[0:4] = b"XPDS" if little else b"SDPX"
    struct.pack_into(endian + "I", header, 4, 2048)
    header[8:12] = b"V2.0"
    struct.pack_into(endian + "I", header, 16, 2048 + len(image))
    struct.pack_into(endian + "H", header, 770, 1)
    struct.pack_into(endian + "I", header, 772, width)
    struct.pack_into(endian + "I", header, 776, height)
    header[800] = descriptor
    header[803] = bit_depth
    struct.pack_into(endian + "H", header, 806, 0)  # uncompressed
    struct.pack_into(endian + "I", header, 808, 2048)
    return bytes(header) + image
