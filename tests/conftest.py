"""Shared test setup: no test writes into the real cache (D75 keeps raw answers and images there)."""
import pytest


@pytest.fixture(autouse=True)
def _tmp_cache(tmp_path_factory, monkeypatch):
    from resolver import net, survey
    root = tmp_path_factory.mktemp("cache")
    monkeypatch.setattr(net, "CACHE", root)
    monkeypatch.setattr(survey, "CACHE", root)


def pytest_configure(config):
    config.addinivalue_line("markers", "needs_data(*paths): needs these files in the data folder (pipeline.paths.DATA); "
                                       "skipped where they are absent, e.g. in the public code repository without data")


def pytest_runtest_setup(item):
    from pipeline.paths import DATA
    for m in item.iter_markers("needs_data"):
        missing = [p for p in m.args if not (DATA / p).exists()]
        if missing:
            pytest.skip(f"needs {', '.join(missing)} in the data folder (TRANSPARATEXT_DATA)")
