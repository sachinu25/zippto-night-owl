"""The 12 official business questions - pandas implementation.

Independent of the SQL path: it reads the pandas-cleaned parquet files, while
sql/questions/*.sql run on the SQL-only cleaning views built from the raw table.
src/metrics/answers.py runs both and reconciles them.
"""
from __future__ import annotations

import json

import pandas as pd

from src.config import DQ_DIR, NIGHT_STORE_COST, PROCESSED_DIR, RAW_DIR


def _load():
    econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    sn = pd.read_parquet(PROCESSED_DIR / "store_nights.parquet")
    expt = pd.read_parquet(PROCESSED_DIR / "dim_experiment_assignment.parquet")
    return econ, sn, expt


def answer_all() -> dict:
    econ, sn, expt = _load()
    post = econ[econ["is_post_launch"]]
    night = post[post["is_night"]]
    day = post[~post["is_night"]]
    a = {}
    # Q1
    a["q01_delivered_orders"] = int(len(econ))
    # Q2
    g = post.groupby("city").agg(gmv=("gmv", "sum"), refunds=("refund_amount", "sum"))
    g["net_gmv"] = g["gmv"] - g["refunds"]
    g = g.sort_values("net_gmv", ascending=False)
    a["q02_net_gmv_by_city"] = {c: round(v, 2) for c, v in g["net_gmv"].items()}
    a["q02_rank"] = list(g.index)
    # Q3
    a["q03_night_share_pct"] = round(100 * len(night) / len(post), 8)
    # Q4
    a["q04_aov_night"] = round(night["gmv"].mean(), 8)
    a["q04_aov_day"] = round(day["gmv"].mean(), 8)
    # Q5
    a["q05_on_time_night_pct"] = round(100 * night["on_time"].astype(float).mean(), 8)
    a["q05_on_time_day_pct"] = round(100 * day["on_time"].astype(float).mean(), 8)
    # Q6 (night store cost = full cost-sheet amount incl. zero-order store-nights)
    total_store = len(sn) * NIGHT_STORE_COST
    a["q06_cm_per_order_night"] = round((night["variable_cm"].sum() - total_store) / len(night), 8)
    a["q06_cm_per_order_day"] = round(day["variable_cm"].sum() / len(day), 8)
    a["q06_cm_total_night"] = round(night["variable_cm"].sum() - total_store, 2)
    a["q06_cm_total_day"] = round(day["variable_cm"].sum(), 2)
    # Q7
    cs = sn.groupby("city")["store_cost"].sum()
    cv = night.groupby("city").agg(n=("order_id", "size"), vcm=("variable_cm", "sum"))
    cv["cm_per_order"] = (cv["vcm"] - cs) / cv["n"]
    cv = cv.sort_values("cm_per_order")
    a["q07_night_cm_per_order_by_city"] = {c: round(v, 8) for c, v in cv["cm_per_order"].items()}
    a["q07_most_negative_city"] = cv.index[0]
    # Q8
    per_cust = night.groupby("customer_id").size()
    a["q08_night_customers"] = int(len(per_cust))
    a["q08_repeat_customers"] = int((per_cust >= 2).sum())
    a["q08_night_repeat_rate_pct"] = round(100 * (per_cust >= 2).mean(), 8)
    # Q9
    a["q09_refund_rate_night_pct"] = round(100 * night["refund_amount"].sum() / night["gmv"].sum(), 8)
    a["q09_refund_rate_day_pct"] = round(100 * day["refund_amount"].sum() / day["gmv"].sum(), 8)
    # Q10/Q11 (raw-level facts from the cleaning run)
    summ = json.loads((DQ_DIR / "cleaning_summary.json").read_text())
    a["q10_duplicate_rows_removed"] = summ["duplicate_rows_removed_total"]
    a["q10_duplicate_order_rows"] = summ["duplicate_order_rows_removed"]
    a["q10_duplicate_refund_rows"] = summ["duplicate_refund_rows_removed"]
    raw = pd.read_csv(RAW_DIR / "orders.csv", usecols=["created_at"], dtype=str)
    a["q11_utc_rows"] = int(raw["created_at"].str.endswith("Z").sum())
    # Q12 (assigned-user denominator)
    n_night = night.groupby("customer_id").size()
    u = expt.assign(night_orders=expt["customer_id"].map(n_night).fillna(0))
    gg = u.groupby("experiment_group").agg(users=("customer_id", "size"), orders=("night_orders", "sum"))
    gg["per_user"] = gg["orders"] / gg["users"]
    a["q12_assigned_users"] = {k: int(v) for k, v in gg["users"].items()}
    a["q12_night_orders"] = {k: int(v) for k, v in gg["orders"].items()}
    a["q12_per_user_free_delivery"] = round(gg.loc["free_delivery", "per_user"], 6)
    a["q12_per_user_control"] = round(gg.loc["control", "per_user"], 6)
    a["q12_lift_pct"] = round(100 * (gg.loc["free_delivery", "per_user"] / gg.loc["control", "per_user"] - 1), 8)
    return a


if __name__ == "__main__":
    print(json.dumps(answer_all(), indent=2))
