"""data/raw/ is read-only and fully documented."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("raw_manifest", ROOT / "scripts" / "raw_manifest.py")
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)


def _has_provenance(p: Path) -> bool:
    """Top-level file: <file>.PROVENANCE.md. File in a folder: a PROVENANCE.md in that folder
    or any parent folder below data/raw/."""
    if p.parent == rm.RAW:
        return (rm.RAW / f"{p.name}.PROVENANCE.md").exists()
    d = p.parent
    while d != rm.RAW:
        if (d / "PROVENANCE.md").exists():
            return True
        d = d.parent
    return False


def test_every_raw_input_has_provenance():
    missing = [p.relative_to(rm.RAW).as_posix() for p in rm.raw_inputs() if not _has_provenance(p)]
    assert not missing, f"raw inputs without provenance: {missing}"


def test_every_raw_input_is_in_manifest_and_unchanged():
    manifest = rm.read_manifest()
    problems = []
    for p in rm.raw_inputs():
        rel = p.relative_to(rm.RAW).as_posix()
        if rel not in manifest:
            problems.append(f"not in MANIFEST.csv (run scripts/raw_manifest.py): {rel}")
        elif manifest[rel]["sha256"] != rm.sha256(p):
            problems.append(f"CHANGED since registered (raw is read-only): {rel}")
    assert not problems, "\n".join(problems)


def test_no_large_files():
    big = [p.relative_to(rm.RAW).as_posix() for p in rm.raw_inputs() if p.stat().st_size > 95e6]
    assert not big, f"files near GitHub's 100 MB limit (move to cache/ + manifest): {big}"
