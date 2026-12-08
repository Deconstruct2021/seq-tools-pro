import os
from pathlib import Path

import pytest

from seq_tools_pro.cli import main
from tests.images import make_png


def test_dry_run_fills_nothing(tmp_path: Path, capsys):
    (tmp_path / "a.1.png").write_bytes(make_png(2, 2))
    (tmp_path / "a.4.png").write_bytes(make_png(2, 2))
    code = main(["fill", str(tmp_path)])
    text = capsys.readouterr().out
    assert code == 0
    assert "dry run" in text
    assert "a.2.png from frame 1" in text
    assert "a.3.png from frame 1" in text
    assert not (tmp_path / "a.2.png").exists()


def test_copy_holds_previous_frame(tmp_path: Path):
    first = make_png(2, 2)
    last = make_png(3, 3)
    (tmp_path / "a.1.png").write_bytes(first)
    (tmp_path / "a.5.png").write_bytes(last)
    assert main(["fill", str(tmp_path / "a.1.png"), "--apply"]) == 0
    for frame in (2, 3, 4):
        path = tmp_path / f"a.{frame}.png"
        assert path.read_bytes() == first
        assert not path.samefile(tmp_path / "a.1.png")
    assert (tmp_path / "a.5.png").read_bytes() == last


def test_hardlink(tmp_path: Path):
    source = tmp_path / "a.10.png"
    source.write_bytes(make_png(2, 2))
    (tmp_path / "a.12.png").write_bytes(make_png(2, 2, bit_depth=16))
    probe = tmp_path / "probe.png"
    try:
        os.link(source, probe)
    except OSError:
        pytest.skip("hard links are not available")
    probe.unlink()
    assert main(["fill", str(source), "--hardlink", "--apply"]) == 0
    filled = tmp_path / "a.11.png"
    assert filled.exists()
    assert filled.samefile(source)


def test_no_gaps(tmp_path: Path, capsys):
    (tmp_path / "a.1.png").write_bytes(b"A")
    (tmp_path / "a.2.png").write_bytes(b"B")
    assert main(["fill", str(tmp_path), "--apply"]) == 0
    assert capsys.readouterr().out == "no gaps to fill\n"


def test_multiple_sequences_need_a_frame(tmp_path: Path, capsys):
    (tmp_path / "a.1.png").write_bytes(b"A")
    (tmp_path / "a.3.png").write_bytes(b"A")
    (tmp_path / "b.1.png").write_bytes(b"B")
    assert main(["fill", str(tmp_path), "--apply"]) == 64
    assert "multiple sequences" in capsys.readouterr().err
    assert not (tmp_path / "a.2.png").exists()
