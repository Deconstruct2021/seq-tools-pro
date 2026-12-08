"""Re-pad or renumber a sequence.

Dry run is the default. ``--apply`` renames in two phases so a frame can move
onto a name that is still occupied by another frame in the same set. An undo
log records the original names.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from seq_tools_pro import __version__
from seq_tools_pro.errors import ToolError, UsageError
from seq_tools_pro.sequences import Sequence


@dataclass
class Rename:
    src: Path
    dst: Path


def _fit(frame: int, padding: int) -> str:
    if frame < 0:
        raise UsageError(f"frame {frame} is negative")
    text = f"{frame:0{padding}d}"
    if len(text) != padding:
        raise UsageError(f"frame {frame} does not fit in padding {padding}")
    return text


def ensure_safe(renames: list[Rename]) -> None:
    sources = {rename.src.resolve() for rename in renames}
    staying = {
        rename.src.resolve()
        for rename in renames
        if rename.src.resolve() == rename.dst.resolve()
    }
    seen: set[Path] = set()
    for rename in renames:
        destination = rename.dst.resolve()
        if destination in seen:
            raise ToolError(f"two files would both become {rename.dst.name}")
        seen.add(destination)
        if rename.src.resolve() == destination:
            continue
        if destination in staying or (rename.dst.exists() and destination not in sources):
            raise ToolError(f"refusing to overwrite {rename.dst.name}")


def plan_renumber(
    sequence: Sequence,
    *,
    pad: int | None = None,
    offset: int | None = None,
    start: int | None = None,
) -> list[Rename]:
    if start is not None and offset is not None:
        raise UsageError("use only one of --start and --offset")
    padding = sequence.padding if pad is None else pad
    if padding < 1 or padding > 12:
        raise UsageError("padding must be from 1 to 12")
    frames = sorted(sequence.frames)
    if not frames:
        raise UsageError("sequence has no frames")
    if start is not None:
        if start < 0:
            raise UsageError("start frame must be >= 0")
        delta = start - frames[0]
    else:
        delta = 0 if offset is None else offset
    renames: list[Rename] = []
    for frame in frames:
        new_frame = frame + delta
        if new_frame < 0:
            raise UsageError(f"frame {frame} would become {new_frame}, which is negative")
        name = f"{sequence.prefix}{_fit(new_frame, padding)}{sequence.suffix}"
        renames.append(Rename(sequence.frames[frame], sequence.directory / name))
    ensure_safe(renames)
    return renames


def apply_renames(renames: list[Rename]) -> list[tuple[str, str]]:
    """Rename in two phases. On failure, move every file back to its original name."""

    moves = [rename for rename in renames if rename.src.resolve() != rename.dst.resolve()]
    if not moves:
        return []
    ensure_safe(renames)
    token = uuid.uuid4().hex
    state: list[dict[str, Path]] = []
    try:
        for index, rename in enumerate(moves):
            temporary = rename.src.with_name(f".seq-tools-pro-{token}-{index}.seqtmp")
            os.replace(rename.src, temporary)
            state.append({"original": rename.src, "current": temporary, "final": rename.dst})
        for item in state:
            os.replace(item["current"], item["final"])
            item["current"] = item["final"]
    except Exception as exc:
        try:
            _rollback(state)
        except Exception as rollback_exc:
            raise ToolError(
                f"rename failed ({exc}); rollback also failed ({rollback_exc}). "
                "Look in the folder for .seq-tools-pro- files ending in .seqtmp."
            ) from exc
        raise ToolError(f"rename failed and was rolled back: {exc}") from exc
    return [(item["original"].name, item["final"].name) for item in state]


def _rollback(state: list[dict[str, Path]]) -> None:
    token = uuid.uuid4().hex
    parked: list[dict[str, Path]] = []
    for index, item in enumerate(state):
        current = item["current"]
        original = item["original"]
        if current == original:
            continue
        if not current.exists():
            raise ToolError(f"cannot roll back missing file {current.name}")
        temporary = original.with_name(f".seq-tools-pro-rb-{token}-{index}.seqtmp")
        os.replace(current, temporary)
        item["current"] = temporary
        parked.append(item)
    for item in parked:
        if item["original"].exists():
            raise ToolError(f"cannot roll back onto {item['original'].name}")
        os.replace(item["current"], item["original"])
        item["current"] = item["original"]


def write_undo_log(
    directory: Path,
    moves: list[tuple[str, str]],
    explicit: Path | None,
) -> Path:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    if explicit is None:
        path = directory / f"seq-tools-pro-undo-{stamp}-{uuid.uuid4().hex[:8]}.json"
    else:
        path = explicit
        if path.exists():
            raise UsageError(f"undo log already exists: {path}")
        if path.parent != Path("") and not path.parent.exists():
            raise UsageError(f"undo log directory not found: {path.parent}")
    if path.parent.resolve() == directory.resolve():
        recorded_directory = "."
    else:
        recorded_directory = str(directory.resolve())
    payload = {
        "tool": "seq-tools-pro",
        "version": __version__,
        "action": "renumber",
        "created": stamp,
        "directory": recorded_directory,
        "moves": [{"from": src, "to": dst} for src, dst in moves],
    }
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return path


def load_undo(log_path: Path) -> tuple[Path, list[Rename]]:
    if not log_path.is_file():
        raise UsageError(f"undo log not found: {log_path}")
    try:
        data = json.loads(log_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise UsageError(f"undo log is not valid JSON: {log_path}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("moves"), list):
        raise UsageError(f"undo log is missing moves: {log_path}")
    raw_directory = data.get("directory")
    if raw_directory == ".":
        directory = log_path.parent
    elif isinstance(raw_directory, str) and raw_directory:
        directory = Path(raw_directory)
    else:
        raise UsageError(f"undo log is missing a directory: {log_path}")
    if not directory.is_dir():
        raise UsageError(f"undo directory not found: {directory}")
    renames: list[Rename] = []
    for move in data["moves"]:
        if not isinstance(move, dict) or "from" not in move or "to" not in move:
            raise UsageError(f"undo log has a bad move: {log_path}")
        current = directory / str(move["to"])
        original = directory / str(move["from"])
        if not current.is_file():
            raise ToolError(f"undo source missing: {move['to']}")
        renames.append(Rename(current, original))
    ensure_safe(renames)
    return directory, renames


def rename_payload(renames: list[Rename], *, applied: bool, undo_log: str | None, pattern: str, directory: Path) -> dict:
    changed = [
        {"from": rename.src.name, "to": rename.dst.name}
        for rename in renames
        if rename.src.name != rename.dst.name
    ]
    return {
        "ok": True,
        "applied": applied,
        "directory": str(directory),
        "pattern": pattern,
        "renames": changed,
        "undo_log": undo_log,
    }


def format_renames(payload: dict, *, undo: bool) -> str:
    renames = payload["renames"]
    if not renames:
        return "no files need renaming\n"
    verb = "restore" if undo else "rename"
    if payload["applied"]:
        lines = [f"{'restored' if undo else 'renamed'} {len(renames)} file(s)"]
    else:
        lines = [f"dry run: {len(renames)} {verb}(s)"]
    for item in renames:
        lines.append(f"  {item['from']} -> {item['to']}")
    if payload["applied"] and payload["undo_log"] and not undo:
        lines.append(f"undo log: {payload['undo_log']}")
    elif not payload["applied"]:
        lines.append("pass --apply to " + ("restore" if undo else "rename"))
    return "\n".join(lines) + "\n"
