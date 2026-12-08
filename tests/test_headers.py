import zlib
from pathlib import Path

from seq_tools_pro.headers import _jpeg_scan_has_eoi, read_header
from tests.images import (
    make_dpx,
    make_exr,
    make_exr_multipart,
    make_exr_tiled,
    make_jpeg,
    make_png,
    make_tiff,
)


def _write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def test_png_dimensions_and_bit_depth(tmp_path: Path):
    header = read_header(_write(tmp_path / "a.png", make_png(4, 6, bit_depth=8)))
    assert header.checked and not header.truncated
    assert (header.width, header.height, header.bit_depth) == (4, 6, 8)
    deep = read_header(_write(tmp_path / "b.png", make_png(3, 2, bit_depth=16, color_type=2)))
    assert (deep.width, deep.height, deep.bit_depth) == (3, 2, 16)


def test_png_truncated_and_bad_crc(tmp_path: Path):
    chopped = read_header(_write(tmp_path / "chop.png", make_png(4, 4)[:-20]))
    assert chopped.truncated
    data = bytearray(make_png(2, 2))
    data[20] ^= 0xFF
    bad = read_header(_write(tmp_path / "crc.png", bytes(data)))
    assert bad.truncated
    assert bad.reason == "png crc mismatch"


def test_png_inflated_truncation(tmp_path: Path):
    data = bytearray(make_png(2, 2))
    start = data.find(b"IDAT")
    # Flip a compressed byte and repair that chunk's CRC so only inflate fails.
    payload_at = start + 4
    length = int.from_bytes(data[start - 4 : start], "big")
    data[payload_at + 2] ^= 0xFF
    crc = zlib.crc32(bytes(data[start : payload_at + length])) & 0xFFFFFFFF
    data[payload_at + length : payload_at + length + 4] = crc.to_bytes(4, "big")
    header = read_header(_write(tmp_path / "bad.png", bytes(data)))
    assert header.truncated
    assert header.reason == "truncated png"


def test_jpeg_header_and_missing_eoi(tmp_path: Path):
    good = read_header(_write(tmp_path / "a.jpeg", make_jpeg(11, 7, precision=8)))
    assert good.checked and not good.truncated
    assert (good.width, good.height, good.bit_depth) == (11, 7, 8)
    wide = read_header(_write(tmp_path / "b.jpg", make_jpeg(2, 9, precision=12)))
    assert wide.bit_depth == 12
    missing = read_header(_write(tmp_path / "c.jpg", make_jpeg(2, 2, eoi=False)))
    assert missing.truncated
    assert missing.reason == "jpeg missing eoi"
    cut = read_header(_write(tmp_path / "d.jpg", make_jpeg(2, 2)[:12]))
    assert cut.truncated


def test_jpeg_eoi_split_across_reads():
    import io

    payload = b"\x01\x02\xff" + b"\xff\xd9"
    found = _jpeg_scan_has_eoi(io.BytesIO(payload), chunk_size=3)
    assert found
    assert _jpeg_scan_has_eoi(io.BytesIO(b"\x01\x02\x03"), chunk_size=2) is False


def test_tiff_gray_rgb_and_endian(tmp_path: Path):
    gray = read_header(_write(tmp_path / "g.tif", make_tiff(5, 4, bit_depth=8)))
    assert (gray.width, gray.height, gray.bit_depth) == (5, 4, 8)
    rgb = read_header(_write(tmp_path / "c.tiff", make_tiff(2, 2, bit_depth=16, rgb=True)))
    assert (rgb.width, rgb.height, rgb.bit_depth) == (2, 2, 16)
    be = read_header(_write(tmp_path / "m.tif", make_tiff(8, 3, big_endian=True)))
    assert (be.width, be.height, be.bit_depth) == (8, 3, 8)
    short = make_tiff(4, 4)
    # Keep the header's strip pointer, drop the pixels.
    chopped = read_header(_write(tmp_path / "bad.tif", short[: len(short) - 4]))
    assert chopped.truncated
    assert chopped.reason == "tiff data exceeds file"


def test_tiff_bigtiff_unchecked(tmp_path: Path):
    data = b"II" + struct_bigtiff()
    header = read_header(_write(tmp_path / "big.tif", data))
    assert not header.checked
    assert header.reason == "bigtiff"
    assert not header.truncated


def struct_bigtiff() -> bytes:
    import struct

    return struct.pack("<H", 43) + b"\x00" * 12


def test_exr_scanline_tile_and_multipart(tmp_path: Path):
    half = read_header(_write(tmp_path / "h.exr", make_exr(2, 3, pixel_type=1)))
    assert half.checked and not half.truncated
    assert (half.width, half.height, half.bit_depth, half.sample_format) == (2, 3, 16, "half")
    floating = read_header(_write(tmp_path / "f.exr", make_exr(1, 1, pixel_type=2, channels=("B", "G", "R"))))
    assert floating.bit_depth == 32
    assert floating.sample_format == "float"
    zipped = read_header(_write(tmp_path / "z.exr", make_exr(4, 20, compression=3)))
    assert zipped.checked and zipped.height == 20
    tiled = read_header(_write(tmp_path / "t.exr", make_exr_tiled()))
    assert tiled.checked and (tiled.width, tiled.height) == (4, 4)
    multi = read_header(_write(tmp_path / "m.exr", make_exr_multipart()))
    assert multi.checked and multi.sample_format == "float"
    assert (multi.width, multi.height, multi.bit_depth) == (2, 2, 32)


def test_exr_truncated(tmp_path: Path):
    whole = make_exr(2, 2)
    short = read_header(_write(tmp_path / "s.exr", whole[:-5]))
    assert short.truncated
    assert short.reason == "exr data exceeds file"
    cut = read_header(_write(tmp_path / "c.exr", whole[:20]))
    assert cut.truncated


def test_dpx_both_endians_and_truncation(tmp_path: Path):
    big = read_header(_write(tmp_path / "b.dpx", make_dpx(6, 5, bit_depth=8)))
    assert big.checked and (big.width, big.height, big.bit_depth) == (6, 5, 8)
    little = read_header(_write(tmp_path / "l.dpx", make_dpx(3, 3, bit_depth=16, little=True, descriptor=50)))
    assert (little.width, little.height, little.bit_depth) == (3, 3, 16)
    original = make_dpx(4, 2)
    # Declared file size stays at the full length while the bytes are cut.
    chopped = read_header(_write(tmp_path / "c.dpx", original[:-10]))
    assert chopped.truncated
    assert chopped.reason == "dpx shorter than header file size"
    tiny = read_header(_write(tmp_path / "t.dpx", original[:100]))
    assert tiny.truncated


def test_webp_unchecked(tmp_path: Path):
    header = read_header(_write(tmp_path / "a.webp", b"RIFFxxxxWEBP"))
    assert not header.checked
    assert not header.truncated
    assert header.reason == "webp"
