import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.config import PROCESSED_DIR as P  # noqa: E402
from src.config import RAW_DIR, TABLES_DIR  # noqa: E402


def _need(path):
    if not path.exists():
        pytest.skip(f"{path.name} missing - run `python run_all.py` in a private checkout first")


@pytest.fixture(scope="session")
def econ():
    _need(P / "order_economics.parquet")
    return pd.read_parquet(P / "order_economics.parquet")


@pytest.fixture(scope="session")
def orders_clean():
    _need(P / "orders_clean.parquet")
    return pd.read_parquet(P / "orders_clean.parquet")


@pytest.fixture(scope="session")
def store_nights():
    _need(P / "store_nights.parquet")
    return pd.read_parquet(P / "store_nights.parquet")


@pytest.fixture(scope="session")
def answers():
    p = TABLES_DIR / "answers.json"
    _need(p)
    return json.loads(p.read_text())


@pytest.fixture(scope="session")
def summary():
    p = ROOT / "reports" / "data_quality" / "cleaning_summary.json"
    _need(p)
    return json.loads(p.read_text())


DATA_MODULES = {"test_cleaning", "test_economics", "test_questions_reconciliation", "test_whatif"}


def pytest_collection_modifyitems(config, items):
    """On a fresh clone (raw data not committed) skip data-dependent tests with instructions."""
    if (RAW_DIR / "orders.csv").exists() and (P / "order_economics.parquet").exists():
        return
    skip = pytest.mark.skip(reason="needs the competition data, which is not in the repository (data/README.md)")
    for it in items:
        if it.module.__name__.split(".")[-1] in DATA_MODULES:
            it.add_marker(skip)


@pytest.fixture
def with_order_rows(monkeypatch):
    """The sandbox holds no order rows. This pretends it did, to test that the guard would still protect the ids in them."""
    from ai_assistant import engine, guard
    cols = engine.table_columns() | {"orders": {"order_id", "customer_id", "city", "gmv", "is_night"}, "experiment_users": {"customer_id", "city", "night_orders"}}
    monkeypatch.setattr(guard, "ALLOWED_TABLES", guard.ALLOWED_TABLES | {"orders", "experiment_users"})
    monkeypatch.setattr(engine, "table_columns", lambda: cols)
    monkeypatch.setattr(guard, "LARGE", guard.LARGE | {"orders", "experiment_users"})
