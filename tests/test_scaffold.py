"""Guards for repo conventions. Real tests (evidence-quote checker, normalization, split) come later."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_secrets_and_cache_are_ignored():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for entry in ("cache/", ".env"):
        assert entry in ignored
