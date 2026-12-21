# db/

The database is built, not edited. A build script here (to be written) assembles
`db/transparatext.sqlite` from the CSVs and annotation files; the SQLite file is git-ignored.
Browse with `uv run datasette db/transparatext.sqlite`.
