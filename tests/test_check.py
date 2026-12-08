import json
from pathlib import Path

from seq_tools_pro.check import check_path, format_check
from seq_tools_pro.cli import main
from tests.images import make_jpeg, make_png


def test_clean_sequence(tmp_path: Path):
    for frame in range(1, 4):
        (tmp_path / f"a.{frame}.png").write_bytes(make_png(2, 2, bit_depth=8, fill=frame))
    payload = check_path(tmp_path)
    assert payload["ok"]
    text = format_check(payload)
    assert "a.[1-3]#1.png" in text
    assert "\n  ok\n" in text


def test_reports_every_problem_kind(tmp_path: Path, capsys):
    (tmp_path / "a.1.png").write_bytes(make_png(4, 4, bit_depth=8))
    (tmp_path / "a.2.png").write_bytes(b"")
    (tmp_path / "a.3.png").write_bytes(make_png(4, 4)[:10])
    # Frame 4 is missing. Frame 5 differs in size and bit depth.
    (tmp_path / "a.5.png").write_bytes(make_png(2, 2, bit_depth=16))
    same = make_png(4, 4, bit_depth=8)
    (tmp_path / "a.6.png").write_bytes(same)
    (tmp_path / "a.7.png").write_bytes(same)
    # Same pixels as frame 1 would be, but a different size so it is not a
    # consecutive duplicate of frame 7. Frame 1 and frame 6 match and are not
    # consecutive, so they are not reported.
    (tmp_path / "a.8.png").write_bytes(make_png(4, 5, bit_depth=8))

    payload = check_path(tmp_path)
    assert not payload["ok"]
    sequence = payload["sequences"][0]
    assert sequence["missing"] == [{"start": 4, "end": 4}]
    assert sequence["zero_byte"] == [2]
    assert sequence["truncated"][0]["frame"] == 3
    assert sequence["mismatch"][0]["frame"] == 5
    assert sequence["mismatch"][0]["reference_frame"] == 1
    assert sequence["duplicate"] == [
        {"frame": 7, "matches": 6, "message": "frame 7 matches frame 6"}
    ]
    text = format_check(payload)
    assert "missing: 4" in text
    assert "zero-byte: 2" in text
    assert "truncated: 3" in text
    assert "mismatch:" in text
    assert "duplicate: frame 7 matches frame 6" in text

    code = main(["check", str(tmp_path)])
    captured = capsys.readouterr()
    assert code == 1
    assert "missing: 4" in captured.out


def test_non_consecutive_identical_files_are_not_duplicates(tmp_path: Path):
    body = make_png(2, 2)
    (tmp_path / "a.1.png").write_bytes(body)
    (tmp_path / "a.2.png").write_bytes(make_png(2, 2, bit_depth=16))
    (tmp_path / "a.3.png").write_bytes(body)
    payload = check_path(tmp_path)
    assert payload["sequences"][0]["duplicate"] == []
    assert payload["sequences"][0]["mismatch"]


def test_reference_skips_truncated_first_frame(tmp_path: Path):
    (tmp_path / "a.1.jpg").write_bytes(make_jpeg(4, 4)[:8])
    (tmp_path / "a.2.jpg").write_bytes(make_jpeg(4, 4))
    (tmp_path / "a.3.jpg").write_bytes(make_jpeg(5, 4))
    mismatch = check_path(tmp_path)["sequences"][0]["mismatch"]
    assert mismatch[0]["reference_frame"] == 2
    assert mismatch[0]["frame"] == 3


def test_webp_unchecked_is_still_clean(tmp_path: Path, capsys):
    (tmp_path / "a.1.webp").write_bytes(b"not-a-real-webp-but-nonzero")
    (tmp_path / "a.2.webp").write_bytes(b"different")
    code = main(["--json", "check", str(tmp_path)])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert code == 0
    assert payload["ok"]
    assert payload["sequences"][0]["unchecked"][0]["message"] == "webp"
    text_code = main(["check", str(tmp_path)])
    text = capsys.readouterr().out
    assert text_code == 0
    assert "ok" in text
    assert "unchecked:" in text


def test_zero_byte_consecutive_also_duplicate(tmp_path: Path):
    (tmp_path / "a.1.png").write_bytes(b"")
    (tmp_path / "a.2.png").write_bytes(b"")
    sequence = check_path(tmp_path)["sequences"][0]
    assert sequence["zero_byte"] == [1, 2]
    assert sequence["duplicate"][0]["matches"] == 1
