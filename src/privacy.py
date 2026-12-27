"""Random stand-in ids for the Power BI export, the only output with one row per order. It is git-ignored; this is a second safeguard.

The analysis itself runs on the competition's ids. The export carries integers instead, assigned in the order of a
keyed hash. The key is random, stays in data/processed (git-ignored) and is reused, so rebuilds give identical files. Without
the key an exported id cannot be traced back to the competition file by its id.
"""
from __future__ import annotations

import hashlib
import secrets

import pandas as pd

from src.config import PROCESSED_DIR

KEY_FILE = PROCESSED_DIR / "id_key.txt"


def _key() -> bytes:
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_hex(32), encoding="ascii")
    return bytes.fromhex(KEY_FILE.read_text(encoding="ascii").strip())


def stand_ins(ids, key: bytes | None = None) -> dict[str, int]:
    """id -> integer 1..N for the given set of ids."""
    key = key or _key()
    unique = pd.unique(pd.Series(ids).astype(str))
    order = sorted(unique, key=lambda i: hashlib.blake2b(i.encode(), key=key, digest_size=16).digest())
    return {i: n for n, i in enumerate(order, 1)}


def customer_ids() -> dict[str, int]:
    return stand_ins(pd.read_parquet(PROCESSED_DIR / "dim_customers.parquet", columns=["customer_id"]).customer_id)


def replace_ids(d: pd.DataFrame, column: str, mapping: dict[str, int]) -> pd.DataFrame:
    new = d[column].astype(str).map(mapping)
    if new.isna().any():
        raise ValueError(f"{int(new.isna().sum())} unknown ids in {column}")
    return d.assign(**{column: new.astype("int32")})
