"""Raw-data ingestion.

* Raw files in data/raw/ are treated as immutable: we only read them, and we
  record a SHA-256 manifest so any accidental modification is detectable
  (tests/test_raw_immutable.py re-checks the hashes).
* Everything is read as *strings* first so that no silent type coercion
  (e.g. pandas parsing mixed timestamp formats) happens before the audit.
"""
from __future__ import annotations

import hashlib
import json

import pandas as pd

from src.config import RAW_DIR, DQ_DIR

RAW_FILES = [
    "orders.csv", "customers.csv", "stores.csv", "riders.csv",
    "experiment_assignment.csv", "cost_sheet.json", "cost_rider_by_hour.csv",
]
MANIFEST = DQ_DIR / "raw_manifest.json"


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest() -> dict:
    out = {}
    for name in RAW_FILES:
        p = RAW_DIR / name
        if not p.exists():
            raise FileNotFoundError(
                f"{p} missing. The competition data is not part of this repository; data/README.md says how to get it. "
                "To run the pipeline without it, use the synthetic demo: python scripts/run_demo.py"
            )
        out[name] = {"sha256": sha256(p), "bytes": p.stat().st_size}
    return out


def write_manifest() -> dict:
    m = build_manifest()
    DQ_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(m, indent=2))
    return m


def read_raw_orders() -> pd.DataFrame:
    df = pd.read_csv(RAW_DIR / "orders.csv", dtype=str, keep_default_na=False)
    df.insert(0, "raw_row_id", range(1, len(df) + 1))   # 1-based line id (excl. header)
    return df


def read_dim(name: str) -> pd.DataFrame:
    return pd.read_csv(RAW_DIR / f"{name}.csv", dtype=str, keep_default_na=False)
