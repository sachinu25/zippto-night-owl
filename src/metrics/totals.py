"""Group totals: the only form in which order data leaves the analysis machine.

The dashboard and the copilot need to split and filter orders freely, but one row per order may not be published. So the pipeline
adds the orders up into groups (city x week x hour, store x date x period, ...) and publishes only those sums. Three rules hold,
and build() stops if one is broken:

  * no order, customer or rider id and no time of day finer than the hour is stored;
  * every group contains at least MIN_ORDERS orders (customer counts: at least MIN_CUSTOMERS customers);
  * every split adds up to the same totals, so an answer never depends on which table was used.

Besides sums, each group carries sums of squares and three cross products. They give the same 95% margins as the order rows would.
"""
from __future__ import annotations

from functools import lru_cache
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import BUNDLE_DIR

MIN_ORDERS = 10
MIN_CUSTOMERS = 10
TOTALS_FILE, CUSTOMERS_FILE = "order_totals.parquet", "customer_counts.parquet"

SUMS = ["gmv", "discount", "delivery_fee", "refund_amount", "goods_margin", "net_revenue", "rider_cost", "packaging_cost", "variable_cm",
        "store_cost_alloc", "cm", "delivered_minutes"]
SQUARES = ["gmv", "discount", "delivery_fee", "refund_amount", "net_revenue", "rider_cost", "variable_cm", "store_cost_alloc", "cm", "delivered_minutes"]
CROSS = [("cm", "net_revenue"), ("refund_amount", "gmv"), ("discount", "gmv")]
COUNTS = ["on_time_orders", "refunded_orders", "promo_orders"]
MEASURES = ["orders", *SUMS, *COUNTS, *[f"{c}_sq" for c in SQUARES], *[f"{a}_x_{b}" for a, b in CROSS]]

# columns that follow from a coarser choice: a table split by store also knows the city, and so on
IMPLIED = {"store_id": ["city"], "order_date": ["week_num", "month", "weekday", "is_post_launch"], "week_num": ["is_post_launch"],
           "hour_ist": ["hour_band", "period", "is_night"], "hour_band": ["period", "is_night"], "period": ["is_night"]}
DIMENSIONS = ["city", "store_id", "order_date", "week_num", "month", "weekday", "is_post_launch", "hour_ist", "hour_band", "period", "is_night",
              "experiment_group", "promo_code", "signup_cohort", "basket"]
BASKETS = ["Under 200", "200-399", "400-699", "700+"]

_G, _T, _L, _P = "experiment_group", "signup_cohort", "is_post_launch", "period"
SPLITS: list[tuple[str, ...]] = [
    ("city", "week_num", "hour_band", _G), ("city", "week_num", "hour_ist"), ("city", _L, "hour_ist", _G), ("city", _L, "weekday", "hour_ist"),
    ("city", "month", "hour_ist"), ("city", "week_num", _P, _T, _G), ("city", "order_date", _P, _G), ("city", "order_date", "hour_band"),
    ("city", "week_num", _P, "promo_code", _G), ("city", "week_num", _P, "basket"), ("city", _L, _P, "basket", _G), ("city", _L, "hour_ist", "promo_code", _G),
    ("city", "month", _L, _P, "promo_code", _G), ("month", _P, "basket", _G), ("city", "month", _L, _P, _T),
    ("store_id", "week_num", "hour_band"), ("store_id", "week_num", _P, _G), ("store_id", "order_date", _P), ("store_id", _L, "hour_ist"),
    ("store_id", _L, "weekday", "hour_band"), ("store_id", "month", _L, _P, _G), ("store_id", _L, _P, "promo_code", _G), ("store_id", _L, _P, "basket", _G),
    ("store_id", _L, _P, _T, _G),
    ("order_date", "hour_ist"), ("order_date", _P, _T), ("order_date", _P, "promo_code"), ("week_num", "hour_ist", _G), ("week_num", _P, "basket", _G),
    (_L, "weekday", _P, "promo_code", _G), (_L, "weekday", _P, "basket", _G), (_L, "weekday", _P, _T, _G), (_L, "weekday", "hour_ist", _G),
    (_L, "hour_ist", _T, _G), (_L, "hour_ist", "basket"), ("month", _L, "hour_ist", "promo_code"), ("month", "hour_ist", _T),
    (_L, _P, "promo_code", "basket", _T),
]


def name_of(split: tuple[str, ...]) -> str:
    short = {"store_id": "store", "order_date": "date", "week_num": "week", "is_post_launch": "launch", "hour_ist": "hour", "hour_band": "band", "experiment_group": "group",
             "promo_code": "promo", "signup_cohort": "tenure"}
    return "orders_by_" + "_".join(short.get(c, c) for c in split)


def columns_of(split: tuple[str, ...]) -> list[str]:
    have = set(split)
    for c in split:
        have.update(IMPLIED.get(c, []))
    return [d for d in DIMENSIONS if d in have]


NAMES = {name_of(s): s for s in SPLITS}


class NotPublished(ValueError):
    """The question needs a finer split than the published totals allow."""


