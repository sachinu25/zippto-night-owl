"""All 12 answers: SQL (raw -> SQL cleaning) vs pandas pipeline; definition checks."""
import duckdb
import pandas as pd

from src.config import DB_PATH, PROCESSED_DIR
from src.metrics.answers import reconcile
from src.metrics.questions import answer_all


def test_sql_and_pandas_agree_on_every_answer():
    con = duckdb.connect(str(DB_PATH), read_only=True)
    rec, _ = reconcile(con, answer_all())
    con.close()
    assert rec["match"].all(), rec[~rec["match"]].to_string()
    assert len(rec) >= 27


def test_repeat_rate_definition(econ, answers):
    n = econ[econ.is_post_launch & econ.is_night].groupby("customer_id").size()
    assert answers["q08_night_customers"] == len(n)
    assert answers["q08_repeat_customers"] == int((n >= 2).sum())


def test_experiment_denominator_includes_zero_order_users(answers):
    ex = pd.read_parquet(PROCESSED_DIR / "dim_experiment_assignment.parquet")
    assert sum(answers["q12_assigned_users"].values()) == len(ex) == 42000
    assert answers["q12_assigned_users"]["free_delivery"] == 21098
    # far more users than night orderers -> denominator is not the ordering population
    assert answers["q08_night_customers"] < 42000 / 4


def test_refund_rate_uses_parent_classification(econ, answers):
    post = econ[econ.is_post_launch]
    n = post[post.is_night]
    assert abs(100 * n.refund_amount.sum() / n.gmv.sum() - answers["q09_refund_rate_night_pct"]) < 1e-9
