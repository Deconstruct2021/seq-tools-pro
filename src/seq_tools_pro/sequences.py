"""Find image sequences in a single directory.

The frame number is the last run of digits in the file name, before the
extension. Padding is the width of that run, so a 3-digit name and a
4-digit name are different sequences. Search is not recursive.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from seq_tools_pro.errors import UsageError

IMAGE_EXTENSIONS = frozenset(
    {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".dpx", ".webp"}
)

_FRAME = re.compile(r"^(.*?)(\d+)$")


@dataclass
class Sequence:
    directory: Path
    prefix: str
    suffix: str
    padding: int
    frames: dict[int, Path]

    @property
    def first(self) -> int:
        return min(self.frames)

    @property
    def last(self) -> int:
        return max(self.frames)

    def pattern(self) -> str:
        return f"{self.prefix}[{self.first}-{self.last}]#{self.padding}{self.suffix}"

    def filename_for(self, frame: int) -> str:
        return f"{self.prefix}{frame:0{self.padding}d}{self.suffix}"

    def gap_ranges(self) -> list[tuple[int, int]]:
        found = sorted(self.frames)
        gaps: list[tuple[int, int]] = []
        for prev, nxt in zip(found, found[1:]):
            if nxt > prev + 1:
                gaps.append((prev + 1, nxt - 1))
        return gaps


def format_ranges(ranges: list[tuple[int, int]]) -> str:
    parts: list[str] = []
    for start, end in ranges:
        parts.append(str(start) if start == end else f"{start}-{end}")
    return ", ".join(parts)


def compact_frames(frames: list[int]) -> str:
    if not frames:
        return ""
    ordered = sorted(set(frames))
    ranges: list[tuple[int, int]] = []
    start = prev = ordered[0]
    for frame in ordered[1:]:
        if frame == prev + 1:
            prev = frame
            continue
        ranges.append((start, prev))
        start = prev = frame
    ranges.append((start, prev))
    return format_ranges(ranges)


def parse_frame_name(name: str) -> tuple[str, int, int, str] | None:
    """Return prefix, frame, padding and suffix, or None.

    AppleDouble sidecars (``._name``) are ignored. They show up beside real
    frames and are not part of the sequence.
    """

    if name.startswith("._"):
        return None
    dot = name.rfind(".")
    if dot <= 0:
        return None
    suffix = name[dot:]
    if suffix.lower() not in IMAGE_EXTENSIONS:
        return None
    match = _FRAME.fullmatch(name[:dot])
    if match is None:
        return None
    prefix, digits = match.group(1), match.group(2)
    return prefix, int(digits), len(digits), suffix


def detect_sequences(directory: Path) -> list[Sequence]:
    if not directory.is_dir():
        raise UsageError(f"not a directory: {directory}")
    groups: dict[tuple[str, str, int], dict[int, Path]] = {}
    with os.scandir(directory) as scan:
        for entry in scan:
            if not entry.is_file():
                continue
            parsed = parse_frame_name(entry.name)
            if parsed is None:
                continue
            prefix, frame, padding, suffix = parsed
            groups.setdefault((prefix, suffix, padding), {})[frame] = directory / entry.name
    sequences = [
        Sequence(
            directory=directory,
            prefix=prefix,
            suffix=suffix,
            padding=padding,
            frames=frames,
        )
        for (prefix, suffix, padding), frames in groups.items()
    ]
    sequences.sort(key=lambda seq: (seq.prefix, seq.suffix, seq.padding, seq.first))
    return sequences


def load_sequences(path: Path) -> tuple[Path, list[Sequence]]:
    """Load every sequence in a directory, or the one sequence a frame belongs to."""

    if not path.exists():
        raise UsageError(f"path not found: {path}")
    if path.is_dir():
        return path, detect_sequences(path)
    if not path.is_file():
        raise UsageError(f"path not found: {path}")
    parsed = parse_frame_name(path.name)
    if parsed is None:
        raise UsageError(f"not a sequence frame: {path.name}")
    directory = path.parent
    prefix, _frame, padding, suffix = parsed
    for sequence in detect_sequences(directory):
        if (sequence.prefix, sequence.suffix, sequence.padding) == (prefix, suffix, padding):
            return directory, [sequence]
    raise UsageError(f"not a sequence frame: {path.name}")


def load_one_sequence(path: Path) -> Sequence:
    directory, sequences = load_sequences(path)
    if not sequences:
        raise UsageError(f"no sequence found in {directory}")
    if len(sequences) > 1:
        raise UsageError(
            "multiple sequences; pass one frame file from the sequence you want"
        )
    return sequences[0]


def ls_payload(path: Path) -> dict:
    directory, sequences = load_sequences(path)
    return {
        "directory": str(directory),
        "sequences": [
            {
                "pattern": sequence.pattern(),
                "prefix": sequence.prefix,
                "suffix": sequence.suffix,
                "padding": sequence.padding,
                "first": sequence.first,
                "last": sequence.last,
                "frame_count": len(sequence.frames),
                "gaps": [
                    {"start": start, "end": end} for start, end in sequence.gap_ranges()
                ],
            }
            for sequence in sequences
        ],
    }


def format_ls(payload: dict) -> str:
    sequences = payload["sequences"]
    if not sequences:
        return "no sequences\n"
    blocks: list[str] = []
    for sequence in sequences:
        lines = [
            sequence["pattern"],
            f"  frames: {sequence['frame_count']}",
        ]
        gaps = sequence["gaps"]
        if gaps:
            ranges = [(item["start"], item["end"]) for item in gaps]
            lines.append(f"  gaps: {format_ranges(ranges)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"
