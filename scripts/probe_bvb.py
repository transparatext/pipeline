"""Where the Bavarian digipool keeps a book's METS (2026-12-14): its `dtlmets?pid=` answers only an HTML snippet (title
and link), so 158 VD17 books from Erlangen, Eichstätt and Augsburg do not open. For two of them this follows the copy
link and keeps every page whole (the viewer, its frames and scripts on the same hosts, about 15 requests), then tries
a few likely METS addresses, so Claude can read where the viewer gets its pages from.

Polite (resolver.net: our User-Agent, per-host pause), a dead host skipped. $0 (no model calls). About 1 minute.
Writes reports/probe_bvb/ (one file per answer) and reports/probe_bvb.md (paste or commit it).

    uv run python scripts/probe_bvb.py
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))
from pipeline.paths import DATA as ROOT  # noqa: E402  (the data folder: pipeline.paths)
OUT = ROOT / "reports" / "probe_bvb"
BOOKS = ["https://nbn-resolving.org/urn:nbn:de:bvb:824-dtl-0000145771",      # vd17:824:724065Y (Eichstätt)
         "https://nbn-resolving.org/urn:nbn:de:bvb:29-bv009000149-0"]        # vd17:75:652042M (Erlangen)
HOSTS = ("bib-bvb.de",)
TRY = ["http://digipool.bib-bvb.de/bvb/delivery/metadata/dtlmets?pid={pid}&mid=",
       "http://digital.bib-bvb.de/webclient/DeliveryManager?pid={pid}",
       "http://digipool.bib-bvb.de/mojo/metsprint?pid={pid}",
       "http://digital.bib-bvb.de/webclient/MetadataManager?pid={pid}",
       "http://digital.bib-bvb.de/view/bvb_mets/viewer.0.6.5.jsp?pid={pid}"]


def main() -> None:
    from resolver import net
    net.HOST_DOWN_AFTER = 3
    OUT.mkdir(parents=True, exist_ok=True)
    report = ["# Bavarian digipool probe\n"]
    n = 0

    def keep(url: str) -> tuple[str, str]:
        nonlocal n
        try:
            r = net.fetch(url, timeout=60)
        except Exception as exc:  # noqa: BLE001
            report.append(f"- {url}: **{type(exc).__name__}** {str(exc)[:150]}")
            return "", url
        if r is None:
            report.append(f"- {url}: 404")
            return "", url
        n += 1
        text = r.content.decode("utf-8", errors="replace")
        name = f"{n:03d}_{re.sub(r'[^A-Za-z0-9]+', '_', r.url.split('//')[-1])[:90]}.txt"
        (OUT / name).write_text(f"{url}\n-> {r.url}\n{r.headers.get('Content-Type', '')}\n\n{text}", encoding="utf-8")
        report.append(f"- {url} -> {r.url} ({r.status_code}, {r.headers.get('Content-Type', '')}, {len(text)} "
                      f"chars): `{name}`")
        return text, r.url

    for book in BOOKS:
        report.append(f"\n## {book}\n")
        page, final = keep(book)
        pids = set(re.findall(r"[?&;]pid=(\d+)", html.unescape(page) + final))
        links = {urljoin(final, html.unescape(u)) for u in re.findall(r"""(?:src|href)=["']([^"']+)["']""", page)}
        links = sorted(u for u in links if any(h in u for h in HOSTS) and not re.search(r"\.(png|gif|jpe?g|ico|css)\b", u))
        report.append(f"pids on the page: {sorted(pids)}; same-host links: {len(links)}")
        for u in links[:10]:
            keep(u)
        for pid in sorted(pids)[:2]:
            for t in TRY:
                keep(t.format(pid=pid))
    (ROOT / "reports" / "probe_bvb.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"wrote reports/probe_bvb.md and {n} answers in reports/probe_bvb/")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
