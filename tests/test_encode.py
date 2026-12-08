import json
import shutil
import subprocess
from pathlib import Path

import pytest

from seq_tools_pro.cli import main
from tests.images import make_png


def _seq(tmp_path: Path, frames=(1, 2, 3), gap=False) -> None:
    numbers = list(frames)
    if gap:
        numbers = [1, 2, 4]
    for frame in numbers:
        (tmp_path / f"a.{frame}.png").write_bytes(make_png(16, 16))


def test_builds_prores_h264_and_h265_without_running(tmp_path: Path, monkeypatch, capsys):
    _seq(tmp_path)
    called = {"run": False}

    def boom(*_args, **_kwargs):
        called["run"] = True
        raise AssertionError("ffmpeg should not run")

    monkeypatch.setattr(subprocess, "run", boom)
    code = main(
        [
            "encode",
            str(tmp_path),
            "--codec",
            "prores422",
            "--fps",
            "24",
            "--output",
            str(tmp_path / "out.mov"),
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert called["run"] is False
    assert payload["ran"] is False
    argv = payload["argv"]
    assert "prores_ks" in argv
    assert argv[argv.index("-profile:v") + 1] == "2"
    assert "yuv422p10le" in argv
    assert argv[argv.index("-framerate") + 1] == "24"
    assert argv.index("-framerate") < argv.index("-i")
    assert argv.index("-frames:v") > argv.index("-i")
    assert "-n" in argv
    assert "bt709" in argv
    assert payload["command"].split()[0].endswith("ffmpeg") or "ffmpeg" in payload["command"]


def test_codec_aliases_colour_and_percent(tmp_path: Path, capsys):
    (tmp_path / "a%b.1001.png").write_bytes(make_png(4, 4))
    (tmp_path / "a%b.1002.png").write_bytes(make_png(4, 4))
    code = main(
        [
            "encode",
            str(tmp_path / "a%b.1001.png"),
            "--codec",
            "hevc",
            "--fps",
            "24000/1001",
            "--colour-primaries",
            "bt2020",
            "--color-range",
            "pc",
            "--overwrite",
            "--output",
            "out.mp4",
        ]
    )
    text = capsys.readouterr().out
    assert code == 0
    first = text.splitlines()[0]
    assert "libx265" in first
    assert "hvc1" in first
    assert "24000/1001" in first
    assert "bt2020" in first
    assert "-color_range pc" in first or "-color_range 'pc'" in first
    assert "a%%b.%04d.png" in first
    assert "-y" in first.split()
    assert "not run" in text


def test_prores4444_profile(tmp_path: Path, capsys):
    _seq(tmp_path)
    main(
        [
            "--json",
            "encode",
            str(tmp_path),
            "--codec",
            "prores_4444",
            "--fps",
            "23.976",
            "--output",
            "out.mov",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    argv = payload["argv"]
    assert argv[argv.index("-profile:v") + 1] == "4"
    assert "yuva444p10le" in argv
    assert payload["codec"] == "prores4444"


def test_h264_command(tmp_path: Path, capsys):
    _seq(tmp_path)
    main(
        [
            "encode",
            str(tmp_path),
            "--codec",
            "h.264",
            "--fps",
            "25",
            "--output",
            "out.mp4",
            "--json",
        ]
    )
    argv = json.loads(capsys.readouterr().out)["argv"]
    assert "libx264" in argv
    assert "yuv420p" in argv
    assert argv[argv.index("-crf") + 1] == "18"


def test_unknown_codec_is_usage(tmp_path: Path, capsys):
    _seq(tmp_path)
    code = main(["encode", str(tmp_path), "--codec", "av1", "--fps", "24", "--output", "out.mp4"])
    assert code == 64
    assert "unknown codec" in capsys.readouterr().err


def test_gaps_warn_and_run_is_refused(tmp_path: Path, monkeypatch, capsys):
    _seq(tmp_path, gap=True)

    def boom(*_args, **_kwargs):
        raise AssertionError("ffmpeg should not run")

    monkeypatch.setattr("seq_tools_pro.encode.subprocess.run", boom)
    code = main(
        [
            "encode",
            str(tmp_path),
            "--codec",
            "h264",
            "--fps",
            "24",
            "--output",
            "out.mp4",
            "--run",
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["ran"] is False
    assert payload["warnings"]
    assert "Refusing to run" in payload["error"]
    assert "libx264" in payload["argv"]


def test_run_invokes_argv(tmp_path: Path, monkeypatch, capsys):
    _seq(tmp_path)
    seen = {}

    class Result:
        returncode = 0

    def fake_run(argv, **_kwargs):
        seen["argv"] = argv
        return Result()

    monkeypatch.setattr("seq_tools_pro.encode.subprocess.run", fake_run)
    monkeypatch.setattr("seq_tools_pro.ffmpeg_util.shutil.which", lambda name: "/opt/ffmpeg" if name == "ffmpeg" else None)
    code = main(
        [
            "encode",
            str(tmp_path),
            "--codec",
            "h264",
            "--fps",
            "24",
            "--output",
            str(tmp_path / "out.mp4"),
            "--run",
        ]
    )
    text = capsys.readouterr().out
    assert code == 0
    assert seen["argv"][0] == "/opt/ffmpeg"
    assert "libx264" in seen["argv"]
    assert "ran:" in text


def test_encode_runs_when_ffmpeg_present(tmp_path: Path):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    _seq(tmp_path)
    output = tmp_path / "out.mp4"
    code = main(
        [
            "encode",
            str(tmp_path),
            "--codec",
            "h264",
            "--fps",
            "24",
            "--output",
            str(output),
            "--run",
        ]
    )
    assert code == 0
    assert output.stat().st_size > 100


def test_prores_runs_when_ffmpeg_present(tmp_path: Path):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    _seq(tmp_path)
    output = tmp_path / "out.mov"
    code = main(
        [
            "encode",
            str(tmp_path),
            "--codec",
            "prores422",
            "--fps",
            "24",
            "--output",
            str(output),
            "--run",
        ]
    )
    assert code == 0
    assert output.stat().st_size > 100
