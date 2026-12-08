import shutil
from pathlib import Path

import pytest

from seq_tools_pro.contact import build_contact_argv
from seq_tools_pro.ffmpeg_util import escape_filter_path
from seq_tools_pro.cli import main
from seq_tools_pro.headers import read_header
from seq_tools_pro.sequences import load_one_sequence
from tests.images import make_png


def _frames(tmp_path: Path, count: int = 4) -> None:
    for frame in range(10, 10 + count):
        (tmp_path / f"shot.{frame}.png").write_bytes(make_png(8, 8))


def test_filter_path_escapes_drive_colon():
    escaped = escape_filter_path("C:\\Windows\\Fonts\\arial.ttf")
    assert escaped == "C\\:/Windows/Fonts/arial.ttf"
    assert escape_filter_path("/tmp/font name.ttf") == "/tmp/font name.ttf"


def test_command_keeps_every_nth_frame(tmp_path: Path):
    _frames(tmp_path)
    sequence = load_one_sequence(tmp_path)
    argv, frames = build_contact_argv(
        sequence,
        ffmpeg="ffmpeg",
        every=2,
        columns=2,
        width=64,
        height=None,
        output=tmp_path / "sheet.png",
    )
    assert frames == [10, 12]
    text = " ".join(argv)
    assert "shot.10.png" in text
    assert "shot.12.png" in text
    assert "shot.11.png" not in text
    assert "text='10'" in text
    assert "text='12'" in text
    assert "tile=" in text
    assert "-y" in argv


def test_contact_runs_when_ffmpeg_present(tmp_path: Path, capsys):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    _frames(tmp_path)
    output = tmp_path / "sheet.png"
    code = main(
        [
            "contact",
            str(tmp_path),
            "--every",
            "2",
            "--cols",
            "2",
            "--width",
            "64",
            "--output",
            str(output),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert output.is_file()
    header = read_header(output)
    assert header.checked and not header.truncated
    assert header.width and header.width > 0


def test_contact_missing_ffmpeg(tmp_path: Path, capsys, monkeypatch):
    _frames(tmp_path, count=1)
    monkeypatch.setattr("seq_tools_pro.ffmpeg_util.shutil.which", lambda _name: None)
    code = main(["contact", str(tmp_path)])
    captured = capsys.readouterr()
    assert code == 1
    assert "ffmpeg" in captured.err.lower()
    code = main(["contact", str(tmp_path), "--ffmpeg", str(tmp_path / "missing-ffmpeg")])
    captured = capsys.readouterr()
    assert code == 64
    assert "ffmpeg not found" in captured.err
