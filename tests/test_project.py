"""Guards for the runtime dependency rule and the privacy rule."""

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
def _joined(*parts: str) -> str:
    return "".join(parts)


# Built from pieces so this file does not itself contain the paths it rejects.
HOME_MARKERS = (
    _joined("/", "home", "/"),
    _joined("/", "Users", "/"),
    _joined("C:\\", "Users"),
    _joined("C:/", "Users"),
)


def test_runtime_imports_are_stdlib():
    stdlib = set(sys.stdlib_module_names)
    for path in (ROOT / "src").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level or not node.module:
                    continue
                names = [node.module.split(".")[0]]
            else:
                continue
            for name in names:
                assert name in stdlib or name == "seq_tools_pro", f"{path.name} imports {name}"


def test_package_does_not_download_ffmpeg():
    text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "src").rglob("*.py"))
    for banned in ("urlretrieve", "urllib", "urlopen", "requests", "http.client"):
        assert banned not in text


def test_tree_has_no_personal_markers():
    files = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in {".git", ".pytest_cache", "__pycache__", "seq_tools_pro.egg-info"} for part in path.parts):
            continue
        if path.suffix in {".png", ".exr", ".pyc"}:
            continue
        files.append(path)
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        assert EMAIL.search(text) is None, path
        for marker in HOME_MARKERS:
            assert marker not in text, path
