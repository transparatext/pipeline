"""Every text file the code reads or writes says `encoding="utf-8"`. Without it, Windows uses its own code page
(cp1252 and the like): German and Italian letters in a cache file, a sheet or a report then fail to write, or read
back wrong, silently. (Movement leads may run the code on Windows: Marco, 2026-12-26.)"""
import ast
import warnings
from pathlib import Path

from pipeline.paths import CODE

FOLDERS = ("pipeline", "resolver", "public", "scripts", "tests", "db")
NOT_FILES = {"os", "io", "tarfile", "zipfile", "webbrowser", "Image", "fitz", "z", "zf", "tf"}


def _missing(node: ast.Call) -> bool:
    f = node.func
    if any(k.arg in ("encoding", None) for k in node.keywords) or any(isinstance(a, ast.Starred) for a in node.args):
        return False
    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
    if name == "read_text":
        return not node.args
    if name == "write_text":
        return len(node.args) <= 1
    if name != "open":
        return False
    builtin = isinstance(f, ast.Name)
    owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
    if owner in NOT_FILES:
        return False
    compressed = owner in ("gzip", "bz2", "lzma")
    i = 1 if (builtin or compressed) else 0
    mode = next((k.value for k in node.keywords if k.arg == "mode"), node.args[i] if len(node.args) > i else None)
    if mode is None:
        return not compressed                      # open(path) and path.open() read text
    if not isinstance(mode, ast.Constant) or not isinstance(mode.value, str) or "b" in mode.value:
        return False
    return "t" in mode.value or not compressed      # gzip.open(path, "r") is binary


def test_text_files_are_opened_as_utf8():
    bad = []
    for d in FOLDERS:
        for p in sorted((CODE / d).rglob("*.py")):
            with warnings.catch_warnings():               # old escape sequences elsewhere are not this test's business
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(p.read_text(encoding="utf-8"))
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and _missing(n):
                    bad.append(f"{p.relative_to(CODE)}:{n.lineno}")
    assert not bad, f'add encoding="utf-8" (Windows): {bad}'


def test_the_check_sees_what_it_should():
    def miss(src):
        return _missing(ast.parse(src).body[0].value)
    assert miss("p.read_text()") and miss("p.write_text(s)") and miss("open(f)") and miss("open(f, 'w')")
    assert miss("gzip.open(f, 'rt')") and miss("p.open('a')")
    assert not miss("p.read_text(encoding='utf-8')") and not miss("open(f, 'rb')") and not miss("gzip.open(f)")
    assert not miss("os.open(f, 0)") and not miss("p.write_bytes(b)")