# ----------------------------------------------------------------------------- build
def with_dimensions(e: pd.DataFrame, cohort: pd.Series) -> pd.DataFrame:
    """Order rows with every dimension and helper column. Used inside the pipeline only; never written to the bundle."""
    d = e[["order_id", "customer_id", "store_id", "city", "order_date", "week_num", "hour_ist", "hour_band", "period", "is_night", "is_post_launch", "experiment_group",
           "promo_code", *SUMS]].copy()
    d["signup_cohort"] = cohort.to_numpy()
    d["month"], d["weekday"] = d.order_date.dt.month, d.order_date.dt.day_of_week + 1
    d["basket"] = pd.cut(d.gmv, [-np.inf, 200, 400, 700, np.inf], labels=BASKETS, right=False).astype(str)
    d["promo_code"] = d.promo_code.astype(str).replace("", "No code")
    d["on_time_orders"], d["refunded_orders"], d["promo_orders"] = e.on_time.astype(bool).astype("int64"), (d.refund_amount > 0).astype("int64"), (d.discount > 0).astype("int64")
    if not ((d.promo_code == "No code") == (d.promo_orders == 0)).all():
        raise ValueError("a promo code without a discount, or the reverse")
    for c in SQUARES:
        d[f"{c}_sq"] = d[c] ** 2
    for a, b in CROSS:
        d[f"{a}_x_{b}"] = d[a] * d[b]
    d["orders"] = 1
    return d


def order_totals(d: pd.DataFrame) -> pd.DataFrame:
    parts, want = [], d[MEASURES].sum()
    for name, split in NAMES.items():
        g = d.groupby(columns_of(split), observed=True)[MEASURES].sum().reset_index()
        if g.orders.min() < MIN_ORDERS:
            raise ValueError(f"{name}: a group of only {g.orders.min()} orders would be published")
        if not np.allclose(g[MEASURES].sum().to_numpy(float), want.to_numpy(float), rtol=1e-9, atol=1e-3):
            raise ValueError(f"{name} does not add up to the total")
        parts.append(g.assign(grouping=name))
    t = pd.concat(parts, ignore_index=True)
    for c in MEASURES:
        t[c] = t[c].astype("int64") if c == "orders" or c in COUNTS else t[c].round(6)
    return t[["grouping", *DIMENSIONS, *MEASURES]]


# distinct customers cannot be added up, so they are counted for every split and time window that is offered
WINDOWS = {"since launch": (9, 16), "before launch": (1, 8), "all 16 weeks": (1, 16)} | {f"weeks {a}-{b}": (a, b) for a in range(9, 16) for b in range(a + 1, 17) if (a, b) != (9, 16)}
MONTH_SETS = {"months " + ", ".join(map(str, m)): m for n in (2, 3) for m in combinations((8, 9, 10, 11), n)}
_GEO = [(), ("city",), ("store_id",)]
CUSTOMER_SPLITS = [(*g, *x) for g in _GEO for x in [(), (_G,), (_T,), (_G, _T)]]
CUSTOMER_SPLITS += [(*g, t) for g in _GEO for t in ("week_num", "month", "hour_ist", "weekday", "is_weekend", "hour_band", "promo_code", "basket")]
CUSTOMER_SPLITS += [(_G, t) for t in ("week_num", "month", "hour_ist", "weekday", "is_weekend", "hour_band", "promo_code", "basket")]
CUSTOMER_SPLITS += [("month", t) for t in ("hour_ist", "weekday", "is_weekend", "hour_band", _T, "week_num")] + [(_T, "week_num")]
CUSTOMER_DIMS = ["city", "store_id", _G, _T, "week_num", "month", "hour_ist", "weekday", "is_weekend", "hour_band", "promo_code", "basket"]


def customer_counts(d: pd.DataFrame) -> pd.DataFrame:
    """Customers, customers with two or more orders, and orders, per window x period x split. Missing dimensions mean 'all'."""
    d = d[["customer_id", "period", *[c for c in CUSTOMER_DIMS if c != "is_weekend"]]].assign(is_weekend=d.weekday >= 6)
    d["customer_id"] = pd.factorize(d.customer_id)[0]
    out = []
    for window, span in [*WINDOWS.items(), *MONTH_SETS.items()]:
        w = d[d.month.isin(span)] if window in MONTH_SETS else d[d.week_num.between(*span)]
        splits = CUSTOMER_SPLITS if window in ("since launch", "before launch", "all 16 weeks") else [(), ("city",), (_G,), (_T,), ("store_id",), ("month",) if window in MONTH_SETS else ("week_num",)]
        for period in ("All", "Night", "Day"):
            p = w if period == "All" else w[w.period == period]
            if p.empty:
                continue
            for s in splits:
                n = p.groupby([*s, "customer_id"], observed=True).size().rename("n").reset_index()
                n["two"] = n.n >= 2
                g = n.groupby(list(s), observed=True) if s else n.groupby(np.zeros(len(n), int))
                r = g.agg(customers=("n", "size"), repeat_customers=("two", "sum"), orders=("n", "sum")).reset_index(drop=not s)
                out.append(r[r.customers >= MIN_CUSTOMERS].assign(time_window=window, period=period, split_by=", ".join(s)))
    t = pd.concat(out, ignore_index=True)
    for c in CUSTOMER_DIMS:
        if c not in t:
            t[c] = None
    for c in ("week_num", "month", "hour_ist", "weekday"):
        t[c] = t[c].astype("Int64")
    t["is_weekend"] = t.is_weekend.astype("boolean")
    return t[["time_window", "period", "split_by", *CUSTOMER_DIMS, "customers", "repeat_customers", "orders"]]


