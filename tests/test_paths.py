"""The code finds the data through one setting (pipeline.paths), so the code can live apart from a movement's data."""
import glob
import re
import subprocess
import sys
from pathlib import Path

import pytest

from pipeline import paths

CODE = Path(__file__).resolve().parents[1]


def _data(env: dict, cwd: Path = CODE) -> str:
    r = subprocess.run([sys.executable, "-c", "from pipeline.paths import DATA; print(DATA)"], cwd=cwd,
                       env={"PATH": "", "PYTHONPATH": str(CODE), **env}, capture_output=True, text=True)
    return (r.stdout.strip() or r.stderr.strip().splitlines()[-1])


def test_default_is_the_code_folder(monkeypatch):
    monkeypatch.delenv("TRANSPARATEXT_DATA", raising=False)
    if (CODE / ".env").exists() and "TRANSPARATEXT_DATA" in (CODE / ".env").read_text(errors="replace", encoding="utf-8"):
        pytest.skip("this clone sets TRANSPARATEXT_DATA in its .env")
    assert paths.data_root() == CODE


def test_setting_moves_the_data(tmp_path):
    assert _data({"TRANSPARATEXT_DATA": str(tmp_path)}) == str(tmp_path.resolve())


def test_missing_folder_stops(tmp_path):
    assert "is not a folder" in _data({"TRANSPARATEXT_DATA": str(tmp_path / "nowhere")})


def test_env_file_line_is_read(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(f"OPENROUTER_API_KEY=x\nexport TRANSPARATEXT_DATA='{tmp_path}'  # the Italian data\n", encoding="utf-8")
    monkeypatch.setattr(paths, "CODE", tmp_path)
    monkeypatch.delenv("TRANSPARATEXT_DATA", raising=False)
    assert paths.data_root() == tmp_path.resolve()


def test_no_module_hardwires_the_data_folder():
    """Data paths go through pipeline.paths (DATA, imported as ROOT); the code's own folder is CODE."""
    bad = []
    for f in sorted(glob.glob(str(CODE / "**" / "*.py"), recursive=True)):
        rel = Path(f).relative_to(CODE).as_posix()
        if rel.split("/")[0] not in ("pipeline", "resolver", "scripts", "public", "db") or rel == "pipeline/paths.py":
            continue
        s = Path(f).read_text(encoding="utf-8")
        if re.search(r"^\s*ROOT\s*=\s*(Path\(__file__\)|HERE)", s, re.M) or \
                re.search(r"__file__\).*parents\[\d\]\s*/\s*[\"'](data|runs|reports|cache|codebook)", s):
            bad.append(rel)
    assert not bad, f"use `from pipeline.paths import DATA as ROOT` in: {bad}"


def test_scripts_run_by_file_path():
    """A script that imports nothing of ours but `pipeline.paths` ran as `python scripts/<name>.py` before the data
    setting existed; it must still find the `pipeline` package that way, from any folder."""
    bad = []
    for f in sorted(glob.glob(str(CODE / "scripts" / "*.py"))):
        s = Path(f).read_text(encoding="utf-8")
        m = re.search(r"^from (pipeline|resolver|public|scripts)[. ]", s, re.M)
        if m and s[m.start():].startswith("from pipeline.paths") and "sys.path.insert(0" not in s[:m.start()]:
            bad.append(Path(f).name)
    assert not bad, f"add the sys.path line before the first `from pipeline` import in: {bad}"
