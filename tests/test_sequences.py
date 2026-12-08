from pathlib import Path

import pytest

from seq_tools_pro.errors import UsageError
from seq_tools_pro.sequences import (
    detect_sequences,
    format_ls,
    load_one_sequence,
    load_sequences,
    ls_payload,
    parse_frame_name,
)


def _touch(directory: Path, name: str, body: bytes = b"x") -> None:
    (directory / name).write_bytes(body)


def test_parse_last_digit_run_and_padding():
    assert parse_frame_name("shot.1001.exr") == ("shot.", 1001, 4, ".exr")
    assert parse_frame_name("shot_0042.png") == ("shot_", 42, 4, ".png")
    assert parse_frame_name("shot-010.dpx") == ("shot-", 10, 3, ".dpx")
    assert parse_frame_name("shot010.tif") == ("shot", 10, 3, ".tif")
    assert parse_frame_name("comp_v2.0042.jpeg") == ("comp_v2.", 42, 4, ".jpeg")
    assert parse_frame_name("1001.tiff") == ("", 1001, 4, ".tiff")
    assert parse_frame_name("shot.0.webp") == ("shot.", 0, 1, ".webp")
    assert parse_frame_name("shot.00.png") == ("shot.", 0, 2, ".png")
    assert parse_frame_name("preview.jpg") is None
    assert parse_frame_name("notes.txt") is None
    assert parse_frame_name("shot.1001") is None
    assert parse_frame_name("._shot.1001.exr") is None
    assert parse_frame_name("shot.1001.PNG") == ("shot.", 1001, 4, ".PNG")


def test_multiple_sequences_padding_and_gaps(tmp_path: Path):
    for frame in (1001, 1002, 1004):
        _touch(tmp_path, f"shot.{frame}.exr")
    for frame in (1, 2, 3):
        _touch(tmp_path, f"plate_{frame:04d}.png")
    _touch(tmp_path, "shot.0999.exr")
    _touch(tmp_path, "shot.999.exr")
    _touch(tmp_path, "readme.txt")
    _touch(tmp_path, "still.exr")
    _touch(tmp_path, "._shot.1005.exr")
    nested = tmp_path / "nested"
    nested.mkdir()
    _touch(nested, "other.1.png")

    found = detect_sequences(tmp_path)
    patterns = [seq.pattern() for seq in found]
    assert patterns == [
        "plate_[1-3]#4.png",
        "shot.[999-999]#3.exr",
        "shot.[999-1004]#4.exr",
    ]
    padded = next(seq for seq in found if seq.padding == 4 and seq.suffix == ".exr")
    assert padded.gap_ranges() == [(1000, 1000), (1003, 1003)]
    assert padded.frames[999].name == "shot.0999.exr"
    assert len(list(nested.iterdir())) == 1


def test_ls_text_and_json(tmp_path: Path):
    _touch(tmp_path, "a.1.png")
    _touch(tmp_path, "a.3.png")
    payload = ls_payload(tmp_path)
    assert payload["sequences"][0]["pattern"] == "a.[1-3]#1.png"
    assert payload["sequences"][0]["frame_count"] == 2
    assert payload["sequences"][0]["gaps"] == [{"start": 2, "end": 2}]
    text = format_ls(payload)
    assert "a.[1-3]#1.png" in text
    assert "frames: 2" in text
    assert "gaps: 2" in text


def test_ls_empty(tmp_path: Path):
    payload = ls_payload(tmp_path)
    assert payload["sequences"] == []
    assert format_ls(payload) == "no sequences\n"


def test_file_path_selects_one_sequence(tmp_path: Path):
    _touch(tmp_path, "a.1.png")
    _touch(tmp_path, "a.2.png")
    _touch(tmp_path, "b.1.png")
    _directory, sequences = load_sequences(tmp_path / "a.2.png")
    assert len(sequences) == 1
    assert sequences[0].prefix == "a."
    with pytest.raises(UsageError, match="multiple sequences"):
        load_one_sequence(tmp_path)
    assert load_one_sequence(tmp_path / "b.1.png").prefix == "b."


def test_missing_path(tmp_path: Path):
    with pytest.raises(UsageError, match="path not found"):
        load_sequences(tmp_path / "missing")
