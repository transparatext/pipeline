# Contributing

Thank you for helping. This repository is the shared, public code of the Transparatext atlas; each translation
movement keeps its data in a private repository of its own.

- **Read [`AGENTS.md`](AGENTS.md) first.** Its rules hold for people and AI assistants alike.
- **Work on a branch and open a pull request.** The project lead (David Kretz) reviews and merges. Say what changes,
  why, what it costs per item and at scale if it calls a model, and how you tested it.
- **Keep the German behaviour unchanged** unless the pull request says why it should change.
- **A script for one movement** lives in that movement's data repository. It moves here, with tests, once a second
  movement needs it.
- **Knowledge pages** (`knowledge/`): dated facts with evidence about catalogues, libraries, models and methods. No
  personal names or contact details of library staff; write "the library answered on <date>".
- **Never commit** data, keys (`.env`), contact details, or files over 100 MB.
- **Tests:** `uv run pytest` must pass. A test that needs a movement's data is marked `@pytest.mark.needs_data(...)`.

Questions: open an issue, or write to david.kretz@yale.edu.
