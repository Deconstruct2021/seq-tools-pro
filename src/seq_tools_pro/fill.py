"""Fill gaps by copying or hard-linking the previous existing frame."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from seq_tools_pro.errors import ToolError
from seq_tools_pro.sequences import Sequence


@dataclass
class FillOp:
    frame: int
    source_frame: int
    src: Path
    dst: Path


def plan_fill(sequence: Sequence) -> list[FillOp]:
    """Hold the last real frame across each hole. Leading holes cannot exist."""

    existing = set(sequence.frames)
    previous: int | None = None
    operations: list[FillOp] = []
    for frame in range(sequence.first, sequence.last + 1):
        if frame in existing:
            previous = frame
            continue
        if previous is None:
            continue
        source = sequence.frames[previous]
        destination = sequence.directory / sequence.filename_for(frame)
        operations.append(FillOp(frame, previous, source, destination))
    return operations


def apply_fill(operations: list[FillOp], *, hardlink: bool) -> None:
    if not operations:
        return
    created: list[Path] = []
    operation = operations[0]
    try:
        for operation in operations:
            if operation.dst.exists():
                raise ToolError(f"{operation.dst.name} already exists")
            if hardlink:
                os.link(operation.src, operation.dst)
            else:
                shutil.copy2(operation.src, operation.dst)
            created.append(operation.dst)
    except Exception as exc:
        for path in created:
            try:
                path.unlink()
            except OSError:
                pass
        if isinstance(exc, ToolError):
            raise
        if operation.dst.exists():
            try:
                operation.dst.unlink()
            except OSError:
                pass
        action = "link" if hardlink else "copy"
        raise ToolError(f"could not {action} {operation.dst.name}: {exc}") from exc


def fill_payload(sequence: Sequence, operations: list[FillOp], *, applied: bool, hardlink: bool) -> dict:
    return {
        "ok": True,
        "applied": applied,
        "method": "hardlink" if hardlink else "copy",
        "directory": str(sequence.directory),
        "pattern": sequence.pattern(),
        "created": [
            {
                "frame": operation.frame,
                "from_frame": operation.source_frame,
                "name": operation.dst.name,
            }
            for operation in operations
        ],
    }


def format_fill(payload: dict) -> str:
    created = payload["created"]
    method = payload["method"]
    if not created:
        return "no gaps to fill\n"
    if payload["applied"]:
        lines = [f"filled {len(created)} gap frame(s) by {method}"]
    else:
        lines = [f"dry run: would fill {len(created)} gap frame(s) by {method}"]
    for item in created:
        lines.append(f"  {item['name']} from frame {item['from_frame']}")
    if not payload["applied"]:
        lines.append("pass --apply to write")
    return "\n".join(lines) + "\n"