def delivery_minutes(d: pd.DataFrame) -> pd.DataFrame:
    """Orders per delivered minute, by city, period and phase; the long tail is one group so that no group is small."""
    x = d.assign(minutes=d.delivered_minutes.round().astype(int))
    out = []
    for keys, g in x.groupby(["city", "is_post_launch", "period"], observed=True):
        c = g.minutes.value_counts().sort_index()
        top = max(m for m in c.index if c[c.index >= m].sum() >= MIN_ORDERS)
        low = min(m for m in c.index if c[c.index <= m].sum() >= MIN_ORDERS)
        c = g.minutes.clip(low, top).value_counts().sort_index()
        while c.min() < MIN_ORDERS:                                 # a thin minute inside the range joins its neighbour
            m = c.idxmin()
            to = min((k for k in c.index if k != m), key=lambda k: (abs(k - m), k))
            c[to] += c.pop(m)
        out.append(pd.DataFrame(dict(city=keys[0], is_post_launch=keys[1], period=keys[2], minutes=c.index, orders=c.to_numpy())))
    return pd.concat(out, ignore_index=True)


def night_habits(d: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Weekly return of each first-night cohort, and customers by number of night orders; for all cities and per city."""
    n = d[(d.period == "Night") & d.is_post_launch]
    co, di = [], []
    for city, g in [("All", n), *n.groupby("city")]:
        first = g.groupby("customer_id").week_num.min().rename("cohort")
        act = g[["customer_id", "week_num"]].drop_duplicates().join(first, on="customer_id")
        c = act.groupby(["cohort", "week_num"]).size().rename("active").reset_index().merge(first.value_counts().rename("cohort_size").reset_index(), on="cohort")
        co.append(c[(c.active >= MIN_CUSTOMERS)].assign(city=city))
        k = g.groupby("customer_id").size()
        top = max(m for m in range(1, int(k.max()) + 1) if (k >= m).sum() >= MIN_CUSTOMERS)
        v = k.clip(upper=top).value_counts().sort_index()
        while v.iloc[-1] < MIN_CUSTOMERS:
            top -= 1
            v = k.clip(upper=top).value_counts().sort_index()
        di.append(pd.DataFrame(dict(city=city, night_orders=v.index, customers=v.to_numpy(), or_more=v.index == top)))
    return pd.concat(co, ignore_index=True)[["city", "cohort", "week_num", "active", "cohort_size"]], pd.concat(di, ignore_index=True)


# ----------------------------------------------------------------------------- read
def tables(t: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """One table per split, without the columns it does not have."""
    return {n: g[[*columns_of(NAMES[n]), *MEASURES]].reset_index(drop=True) for n, g in t.groupby("grouping", observed=True)}


@lru_cache(maxsize=2)
def load(folder: Path = BUNDLE_DIR) -> dict[str, pd.DataFrame]:
    t = pd.read_parquet(folder / TOTALS_FILE)
    out = {}
    for n, g in tables(t).items():
        for c in ("week_num", "month", "weekday", "hour_ist"):
            if c in g:
                g[c] = g[c].astype("int64")
        for c in ("is_night", "is_post_launch"):
            if c in g:
                g[c] = g[c].astype(bool)
        out[n] = g
    return out


@lru_cache(maxsize=2)
def _sizes(folder: Path = BUNDLE_DIR) -> dict[str, int]:
    return {n: len(g) for n, g in load(folder).items()}


def pick(need) -> str:
    """Name of the smallest published table that has every column in `need`."""
    need = {c for c in need if c in DIMENSIONS}
    fit = [n for n, s in NAMES.items() if need <= set(columns_of(s))]
    if not fit:
        words = {"store_id": "store", "order_date": "date", "week_num": "week", "hour_ist": "hour", "hour_band": "time of day", "experiment_group": "experiment group",
                 "promo_code": "promo code", "signup_cohort": "time since sign-up", "is_post_launch": "launch phase", "is_night": "night or day"}
        finest = [c for c in need if not any(c in IMPLIED.get(o, []) for o in need)]
        raise NotPublished("Splitting by " + ", ".join(sorted(words.get(c, c) for c in finest)) + f" at the same time would show groups of fewer than {MIN_ORDERS} orders. "
                           "The public version holds group totals only, so please drop one of them.")
    size = _sizes()
    return min(fit, key=lambda n: size.get(n, 10**9))
