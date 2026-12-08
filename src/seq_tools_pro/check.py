"""Report missing, empty, truncated, mismatched and duplicate frames."""

from __future__ import annotations

import hashlib
from pathlib import Path

from seq_tools_pro.headers import read_header
from seq_tools_pro.sequences import compact_frames, format_ranges, load_sequences

_CHUNK = 1024 * 1024


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(_CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _group_unchecked(items: list[dict]) -> list[dict]:
    grouped: dict[str, list[int]] = {}
    for item in items:
        grouped.setdefault(item["message"], []).append(item["frame"])
    return [
        {"frames": frames, "message": message}
        for message, frames in grouped.items()
    ]


def check_path(path: Path) -> dict:
    _directory, sequences = load_sequences(path)
    reports = []
    ok = True
    for sequence in sequences:
        gaps = sequence.gap_ranges()
        zero_byte: list[int] = []
        truncated: list[dict] = []
        unchecked: list[dict] = []
        readable: dict[int, object] = {}
        for frame, frame_path in sorted(sequence.frames.items()):
            try:
                size = frame_path.stat().st_size
            except OSError as exc:
                truncated.append({"frame": frame, "message": f"unreadable ({exc})"})
                continue
            if size == 0:
                zero_byte.append(frame)
                continue
            header = read_header(frame_path)
            if not header.checked:
                unchecked.append({"frame": frame, "message": header.reason or "unchecked"})
                continue
            if header.truncated:
                truncated.append({"frame": frame, "message": header.reason or "truncated"})
                continue
            readable[frame] = header
        mismatch: list[dict] = []
        reference_frame = None
        reference = None
        for frame, header in sorted(readable.items()):
            if reference is None:
                reference_frame = frame
                reference = header
                continue
            if header.signature() != reference.signature():
                mismatch.append(
                    {
                        "frame": frame,
                        "message": (
                            f"frame {frame} is {header.describe()}; "
                            f"reference frame {reference_frame} is {reference.describe()}"
                        ),
                        "width": header.width,
                        "height": header.height,
                        "bit_depth": header.bit_depth,
                        "sample_format": header.sample_format,
                        "reference_frame": reference_frame,
                    }
                )
        duplicate: list[dict] = []
        hashes: dict[int, str] = {}
        ordered = sorted(sequence.frames)
        for left, right in zip(ordered, ordered[1:]):
            if right != left + 1:
                continue
            try:
                if left not in hashes:
                    hashes[left] = _hash_file(sequence.frames[left])
                if right not in hashes:
                    hashes[right] = _hash_file(sequence.frames[right])
            except OSError:
                continue
            if hashes[left] == hashes[right]:
                duplicate.append(
                    {
                        "frame": right,
                        "matches": left,
                        "message": f"frame {right} matches frame {left}",
                    }
                )
        problems = bool(gaps or zero_byte or truncated or mismatch or duplicate)
        if problems:
            ok = False
        reports.append(
            {
                "pattern": sequence.pattern(),
                "prefix": sequence.prefix,
                "suffix": sequence.suffix,
                "padding": sequence.padding,
                "first": sequence.first,
                "last": sequence.last,
                "frame_count": len(sequence.frames),
                "missing_count": sum(end - start + 1 for start, end in gaps),
                "ok": not problems,
                "missing": [{"start": start, "end": end} for start, end in gaps],
                "zero_byte": zero_byte,
                "truncated": truncated,
                "mismatch": mismatch,
                "duplicate": duplicate,
                "unchecked": unchecked,
            }
        )
    return {"ok": ok, "sequences": reports}


def format_check(payload: dict) -> str:
    sequences = payload["sequences"]
    if not sequences:
        return "no sequences\n"
    blocks: list[str] = []
    for sequence in sequences:
        lines = [sequence["pattern"]]
        if sequence["ok"]:
            lines.append("  ok")
        missing = sequence["missing"]
        if missing:
            ranges = [(item["start"], item["end"]) for item in missing]
            lines.append(f"  missing: {format_ranges(ranges)}")
        if sequence["zero_byte"]:
            lines.append(f"  zero-byte: {compact_frames(sequence['zero_byte'])}")
        if sequence["truncated"]:
            parts = [
                f"{item['frame']} ({item['message']})" for item in sequence["truncated"]
            ]
            lines.append("  truncated: " + ", ".join(parts))
        for item in sequence["mismatch"]:
            lines.append(f"  mismatch: {item['message']}")
        for item in sequence["duplicate"]:
            lines.append(f"  duplicate: {item['message']}")
        if sequence["unchecked"]:
            for group in _group_unchecked(sequence["unchecked"]):
                frames = compact_frames(group["frames"])
                lines.append(f"  unchecked: {frames} ({group['message']})")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"
