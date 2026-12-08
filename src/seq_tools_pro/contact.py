"""Build a contact sheet with the user's ffmpeg."""

from __future__ import annotations

import math
import shlex
import subprocess
from pathlib import Path

from seq_tools_pro.errors import ToolError, UsageError
from seq_tools_pro.ffmpeg_util import escape_filter_path, find_font
from seq_tools_pro.sequences import Sequence

MAX_CONTACT_FRAMES = 200


def select_frames(sequence: Sequence, every: int) -> list[tuple[int, Path]]:
    if every < 1:
        raise UsageError("--every must be >= 1")
    chosen = sorted(sequence.frames.items())[::every]
    if not chosen:
        raise UsageError("sequence has no frames")
    if len(chosen) > MAX_CONTACT_FRAMES:
        raise UsageError(
            f"{len(chosen)} frames selected; raise --every so the sheet stays "
            f"at or under {MAX_CONTACT_FRAMES}"
        )
    return chosen


def thumb_size(width: int, height: int | None) -> tuple[int, int]:
    if width < 2:
        raise UsageError("--width must be >= 2")
    if height is None:
        height = max(2, round(width * 9 / 16))
        if height % 2:
            height += 1
    if height < 2:
        raise UsageError("--height must be >= 2")
    return width, height


def build_contact_argv(
    sequence: Sequence,
    *,
    ffmpeg: str,
    every: int,
    columns: int,
    width: int,
    height: int | None,
    output: Path,
) -> tuple[list[str], list[int]]:
    if columns < 1:
        raise UsageError("--cols must be >= 1")
    selected = select_frames(sequence, every)
    box_w, box_h = thumb_size(width, height)
    font = find_font()
    font_prefix = f"fontfile='{escape_filter_path(font)}':" if font else ""
    font_size = max(12, box_h // 10)
    branches: list[str] = []
    labels: list[str] = []
    for index, (frame, _path) in enumerate(selected):
        label = f"v{index}"
        draw = (
            f"drawtext={font_prefix}text='{frame}':fontsize={font_size}:"
            "fontcolor=white:x=8:y=8:box=1:boxcolor=black@0.55:boxborderw=4"
        )
        branches.append(
            f"[{index}:v]scale={box_w}:{box_h}:force_original_aspect_ratio=decrease,"
            f"pad={box_w}:{box_h}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,format=rgb24,{draw}[{label}]"
        )
        labels.append(f"[{label}]")
    columns = min(columns, len(selected))
    rows = max(1, math.ceil(len(selected) / columns))
    tail = (
        f"{''.join(labels)}concat=n={len(selected)}:v=1:a=0,"
        f"tile={columns}x{rows}[out]"
    )
    graph = ";".join(branches + [tail])
    argv = [ffmpeg, "-hide_banner", "-y"]
    for _frame, path in selected:
        argv.extend(["-i", str(path)])
    argv.extend(["-filter_complex", graph, "-map", "[out]", "-frames:v", "1", str(output)])
    return argv, [frame for frame, _path in selected]


def output_parent_ready(path: Path) -> None:
    parent = path.parent
    if str(parent) not in ("", ".") and not parent.exists():
        raise UsageError(f"output directory not found: {parent}")


def run_contact(
    sequence: Sequence,
    *,
    ffmpeg: str,
    ffmpeg_found: bool,
    every: int,
    columns: int,
    width: int,
    height: int | None,
    output: Path,
) -> dict:
    output_parent_ready(output)
    if not ffmpeg_found:
        raise ToolError("ffmpeg not found on PATH; pass --ffmpeg or install ffmpeg")
    argv, frames = build_contact_argv(
        sequence,
        ffmpeg=ffmpeg,
        every=every,
        columns=columns,
        width=width,
        height=height,
        output=output,
    )
    completed = subprocess.run(argv)
    if completed.returncode != 0:
        raise ToolError(f"ffmpeg exited {completed.returncode}")
    return {
        "ok": True,
        "output": str(output),
        "frames": frames,
        "ffmpeg": ffmpeg,
        "ffmpeg_found": True,
        "command": shlex.join(argv),
        "argv": argv,
    }


def format_contact(payload: dict) -> str:
    frames = ", ".join(str(frame) for frame in payload["frames"])
    return f"wrote {payload['output']}\n  frames: {frames}\n"
