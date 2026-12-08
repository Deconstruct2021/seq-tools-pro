"""Build an ffmpeg encode command. Run it only with --run."""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from seq_tools_pro.errors import UsageError
from seq_tools_pro.sequences import Sequence, format_ranges

_ALIASES = {
    "prores422": "prores422",
    "prores_422": "prores422",
    "prores4444": "prores4444",
    "prores_4444": "prores4444",
    "h264": "h264",
    "h.264": "h264",
    "h265": "h265",
    "h.265": "h265",
    "hevc": "h265",
}


def canonical_codec(name: str) -> str:
    key = name.strip().lower()
    if key not in _ALIASES:
        known = "prores422, prores4444, h264, h265"
        raise UsageError(f"unknown codec {name!r}; expected one of {known}")
    return _ALIASES[key]


def sequence_input(sequence: Sequence) -> str:
    prefix = sequence.prefix.replace("%", "%%")
    name = f"{prefix}%0{sequence.padding}d{sequence.suffix}"
    return str(sequence.directory / name)


def build_encode_argv(
    sequence: Sequence,
    *,
    ffmpeg: str,
    codec: str,
    fps: str,
    output: Path,
    primaries: str,
    transfer: str,
    colorspace: str,
    color_range: str,
    overwrite: bool,
) -> list[str]:
    kind = canonical_codec(codec)
    count = len(sequence.frames)
    if count < 1:
        raise UsageError("sequence has no frames")
    argv = [
        ffmpeg,
        "-hide_banner",
        "-y" if overwrite else "-n",
        "-framerate",
        fps,
        "-start_number",
        str(sequence.first),
        "-i",
        sequence_input(sequence),
        "-frames:v",
        str(count),
    ]
    if kind == "prores422":
        argv.extend(["-c:v", "prores_ks", "-profile:v", "2", "-pix_fmt", "yuv422p10le"])
    elif kind == "prores4444":
        argv.extend(["-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le"])
    elif kind == "h264":
        argv.extend(
            [
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "medium",
                "-crf",
                "18",
                "-movflags",
                "+faststart",
            ]
        )
    else:
        argv.extend(
            [
                "-c:v",
                "libx265",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "medium",
                "-crf",
                "20",
                "-tag:v",
                "hvc1",
                "-movflags",
                "+faststart",
            ]
        )
    argv.extend(
        [
            "-color_primaries",
            primaries,
            "-color_trc",
            transfer,
            "-colorspace",
            colorspace,
            "-color_range",
            color_range,
            str(output),
        ]
    )
    return argv


def encode_payload(
    sequence: Sequence,
    *,
    ffmpeg: str,
    ffmpeg_found: bool,
    codec: str,
    fps: str,
    output: Path,
    primaries: str,
    transfer: str,
    colorspace: str,
    color_range: str,
    overwrite: bool,
    ran: bool,
) -> dict:
    kind = canonical_codec(codec)
    argv = build_encode_argv(
        sequence,
        ffmpeg=ffmpeg,
        codec=kind,
        fps=fps,
        output=output,
        primaries=primaries,
        transfer=transfer,
        colorspace=colorspace,
        color_range=color_range,
        overwrite=overwrite,
    )
    gaps = sequence.gap_ranges()
    warnings = []
    if gaps:
        warnings.append(
            "sequence has gaps ("
            + format_ranges(gaps)
            + "); ffmpeg's image2 reader will stop or fail. Fill gaps first."
        )
    return {
        "ok": True,
        "codec": kind,
        "fps": fps,
        "output": str(output),
        "pattern": sequence.pattern(),
        "frame_count": len(sequence.frames),
        "gaps": [{"start": start, "end": end} for start, end in gaps],
        "warnings": warnings,
        "ffmpeg": ffmpeg,
        "ffmpeg_found": ffmpeg_found,
        "ran": ran,
        "overwrite": overwrite,
        "color_primaries": primaries,
        "color_transfer": transfer,
        "colorspace": colorspace,
        "color_range": color_range,
        "command": shlex.join(argv),
        "argv": argv,
    }


def execute_encode(payload: dict) -> int:
    """Run a built command. Refuses gaps and a missing ffmpeg without starting it."""

    if payload["warnings"]:
        payload["ok"] = False
        payload["error"] = payload["warnings"][0] + " Refusing to run."
        return 1
    if not payload["ffmpeg_found"]:
        payload["ok"] = False
        payload["error"] = "ffmpeg not found on PATH; pass --ffmpeg or install ffmpeg"
        return 1
    completed = subprocess.run(payload["argv"])
    code = 1 if completed.returncode < 0 else completed.returncode
    payload["returncode"] = completed.returncode
    payload["ran"] = code == 0
    payload["ok"] = code == 0
    if code != 0:
        payload["error"] = f"ffmpeg exited {completed.returncode}"
    return code


def format_encode(payload: dict) -> str:
    lines = [payload["command"]]
    if payload["ffmpeg_found"]:
        lines.append(f"ffmpeg: {payload['ffmpeg']}")
    else:
        lines.append("ffmpeg: not found")
    for warning in payload["warnings"]:
        lines.append(f"warning: {warning}")
    error = payload.get("error")
    if payload["ran"]:
        lines.append(f"ran: {payload['output']}")
    elif error:
        lines.append(error)
    else:
        lines.append("not run (pass --run to execute)")
    return "\n".join(lines) + "\n"
