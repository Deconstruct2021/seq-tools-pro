import json
import os
import subprocess
import sys
from pathlib import Path

from seq_tools_pro.cli import main
from tests.images import make_png


def test_help_and_version(capsys):
    assert main(["--help"]) == 0
    assert "seq-tools-pro" in capsys.readouterr().out
    assert main(["--version"]) == 0
    assert "0.1.0" in capsys.readouterr().out
    assert main(["ls", "--help"]) == 0


def test_usage_exit_codes(tmp_path: Path, capsys):
    assert main([]) == 64
    assert main(["nope"]) == 64
    assert main(["check"]) == 64
    assert main(["check", str(tmp_path / "missing")]) == 64
    assert main(["encode", str(tmp_path), "--fps", "0", "--codec", "h264", "--output", "a.mp4"]) == 64
    capsys.readouterr()


def test_json_flag_before_or_after_command(tmp_path: Path, capsys):
    (tmp_path / "a.1.png").write_bytes(make_png(1, 1))
    (tmp_path / "a.2.png").write_bytes(make_png(1, 1))
    assert main(["--json", "ls", str(tmp_path)]) == 0
    first = json.loads(capsys.readouterr().out)
    assert main(["ls", str(tmp_path), "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert first["sequences"][0]["pattern"] == "a.[1-2]#1.png"
    assert second["sequences"][0]["pattern"] == first["sequences"][0]["pattern"]


def test_check_clean_exit_code(tmp_path: Path, capsys):
    (tmp_path / "a.1.png").write_bytes(make_png(1, 1))
    assert main(["check", str(tmp_path)]) == 0
    assert "ok" in capsys.readouterr().out


def test_module_entrypoint():
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src")
    completed = subprocess.run(
        [sys.executable, "-m", "seq_tools_pro", "--version"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert completed.returncode == 0
    assert "seq-tools-pro 0.1.0" in completed.stdout
