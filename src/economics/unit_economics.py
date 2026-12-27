"""Unit-economics engine (order level + store-night allocation).

Formulas (from cost_sheet.json + cost_rider_by_hour.csv + questions.md):

  GMV                 = order basket value (gmv column)
  Discount            = promo discount (SAVE15 / NIGHT15; 15% capped at INR 75)
  Goods margin        = 22% x (GMV - Discount)                     [cost sheet: gross_margin_on_goods]
  Net revenue         = Goods margin + Delivery fee                 [cost sheet 'notes']
  Rider cost          = rider_cost_per_order[IST hour of order]     [cost_rider_by_hour.csv]
  Packaging cost      = INR 7 per order                             [cost sheet]
  Variable CM         = Net revenue - Rider cost - Packaging
  Night store cost    = INR 2,300 per night-enabled store per night (00:00-04:00 IST) since launch,
                        spread equally over that store-night's delivered orders.
                        Store-nights with ZERO orders still cost INR 2,300: this 'unabsorbed' cost
                        is kept in the store-night table and charged to the night totals
                        (city / store / date) so that total allocated cost reconciles exactly
                        with 16 stores x 56 nights x 2,300.
  Contribution margin = Variable CM - allocated night store cost

Refund treatment: the official CM definition ('net revenue after discounts, minus rider,
packaging and night store cost') does not deduct refunds, so the headline CM follows it.
Two refund-adjusted sensitivities are also produced:
  cm_refund_margin   = CM - 22% x refund   (refund reverses the take on refunded goods)
  cm_refund_full     = CM - refund         (refunded goods are a full write-off)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from src.config import (GROSS_MARGIN, LAUNCH_TS, NIGHT_STORE_COST, PACKAGING_COST,
                        PROCESSED_DIR, STUDY_END, load_rider_cost)


def load_clean_orders(delivered_only: bool = True) -> pd.DataFrame:
    o = pd.read_parquet(PROCESSED_DIR / "orders_clean.parquet")
    return o[o["is_delivered"]].copy() if delivered_only else o


def build_store_nights(delivered: pd.DataFrame, stores: pd.DataFrame) -> pd.DataFrame:
    """Full grid: every night-enabled store x every night since launch (incl. zero-order nights)."""
    nights = pd.date_range(LAUNCH_TS.normalize(), STUDY_END - pd.Timedelta(days=1), freq="D")
    ns = stores[stores["night_enabled"]][["store_id", "city"]]
    grid = ns.merge(pd.DataFrame({"night_date": nights}), how="cross")
    night_orders = delivered[delivered["is_night"] & delivered["is_post_launch"]]
    cnt = night_orders.groupby(["store_id", "order_date"]).agg(
        n_orders=("order_id", "size"), gmv=("gmv", "sum")).reset_index().rename(
        columns={"order_date": "night_date"})
    sn = grid.merge(cnt, on=["store_id", "night_date"], how="left")
    sn["n_orders"] = sn["n_orders"].fillna(0).astype(int)
    sn["gmv"] = sn["gmv"].fillna(0.0)
    sn["store_cost"] = NIGHT_STORE_COST
    sn["cost_per_order"] = np.where(sn["n_orders"] > 0, NIGHT_STORE_COST / sn["n_orders"].clip(lower=1), np.nan)
    sn["unabsorbed_cost"] = np.where(sn["n_orders"] == 0, NIGHT_STORE_COST, 0.0)
    sn["week_num"] = ((sn["night_date"] - pd.Timestamp("2026-08-03")).dt.days // 7 + 1).astype(int)
    sn["weekday"] = sn["night_date"].dt.day_name()
    # orders at non-night-enabled stores at night would get no allocation -> assert none
    bad = night_orders[~night_orders["night_enabled_store"]]
    assert bad.empty, f"{len(bad)} night orders at non-night-enabled stores"
    return sn


def compute_order_economics(delivered: pd.DataFrame, store_nights: pd.DataFrame) -> pd.DataFrame:
    rider = load_rider_cost()
    e = delivered.copy()
    e["net_goods_value"] = e["gmv"] - e["discount"]
    e["goods_margin"] = GROSS_MARGIN * e["net_goods_value"]
    e["net_revenue"] = e["goods_margin"] + e["delivery_fee"]
    e["rider_cost"] = e["hour_ist"].map(rider)
    e["packaging_cost"] = PACKAGING_COST
    e["variable_cm"] = e["net_revenue"] - e["rider_cost"] - e["packaging_cost"]
    alloc = store_nights.set_index(["store_id", "night_date"])["cost_per_order"]
    key = pd.MultiIndex.from_arrays([e["store_id"], e["order_date"]])
    is_alloc = e["is_night"] & e["is_post_launch"]
    e["store_cost_alloc"] = np.where(is_alloc, alloc.reindex(key).to_numpy(), 0.0)
    e["store_cost_alloc"] = e["store_cost_alloc"].fillna(0.0)
    e["cm"] = e["variable_cm"] - e["store_cost_alloc"]
    e["cm_refund_margin"] = e["cm"] - GROSS_MARGIN * e["refund_amount"]
    e["cm_refund_full"] = e["cm"] - e["refund_amount"]
    e["net_gmv"] = e["gmv"] - e["refund_amount"]
    return e


def reconcile(econ: pd.DataFrame, sn: pd.DataFrame) -> dict:
    expected = len(sn) * NIGHT_STORE_COST
    allocated = float(econ["store_cost_alloc"].sum())
    unabsorbed = float(sn["unabsorbed_cost"].sum())
    out = dict(store_nights=len(sn), zero_order_store_nights=int((sn["n_orders"] == 0).sum()),
               expected_total_store_cost=expected, allocated_to_orders=round(allocated, 4),
               unabsorbed_zero_order_cost=unabsorbed,
               difference=round(expected - allocated - unabsorbed, 6))
    assert abs(out["difference"]) < 1e-6, out
    return out


def period_summary(econ: pd.DataFrame, sn: pd.DataFrame, by: list[str] | None = None,
                   post_only: bool = True) -> pd.DataFrame:
    """Aggregate P&L. Unabsorbed zero-order store-night cost is charged to Night rows
    (and to the matching city/store/week if those are in `by`)."""
    d = econ[econ["is_post_launch"]] if post_only else econ
    by = by or []
    keys = ["period"] + by
    agg = d.groupby(keys).agg(
        orders=("order_id", "size"), gmv=("gmv", "sum"), discount=("discount", "sum"),
        refunds=("refund_amount", "sum"), goods_margin=("goods_margin", "sum"),
        delivery_fee=("delivery_fee", "sum"), net_revenue=("net_revenue", "sum"),
        rider_cost=("rider_cost", "sum"), packaging_cost=("packaging_cost", "sum"),
        variable_cm=("variable_cm", "sum"), store_cost_alloc=("store_cost_alloc", "sum"),
    ).reset_index()
    sn_keys = [k for k in by if k in ("city", "store_id", "week_num")]
    if set(by) - set(sn_keys):
        unab = None  # cannot attribute zero-order costs to other dimensions (e.g. hour, group)
    else:
        unab = sn.groupby(sn_keys)["unabsorbed_cost"].sum().reset_index() if sn_keys else \
            pd.DataFrame({"unabsorbed_cost": [sn["unabsorbed_cost"].sum()]})
        unab["period"] = "Night"
    if unab is not None:
        agg = agg.merge(unab, on=["period"] + sn_keys, how="left")
        agg["unabsorbed_cost"] = agg["unabsorbed_cost"].fillna(0.0)
    else:
        agg["unabsorbed_cost"] = 0.0
    agg["store_cost_total"] = agg["store_cost_alloc"] + agg["unabsorbed_cost"]
    agg["cm"] = agg["variable_cm"] - agg["store_cost_total"]
    agg["cm_per_order"] = agg["cm"] / agg["orders"]
    agg["aov"] = agg["gmv"] / agg["orders"]
    agg["net_revenue_per_order"] = agg["net_revenue"] / agg["orders"]
    agg["cm_pct_gmv"] = agg["cm"] / agg["gmv"]
    return agg


def run(verbose: bool = True):
    delivered = load_clean_orders()
    stores = pd.read_parquet(PROCESSED_DIR / "dim_stores.parquet")
    sn = build_store_nights(delivered, stores)
    econ = compute_order_economics(delivered, sn)
    rec = reconcile(econ, sn)
    econ.to_parquet(PROCESSED_DIR / "order_economics.parquet", index=False)
    sn.to_parquet(PROCESSED_DIR / "store_nights.parquet", index=False)
    if verbose:
        print(rec)
        print(period_summary(econ, sn).T)
    return econ, sn, rec


if __name__ == "__main__":
    run()
