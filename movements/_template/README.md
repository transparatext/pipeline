# Transparatext: <Movement name> (data)

The private data repository of the **<Movement name>** movement in the Transparatext atlas. The code is public, in
[pipeline](https://github.com/transparatext/pipeline); it finds this folder through
`TRANSPARATEXT_DATA` in its `.env`.

Movement lead: <name>. Project lead: David Kretz.

| File or folder | Holds |
|---|---|
| `CHARTER.md` | Scope, sources, team, budget, who decides what (agreed with the project lead) |
| `feasibility.md` | Step 1: catalogues, libraries, the hand trace of 20 editions, estimates, risks |
| `HANDOFF.md` | Where the work stands now; updated at the end of every session |
| `TODO.md` | Open items, one line each |
| `DECISIONS.md` | Settled decisions, dated, with reasons (`XX-D1`, `XX-D2` …) |
| `data/raw/` | Catalogue exports as received: read-only, each with a `.PROVENANCE.md` |
| `data/interim/` | Everything the scripts derive (regenerable) |
| `data/gold/` | What people decided: filled sample sheets, adjudications; `todo/` holds sheets waiting to be filled |
| `runs/`, `reports/` | Run logs, the cost ledger `reports/costs.csv`, reports |
| `scripts/` | Scripts only this movement needs (they import the shared code) |
| `knowledge/` | What we learned about this movement's catalogues and libraries, dated, with evidence |

Unpublished data stay private until the movement's release. Large files (scans, downloads) stay out of git, in the
cache folder; commit a manifest instead.
