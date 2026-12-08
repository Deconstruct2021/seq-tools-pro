"""Locate an ffmpeg binary the user already has. Never download one."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def resolve_ffmpeg(explicit: str | None) -> tuple[str, bool]:
    """Return the argv[0] to print, and whether that file exists.

    An explicit path is used even when it is missing, so a command can be
    printed for another machine. ``found`` is false in that case. With no
    explicit path, a hit on ``PATH`` is returned, otherwise the literal name
    ``ffmpeg``.
    """

    if explicit:
        return explicit, Path(explicit).is_file()
    found = shutil.which("ffmpeg")
    if found:
        return found, True
    return "ffmpeg", False


def find_font() -> str | None:
    """Return a regular font file for ffmpeg drawtext, if one is installed."""

    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).is_file():
            return candidate
    for root in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if not root.is_dir():
            continue
        for pattern in ("*.ttf", "*.otf", "*.ttc"):
            matches = sorted(root.rglob(pattern))
            if matches:
                return str(matches[0])
    windir = os.environ.get("WINDIR")
    if windir:
        windows_font = Path(windir) / "Fonts" / "arial.ttf"
        if windows_font.is_file():
            return str(windows_font)
    return None


def escape_filter_path(path: str) -> str:
    """Escape a filesystem path for an ffmpeg filtergraph value."""

    text = path.replace("\\", "/")
    return text.replace(":", "\\:").replace("'", "\\'")
