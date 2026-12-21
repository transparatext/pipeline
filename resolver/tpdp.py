"""The 473 TPDP translations as resolver input: record_id = TPDP id, title, authors, year (from TPDP.xlsx)."""
from pathlib import Path

import pandas as pd

from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)


def tpdp_records(ids: set[str] | None = None) -> pd.DataFrame:
    db = pd.read_excel(ROOT / "data/raw/TPDP.xlsx", sheet_name="Translations database").iloc[:473]
    db = db[db["TP ID (new)"].notna()]
    if ids is not None:
        db = db[db["TP ID (new)"].isin(ids)]
    return pd.DataFrame({
        "record_id": db["TP ID (new)"].astype(str), "title": db["Title"].fillna("").astype(str),
        "authors": db["Author"].fillna("").astype(str).replace({"Anonymous": "", "Various": ""}),
        "year": pd.to_numeric(db["Year (of translation)"], errors="coerce").astype("Int64").astype(str)
        .replace("<NA>", "")}).reset_index(drop=True)
