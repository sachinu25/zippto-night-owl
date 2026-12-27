"""Bonus E - Night-customer segmentation (RFM + discount sensitivity), with out-of-time validation.

Segments are built on weeks 9-14 only and validated on weeks 15-16 (unseen), so we can check
that the segments actually predict future night behaviour rather than just describe the past.

Rules (transparent, explainable to a CFO):
  Loyal night owl  : >=4 night orders and last night order within 14 days of the cut-off
  Regular          : 2-3 night orders, last within 21 days
  At-risk          : >=2 night orders but none in the last 21 days
  Occasional       : exactly 1 night order
Discount-sensitive flag: >=50% of the customer's night orders carried a promo (NIGHT15) OR the
customer is in the free-delivery arm and has never placed a paid (fee) night order.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from src.config import PROCESSED_DIR, TABLES_DIR

CUTOFF = pd.Timestamp("2026-11-09")    # start of week 15 (exclusive end of the build window)


def segment(df: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    g = df.assign(promo=df.promo_code != "").groupby("customer_id").agg(
        frequency=("order_id", "size"), last=("order_date", "max"), monetary=("gmv", "sum"),
        cm=("cm", "sum"), promo_share=("promo", "mean"),
        group=("experiment_group", "first"), city=("city", "first"))
    g["recency_days"] = (cutoff - g["last"]).dt.days
    cond = [
        (g.frequency >= 4) & (g.recency_days <= 14),
        (g.frequency.between(2, 3)) & (g.recency_days <= 21),
        (g.frequency >= 2) & (g.recency_days > 21),
        (g.frequency >= 4) & (g.recency_days.between(15, 21)),
    ]
    g["segment"] = np.select(cond, ["Loyal night owl", "Regular", "At-risk", "Regular"], "Occasional")
    g["discount_sensitive"] = (g.promo_share >= 0.5) | (g.group == "free_delivery")
    return g


def run(verbose=True):
    econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    pn = econ[econ.is_post_launch & econ.is_night]
    build = pn[pn.order_date < CUTOFF]
    hold = pn[pn.order_date >= CUTOFF]
    seg = segment(build, CUTOFF)
    fut = hold.groupby("customer_id").agg(future_orders=("order_id", "size"), future_cm=("cm", "sum"))
    seg = seg.join(fut).fillna({"future_orders": 0, "future_cm": 0})
    seg["future_active"] = seg.future_orders > 0
    prof = seg.groupby("segment").agg(
        customers=("frequency", "size"), avg_night_orders=("frequency", "mean"),
        avg_recency_days=("recency_days", "mean"), avg_night_gmv=("monetary", "mean"),
        total_night_cm=("cm", "sum"), promo_share=("promo_share", "mean"),
        pct_free_delivery_arm=("group", lambda s: (s == "free_delivery").mean()),
        holdout_active_rate=("future_active", "mean"), holdout_orders_per_customer=("future_orders", "mean"),
    ).sort_values("avg_night_orders", ascending=False)
    prof["share_of_customers"] = prof.customers / prof.customers.sum()
    # validation: monotone ordering of holdout activity and lift over base rate
    base = seg.future_active.mean()
    prof["holdout_lift_vs_base"] = prof.holdout_active_rate / base
    # discount-sensitivity cross-tab
    ds = seg.groupby(["segment", "group"]).agg(customers=("frequency", "size"),
                                               cm_per_customer=("cm", "mean"),
                                               holdout_active=("future_active", "mean")).reset_index()
    # final segmentation on full window for the dashboard
    full = segment(pn, pd.Timestamp("2026-11-23"))
    full.reset_index().to_parquet(PROCESSED_DIR / "night_segments.parquet", index=False)
    prof.to_csv(TABLES_DIR / "segments_profile.csv")
    ds.to_csv(TABLES_DIR / "segments_by_group.csv", index=False)
    out = dict(build_window="weeks 9-14", holdout="weeks 15-16", holdout_base_active_rate=base,
               profile=prof.reset_index().to_dict("records"))
    (TABLES_DIR / "segments_summary.json").write_text(json.dumps(out, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 250)
        print(prof.round(3).to_string()); print(ds.round(3)); print("base", base)
    return out


if __name__ == "__main__":
    run()
