# Transparatext: the pipeline

Code for **Transparatext**, a global-historical atlas of translators' prefaces: what translators said about
translating. The pipeline finds the translations a catalogue records, finds digitized copies of them in libraries,
reads their front and back matter, detects the paratexts that reflect on the translation (title pages, dedications,
prefaces), and assembles each book's **paratext-set**, with its text, its scans and where every line sits on the page.
The sets are published in the atlas.

The German case (1600–1860, catalogues VD17, VD18, K10plus and the Leipzig book-fair catalogues) is built. Each
further **translation movement** (Cinquecento Italian, Meiji Japan, Graeco-Arabic …) is opened by a movement team that
adapts these steps to its own catalogues and libraries.

What researchers then do with the sets (coding genre moves, mapping, counting, close reading) is a separate project of
each researcher's; it is not part of this repository.

## Code here, data elsewhere

This repository holds code only, and it is public so that anyone, anywhere, can read and run it. Each movement keeps
its data (catalogue exports, sample sheets, run logs, results) in its own **private data repository**. The code finds
that folder through one setting:

```
# .env in this folder (never committed)
TRANSPARATEXT_DATA=~/Transparatext/movement-italian   # the movement's data repository
OPENROUTER_API_KEY=...                         # model calls: the movement's own key, with a monthly cap
TRANSPARATEXT_CONTACT=you@university.edu      # sent to libraries with every request (polite harvesting)
```

Unset, the code looks for `data/`, `runs/` and `reports/` beside itself.

## Start here

| You are | Read |
|---|---|
| A movement lead opening a new movement | [`docs/movement-lead/README.md`](docs/movement-lead/README.md) |
| The AI assistant (Claude Code or similar) working with a movement lead | [`docs/movement-lead/AI_BRIEF.md`](docs/movement-lead/AI_BRIEF.md) |
| Anyone who wants to know how the steps work | [`docs/pipeline.md`](docs/pipeline.md) |
| Stuck: a book can't be found, a host refuses, a model misbehaves | [`knowledge/when_stuck.md`](knowledge/when_stuck.md) |
| Contributing code | [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`AGENTS.md`](AGENTS.md) |

## Install

Python 3.12 or 3.13 and [uv](https://docs.astral.sh/uv/); Tesseract for own OCR (later steps only).

```
git clone https://github.com/transparatext/pipeline.git
cd pipeline
uv sync
uv run pytest            # tests that need the German data are skipped here
```

## Notes

- `D` numbers in comments (D57, D66 …) refer to the project's decision log, kept with the German data for now.
- Model calls go through [OpenRouter](https://openrouter.ai); every run logs its model, prompt version, input checksum
  and cost. For now each movement pays for its own model calls, with its own key.
- Contact: David Kretz (project lead), david.kretz@yale.edu.

## Licence

Code: MIT (`LICENSE`). What the project publishes: texts (transcriptions, OCR text, corrections, translations and
other writing) under CC BY-NC 4.0; catalogue records, person data and other metadata under CC0 1.0. Scans are never
the project's: each library's own terms apply. The licences claim nothing where no rights exist (the historical texts
themselves are public domain).
