import json
import os
from pathlib import Path

import pytest

from seq_tools_pro.cli import main
from seq_tools_pro.errors import ToolError
from seq_tools_pro.sequences import load_one_sequence
from tests.images import make_png


def _seq(tmp_path: Path, frames: dict[int, bytes], pad: int = 1) -> None:
    for frame, body in frames.items():
        (tmp_path / f"a.{frame:0{pad}d}.png").write_bytes(body)


def test_dry_run_does_not_touch_files(tmp_path: Path, capsys):
    _seq(tmp_path, {1: b"A", 2: b"B"})
    code = main(["renumber", str(tmp_path / "a.1.png"), "--start", "10", "--pad", "4"])
    captured = capsys.readouterr()
    assert code == 0
    assert "dry run" in captured.out
    assert "pass --apply" in captured.out
    assert (tmp_path / "a.1.png").read_bytes() == b"A"
    assert not (tmp_path / "a.0010.png").exists()
    assert list(tmp_path.glob("seq-tools-pro-undo-*.json")) == []


def test_apply_start_preserves_gaps_and_undo(tmp_path: Path, capsys):
    _seq(tmp_path, {10: b"A", 11: b"B", 13: b"C"})
    code = main(
        [
            "renumber",
            str(tmp_path / "a.10.png"),
            "--start",
            "100",
            "--pad",
            "3",
            "--apply",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["applied"]
    assert (tmp_path / "a.100.png").read_bytes() == b"A"
    assert (tmp_path / "a.101.png").read_bytes() == b"B"
    assert (tmp_path / "a.103.png").read_bytes() == b"C"
    assert not (tmp_path / "a.102.png").exists()
    logs = list(tmp_path.glob("seq-tools-pro-undo-*.json"))
    assert len(logs) == 1
    log = json.loads(logs[0].read_text(encoding="utf-8"))
    assert log["directory"] == "."
    assert log["moves"][0] == {"from": "a.10.png", "to": "a.100.png"}

    restore = main(["renumber", "--undo", str(logs[0]), "--apply"])
    assert restore == 0
    assert (tmp_path / "a.10.png").read_bytes() == b"A"
    assert (tmp_path / "a.13.png").read_bytes() == b"C"
    assert not (tmp_path / "a.100.png").exists()
    capsys.readouterr()


def test_offset_overlap_is_two_phase(tmp_path: Path):
    _seq(tmp_path, {1: b"A", 2: b"B", 3: b"C"})
    code = main(["renumber", str(tmp_path), "--offset", "1", "--apply"])
    assert code == 0
    assert not (tmp_path / "a.1.png").exists()
    assert (tmp_path / "a.2.png").read_bytes() == b"A"
    assert (tmp_path / "a.3.png").read_bytes() == b"B"
    assert (tmp_path / "a.4.png").read_bytes() == b"C"
    leftovers = [path.name for path in tmp_path.iterdir() if "seqtmp" in path.name]
    assert leftovers == []


def test_external_collision_changes_nothing(tmp_path: Path, capsys):
    _seq(tmp_path, {1: b"A", 2: b"B"})
    (tmp_path / "a.0001.png").write_bytes(b"KEEP")
    code = main(["renumber", str(tmp_path / "a.1.png"), "--pad", "4", "--apply"])
    captured = capsys.readouterr()
    assert code == 1
    assert "refusing to overwrite" in captured.err
    assert (tmp_path / "a.1.png").read_bytes() == b"A"
    assert (tmp_path / "a.0001.png").read_bytes() == b"KEEP"
    assert list(tmp_path.glob("seq-tools-pro-undo-*.json")) == []


def test_padding_too_small_is_usage_error(tmp_path: Path, capsys):
    _seq(tmp_path, {1000: b"A"})
    code = main(["renumber", str(tmp_path), "--pad", "3"])
    assert code == 64
    assert "does not fit" in capsys.readouterr().err
    assert (tmp_path / "a.1000.png").read_bytes() == b"A"


def test_negative_result_is_usage_error(tmp_path: Path, capsys):
    _seq(tmp_path, {5: b"A"})
    code = main(["renumber", str(tmp_path), "--offset", "-6", "--apply"])
    assert code == 64
    assert (tmp_path / "a.5.png").read_bytes() == b"A"
    capsys.readouterr()


def test_undo_dry_run_does_not_restore(tmp_path: Path, capsys):
    _seq(tmp_path, {1: b"A"})
    assert main(["renumber", str(tmp_path), "--offset", "1", "--apply"]) == 0
    log = next(tmp_path.glob("seq-tools-pro-undo-*.json"))
    capsys.readouterr()
    assert main(["renumber", "--undo", str(log)]) == 0
    assert "dry run" in capsys.readouterr().out
    assert (tmp_path / "a.2.png").read_bytes() == b"A"
    assert not (tmp_path / "a.1.png").exists()


def test_rollback_on_failed_second_phase(tmp_path: Path, monkeypatch):
    _seq(tmp_path, {1: b"A", 2: b"B", 3: b"C"})
    real = os.replace

    def wrapped(src, dst):
        source = Path(src)
        destination = Path(dst)
        if (
            destination.name == "a.3.png"
            and ".seq-tools-pro-rb-" not in source.name
            and source.suffix == ".seqtmp"
        ):
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(os, "replace", wrapped)
    sequence = load_one_sequence(tmp_path)
    from seq_tools_pro.renumber import apply_renames, plan_renumber

    renames = plan_renumber(sequence, offset=1)
    with pytest.raises(ToolError, match="rolled back"):
        apply_renames(renames)
    assert (tmp_path / "a.1.png").read_bytes() == b"A"
    assert (tmp_path / "a.2.png").read_bytes() == b"B"
    assert (tmp_path / "a.3.png").read_bytes() == b"C"
    assert [path.name for path in tmp_path.iterdir() if "seqtmp" in path.name] == []


def test_bad_undo_log_does_not_rename(tmp_path: Path, capsys):
    _seq(tmp_path, {1: b"A"})
    code = main(
        [
            "renumber",
            str(tmp_path),
            "--offset",
            "1",
            "--apply",
            "--undo-log",
            str(tmp_path / "missing" / "undo.json"),
        ]
    )
    assert code == 64
    assert "undo log" in capsys.readouterr().err
    assert (tmp_path / "a.1.png").read_bytes() == b"A"
    assert not (tmp_path / "a.2.png").exists()


def test_missing_operation_is_usage(tmp_path: Path):
    _seq(tmp_path, {1: b"A"})
    assert main(["renumber", str(tmp_path)]) == 64


def test_pad_and_offset_json_names(tmp_path: Path, capsys):
    _seq(tmp_path, {8: b"A", 9: b"B"})
    code = main(["renumber", str(tmp_path), "--offset", "-7", "--pad", "4", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["applied"] is False
    assert payload["renames"] == [
        {"from": "a.8.png", "to": "a.0001.png"},
        {"from": "a.9.png", "to": "a.0002.png"},
    ]
