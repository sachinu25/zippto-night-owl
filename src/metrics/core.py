"""Shared metric engine used by the dashboard, the AI assistant and the tests.

Every KPI on the dashboard is computed here from the published group totals (src/metrics/totals.py). They are sums of the same
order-level table the SQL answers are reconciled against, so dashboard numbers reconcile by construction
(tests/test_dashboard_reconciliation.py proves it, filter by filter, whenever the order table is present).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd

from src.config import BUNDLE_DIR
from src.metrics import totals

FIRST_DAY, LAST_DAY = pd.Timestamp("2026-08-03"), pd.Timestamp("2026-11-22")


@dataclass
class Filters:
    cities: list | None = None
    date_from: pd.Timestamp | None = None
    date_to: pd.Timestamp | None = None
    weeks: list | None = None
    hour_bands: list | None = None
    periods: list | None = None            # ["Night", "Day"]
    groups: list | None = None             # experiment groups
    stores: list | None = None
    cohorts: list | None = None            # signup cohorts
    post_launch_only: bool = False

    def has_dates(self) -> bool:
        """True when the date range really cuts something off."""
        first = pd.Timestamp("2026-09-28") if self.post_launch_only else FIRST_DAY
        return bool((self.date_from is not None and pd.Timestamp(self.date_from) > first) or (self.date_to is not None and pd.Timestamp(self.date_to) < LAST_DAY))

    def dimensions(self) -> set[str]:
        """Columns a table needs before these filters can be applied to it."""
        need = {c for v, c in [(self.cities, "city"), (self.weeks, "week_num"), (self.hour_bands, "hour_band"), (self.periods, "period"), (self.groups, "experiment_group"),
                               (self.stores, "store_id"), (self.cohorts, "signup_cohort"), (self.post_launch_only, "is_post_launch")] if v}
        return need | ({"order_date"} if self.has_dates() else set())


def apply_filters(o: pd.DataFrame, f: Filters) -> pd.DataFrame:
    m = pd.Series(True, index=o.index)
    if f.cities: m &= o["city"].isin(f.cities)
    if f.has_dates():
        if f.date_from is not None: m &= o["order_date"] >= pd.Timestamp(f.date_from)
        if f.date_to is not None: m &= o["order_date"] <= pd.Timestamp(f.date_to)
    if f.weeks: m &= o["week_num"].isin(f.weeks)
    if f.hour_bands: m &= o["hour_band"].isin(f.hour_bands)
    if f.periods: m &= o["period"].isin(f.periods)
    if f.groups: m &= o["experiment_group"].isin(f.groups)
    if f.stores: m &= o["store_id"].isin(f.stores)
    if f.cohorts: m &= o["signup_cohort"].isin(f.cohorts)
    if f.post_launch_only: m &= o["is_post_launch"]
    return o[m]


def view(f: Filters, *by: str) -> pd.DataFrame:
    """Filtered totals that can be grouped by the given columns, from the smallest published table that allows it."""
    return apply_filters(totals.load()[totals.pick(f.dimensions() | set(by))], f)


def filter_store_nights(sn: pd.DataFrame, f: Filters) -> pd.DataFrame:
    """Store-night rows matching the filters that are meaningful for a store-night
    (city, store, date, week, Night period). Used only for zero-order (unabsorbed) cost."""
    m = pd.Series(True, index=sn.index)
    if f.cities: m &= sn["city"].isin(f.cities)
    if f.stores: m &= sn["store_id"].isin(f.stores)
    if f.date_from is not None: m &= sn["night_date"] >= pd.Timestamp(f.date_from)
    if f.date_to is not None: m &= sn["night_date"] <= pd.Timestamp(f.date_to)
    if f.weeks: m &= sn["week_num"].isin(f.weeks)
    if f.periods and "Night" not in f.periods: m &= False
    if f.hour_bands and "00-04 Night" not in f.hour_bands: m &= False
    return sn[m]


def unabsorbed_cost(sn_f: pd.DataFrame, f: Filters) -> float:
    # zero-order store-night cost cannot be attributed to an experiment group or cohort
    if f.groups or f.cohorts:
        return 0.0
    return float(sn_f["unabsorbed_cost"].sum())


@lru_cache(maxsize=1)
def _customer_table() -> pd.DataFrame:
    return pd.read_parquet(BUNDLE_DIR / totals.CUSTOMERS_FILE)


def customers(f: Filters, period: str = "All") -> tuple[int, int, int] | None:
    """(customers, customers with 2+ orders, orders) for these filters; None when that count is not published.

    Every customer has one city, one experiment group and one sign-up cohort, so counts add up over those.
    They do not add up over weeks, hours or stores; for these only single values and the listed week ranges exist.
    """
    if f.periods and set(f.periods) != {"Night", "Day"}:
        if period != "All" and period not in f.periods:
            return (0, 0, 0)
        period = f.periods[0]
    if f.has_dates():
        return None
    window, extra = "since launch" if f.post_launch_only else "all 16 weeks", {}
    if f.weeks:
        w = sorted(x for x in f.weeks if x >= 9 or not f.post_launch_only)
        if not w:
            return (0, 0, 0)
        if len(w) == 1:
            extra["week_num"] = w
        elif w != list(range(w[0], w[-1] + 1)):
            return None
        else:
            window = {(9, 16): "since launch", (1, 8): "before launch", (1, 16): "all 16 weeks"}.get((w[0], w[-1]), f"weeks {w[0]}-{w[-1]}")
    if f.hour_bands:
        if f.hour_bands == ["00-04 Night"]:
            if period == "Day":
                return (0, 0, 0)
            period = "Night"
        elif len(f.hour_bands) == 1:
            extra["hour_band"] = f.hour_bands
        else:
            return None
    if f.stores:
        if len(f.stores) > 1:
            return None
        s = totals.load()["orders_by_store_launch_hour"]
        if f.cities and s.loc[s.store_id == f.stores[0], "city"].iloc[0] not in f.cities:
            return (0, 0, 0)
        extra["store_id"] = f.stores
    if f.cities and not f.stores:
        extra["city"] = f.cities
    if f.groups and len(set(f.groups)) < 2:
        extra["experiment_group"] = f.groups
    if f.cohorts and len(set(f.cohorts)) < 4:
        extra["signup_cohort"] = f.cohorts
    t = _customer_table()
    split = next((s for s in totals.CUSTOMER_SPLITS if set(s) == set(extra)), None)
    if split is None:
        return None
    t = t[(t.time_window == window) & (t.period == period) & (t.split_by == ", ".join(split))]
    for c, v in extra.items():
        t = t[t[c].isin(v)]
    return tuple(int(x) for x in t[["customers", "repeat_customers", "orders"]].sum()) if len(t) else None


def kpis(o: pd.DataFrame, sn: pd.DataFrame | None = None, f: Filters | None = None) -> dict:
    """KPIs of a filtered totals table (from view()). Customer figures are None where their count is not published."""
    fil = f or Filters()
    n = int(o["orders"].sum())
    if n == 0:
        return dict(orders=0)
    unab = unabsorbed_cost(filter_store_nights(sn, fil), fil) if sn is not None else 0.0
    s = o[totals.MEASURES].sum()
    store_cost = float(s["store_cost_alloc"]) + unab
    cm = float(s["variable_cm"]) - store_cost
    night = int(o.loc[o["is_night"], "orders"].sum()) if "is_night" in o else None
    every, at_night = (customers(f), customers(f, "Night")) if f else (None, None)
    return dict(
        orders=n, gmv=float(s["gmv"]), refunds=float(s["refund_amount"]), net_gmv=float(s["gmv"] - s["refund_amount"]),
        discount=float(s["discount"]), delivery_fee=float(s["delivery_fee"]),
        net_revenue=float(s["net_revenue"]), rider_cost=float(s["rider_cost"]),
        packaging_cost=float(s["packaging_cost"]), store_cost=store_cost,
        variable_cm=float(s["variable_cm"]), cm=cm, cm_per_order=cm / n,
        aov=float(s["gmv"] / n), night_orders=night, night_share=None if night is None else night / n,
        repeat_rate=at_night[1] / at_night[0] if at_night and at_night[0] else np.nan,
        night_customers=at_night[0] if at_night else None, on_time=float(s["on_time_orders"] / n),
        refund_rate=float(s["refund_amount"] / s["gmv"]), customers=every[0] if every else None,
    )


def pnl_by(o: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    g = o.groupby(keys, observed=True).agg(
        orders=("orders", "sum"), gmv=("gmv", "sum"), refunds=("refund_amount", "sum"),
        net_revenue=("net_revenue", "sum"), rider_cost=("rider_cost", "sum"),
        packaging_cost=("packaging_cost", "sum"), store_cost=("store_cost_alloc", "sum"),
        variable_cm=("variable_cm", "sum"), cm=("cm", "sum"), on_time=("on_time_orders", "sum"), minutes=("delivered_minutes", "sum")).reset_index()
    g["on_time"], g["minutes"] = g["on_time"] / g["orders"], g["minutes"] / g["orders"]
    g["aov"] = g["gmv"] / g["orders"]
    g["cm_per_order"] = g["cm"] / g["orders"]
    g["variable_cm_per_order"] = g["variable_cm"] / g["orders"]
    return g
