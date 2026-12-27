"""Bonus A - Do night users also order more during the day?

Two lenses, kept strictly separate:
 1. CAUSAL (experiment): free night delivery was randomised, so the treatment-vs-control
    difference in DAY orders per assigned user is a causal estimate of spillover from
    *cheaper night delivery* onto daytime ordering.
 2. OBSERVATIONAL (adopters vs non-adopters): night adopters self-select, so a raw
    comparison is biased (heavy users adopt everything). We use a difference-in-differences
    on day orders (pre weeks 1-8 vs post weeks 9-16) within strata of pre-period order
    frequency x city (coarsened exact matching). Still not causal: adopters may have been
    on a rising trajectory anyway.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from src.config import PROCESSED_DIR, TABLES_DIR
from src.experiments.analysis import compare_means


def run(verbose=True):
    econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    u = pd.read_parquet(PROCESSED_DIR / "experiment_users.parquet")
    day = econ[~econ.is_night]
    pre_d = day[~day.is_post_launch].groupby("customer_id").agg(pre_day_orders=("order_id", "size"),
                                                                 pre_day_gmv=("gmv", "sum"), pre_day_cm=("cm", "sum"))
    post_d = day[day.is_post_launch].groupby("customer_id").agg(post_day_orders=("order_id", "size"),
                                                                 post_day_gmv=("gmv", "sum"), post_day_cm=("cm", "sum"))
    u = u.join(pre_d, on="customer_id").join(post_d, on="customer_id").fillna(
        {c: 0 for c in list(pre_d.columns) + list(post_d.columns)})
    u["night_adopter"] = u["night_orders"] > 0
    out = {}
    # 1. causal
    t, c = u[u.experiment_group == "free_delivery"], u[u.experiment_group == "control"]
    out["causal_day_orders"] = compare_means(t.post_day_orders, c.post_day_orders, "day orders/user (ITT)")
    out["causal_day_cm"] = compare_means(t.post_day_cm, c.post_day_cm, "day CM/user (ITT)")
    # 2. observational raw
    a, n = u[u.night_adopter], u[~u.night_adopter]
    raw = pd.DataFrame({
        "group": ["night adopters", "non-adopters"],
        "users": [len(a), len(n)],
        "pre_day_orders_per_user": [a.pre_day_orders.mean(), n.pre_day_orders.mean()],
        "post_day_orders_per_user": [a.post_day_orders.mean(), n.post_day_orders.mean()],
        "pre_day_gmv_per_user": [a.pre_day_gmv.mean(), n.pre_day_gmv.mean()],
        "post_day_gmv_per_user": [a.post_day_gmv.mean(), n.post_day_gmv.mean()],
        "post_day_cm_per_user": [a.post_day_cm.mean(), n.post_day_cm.mean()],
    })
    raw["change_day_orders"] = raw.post_day_orders_per_user - raw.pre_day_orders_per_user
    out["raw_comparison"] = raw.to_dict("records")
    # 3. DiD within strata of pre-period frequency x city (CEM)
    u["pre_bucket"] = pd.cut(u.pre_day_orders, [-1, 0, 1, 2, 3, 4, 6, 9, 1000]).astype(str)
    u["delta_day_orders"] = u.post_day_orders - u.pre_day_orders
    u["delta_day_gmv"] = u.post_day_gmv - u.pre_day_gmv
    strata = u.groupby(["pre_bucket", "city", "night_adopter"]).agg(
        n=("customer_id", "size"), d_orders=("delta_day_orders", "mean"), d_gmv=("delta_day_gmv", "mean"),
        post_orders=("post_day_orders", "mean")).unstack("night_adopter")
    strata = strata.dropna()
    w = strata[("n", True)]
    did_orders = float(((strata[("d_orders", True)] - strata[("d_orders", False)]) * w).sum() / w.sum())
    did_gmv = float(((strata[("d_gmv", True)] - strata[("d_gmv", False)]) * w).sum() / w.sum())
    matched_post = float(((strata[("post_orders", True)] - strata[("post_orders", False)]) * w).sum() / w.sum())
    # bootstrap CI for DiD (resample users)
    rng = np.random.default_rng(7)
    boots = []
    arr = u[["pre_bucket", "city", "night_adopter", "delta_day_orders"]]
    for _ in range(200):
        s = arr.sample(len(arr), replace=True, random_state=int(rng.integers(1e9)))
        g = s.groupby(["pre_bucket", "city", "night_adopter"]).delta_day_orders.agg(["mean", "size"]).unstack()
        g = g.dropna()
        ww = g[("size", True)]
        boots.append(((g[("mean", True)] - g[("mean", False)]) * ww).sum() / ww.sum())
    out["did_day_orders_per_user"] = did_orders
    out["did_day_orders_ci"] = np.percentile(boots, [2.5, 97.5]).tolist()
    out["did_day_gmv_per_user"] = did_gmv
    out["matched_post_day_orders_gap"] = matched_post
    out["baseline_post_day_orders_nonadopters"] = float(n.post_day_orders.mean())
    # cohort view: day orders by week for adopters vs non-adopters
    wk = day.assign(adopter=day.customer_id.isin(u.loc[u.night_adopter, "customer_id"])).groupby(
        ["week_num", "adopter"]).customer_id.size().unstack()
    wk = wk.div(pd.Series({True: len(a), False: len(n)}), axis=1)
    wk.columns = ["non_adopter_day_orders_per_user", "adopter_day_orders_per_user"]
    wk.to_csv(TABLES_DIR / "spillover_weekly.csv")
    raw.to_csv(TABLES_DIR / "spillover_raw.csv", index=False)
    (TABLES_DIR / "spillover_summary.json").write_text(json.dumps(out, indent=2, default=float))
    if verbose:
        print(json.dumps(out, indent=1, default=float)); print(wk.round(3))
    return out


if __name__ == "__main__":
    run()
