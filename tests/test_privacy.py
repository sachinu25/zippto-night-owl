"""Nothing that is committed may carry the competition's own ids, exact timestamps, secrets or a customer ranking."""
import re
import subprocess

import pandas as pd
import pytest

from src.config import ROOT
from src.privacy import replace_ids, stand_ins

BUNDLE = ROOT / "dashboard" / "data"
ID_COLUMNS = {"customer_id", "order_id", "parent_order_id", "refund_id", "rider_id", "raw_row_id"}
ROW_COLUMNS = ID_COLUMNS | {"order_ts_ist", "created_at", "signup_date", "ts", "timestamp"}


def test_no_published_table_has_order_or_customer_rows():
    for p in [*BUNDLE.glob("*.parquet"), *BUNDLE.glob("*.csv"), *(ROOT / "reports" / "tables").glob("*.csv")]:
        cols = pd.read_parquet(p).columns if p.suffix == ".parquet" else pd.read_csv(p, nrows=1).columns
        assert not ROW_COLUMNS & set(cols), p.name


def test_published_groups_are_large_enough():
    assert pd.read_parquet(BUNDLE / "order_totals.parquet").orders.min() >= 10
    assert pd.read_parquet(BUNDLE / "customer_counts.parquet").customers.min() >= 10
    assert pd.read_parquet(BUNDLE / "store_night_pnl.parquet").n_orders.min() >= 10
    assert pd.read_csv(BUNDLE / "delivery_minutes.csv").orders.min() >= 10
    assert pd.read_csv(BUNDLE / "night_order_counts.csv").customers.min() >= 10
    assert pd.read_csv(BUNDLE / "night_cohorts.csv").active.min() >= 10
    assert pd.read_csv(BUNDLE / "experiment_groups.csv").assigned_users.min() >= 10


def test_order_level_files_are_not_tracked():
    bad = [f for f in _tracked() if re.search(r"(^|/)(orders|experiment_users|customer_features|night_segments|stores)\.parquet$|top_customers|^powerbi/data/|^data/raw/|^demo_output/", f)]
    assert not bad


def test_stand_ins_are_one_to_one_repeatable_and_depend_on_the_key():
    ids = [f"C{i:05d}" for i in range(500)]
    a, b, c = stand_ins(ids, b"k" * 32), stand_ins(ids[::-1], b"k" * 32), stand_ins(ids, b"z" * 32)
    assert a == b and a != c and sorted(a.values()) == list(range(1, 501))
    order = [a[i] for i in ids]
    assert abs(pd.Series(order).corr(pd.Series(range(500)))) < .2          # ids do not leak the original order
    with pytest.raises(ValueError):
        replace_ids(pd.DataFrame(dict(customer_id=["unknown"])), "customer_id", a)


def _tracked():
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [f for f in out if f]


def test_raw_data_key_and_env_are_not_tracked():
    bad = [f for f in _tracked() if re.search(r"^data/raw/.*\.(csv|json)$|^data/processed/.*\.(parquet|duckdb)$|id_key|(^|/)\.env$|secrets\.toml$", f)]
    assert not bad


def test_no_secret_or_local_path_in_tracked_text():
    pat = re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|ghp_[A-Za-z0-9]{20,}|[Cc]:[\\/]+Users[\\/]")
    for f in _tracked():
        p = ROOT / f
        if p.suffix in {".py", ".md", ".sql", ".toml", ".yml", ".txt", ".json", ".csv", ".ipynb", ".dax", ".example"} and p.exists() and p.name != "test_privacy.py":
            hit = pat.search(p.read_text(encoding="utf-8", errors="ignore"))
            assert not hit, f"{f}: {hit.group(0)[:20]}"
