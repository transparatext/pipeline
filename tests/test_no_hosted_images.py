"""D88 (David, 2026-12-21): the public site never hosts page images by accident; scans load from the library's IIIF.
The check is `public.site.build.no_hosted_images` (website thread); these tests guard it."""
import pytest

from public.site import build


def test_clean_site_passes(tmp_path):
    out = tmp_path / "dist"
    (out / "static").mkdir(parents=True)
    (out / "static" / "land.svg").write_text("<svg/>", encoding="utf-8")
    (out / "index.html").write_text('<img src="https://api.digitale-sammlungen.de/iiif/x/full/800,/0/default.jpg">', encoding="utf-8")
    build.no_hosted_images(out)


@pytest.mark.parametrize("name", ["img/bsb1.jpg", "data/scan.PNG", "set/P1/p3.webp", "x.jp2"])
def test_an_image_file_anywhere_stops_the_build(tmp_path, name):
    out = tmp_path / "dist"
    f = out / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"\xff\xd8")
    with pytest.raises(SystemExit):
        build.no_hosted_images(out)


@pytest.mark.needs_data('public/sample_export/release.json')
def test_the_committed_sample_builds_without_hosted_images(tmp_path):
    import subprocess
    import sys
    out = tmp_path / "dist"
    r = subprocess.run([sys.executable, "-m", "public.site.build", "--export", "public/sample_export", "--out", str(out)],
                       capture_output=True, text=True, cwd=build.ROOT)
    assert r.returncode == 0, r.stderr[-2000:]
    build.no_hosted_images(out)
