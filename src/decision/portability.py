"""Will demand follow the remaining stores? Evidence from the data, not an assumption.

The plan closes night stores, and its value depends on how much demand follows. No night store has closed, so
retention was never observed directly. Four things that ARE in the data bear on it:

  1. Routing       Is a customer tied to a store? Compare how often consecutive orders come from the same store
                   with what random assignment within the city would give.
  2. As-if closure Only 4 of 7 stores per city open at night, so night delivery already is a consolidation. Customers
                   whose pre-launch orders happened to come from stores that stay shut at night are compared with
                   customers whose orders came from stores that open. Pre-launch store exposure looks random (test 1),
                   so this is close to a natural experiment.
  3. Speed         Fewer stores probably means longer trips. Do slower deliveries make customers order less afterwards?
  4. Load          Does service get worse in busy store-hours? What load would the plan create?

What this can NOT show: the effect of a permanently slower service (test 3 sees single slow deliveries, 4 to 27
minutes), or the delivery time after closures (no distances in the data; the square-root law below is a standard
approximation, labelled HYPOTHETICAL). The 90% base case is therefore kept, not raised.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from src.config import CITIES, PROCESSED_DIR, TABLES_DIR
from src.decision import risk

SEED, N_SIM = 20261226, 4000
TRAVEL_SHARES = (0.5, 1.0)       # share of delivery minutes that is travel: unknown, so two bounds
BANDS = [0, 3, 6, 9, 12, 15, 18, 99]


def _load():
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet",
                        columns=["order_id", "customer_id", "store_id", "city", "order_ts_ist", "order_date", "hour_ist", "is_night",
                                 "is_post_launch", "experiment_group", "night_enabled_store", "delivered_minutes", "on_time",
                                 "rider_id"])
    e["on_time"] = e.on_time.astype(float)
    return e.sort_values(["customer_id", "order_ts_ist"], kind="stable")


# ------------------------------------------------------------------ 1. routing
def routing(e: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for label, d in [("Night", e[e.is_post_launch & e.is_night]), ("Day", e[~e.is_night])]:
        prev = d.groupby("customer_id").store_id.shift()
        pairs = d[prev.notna()].assign(same=(d.store_id == prev)[prev.notna()])
        for c in CITIES + ["All cities"]:
            x, p = (d, pairs) if c == "All cities" else (d[d.city == c], pairs[pairs.city == c])
            share = x.groupby(["city", "store_id"]).size() / x.groupby("city").size()
            by_city = (share ** 2).groupby("city").sum()
            exp = float(p.city.map(by_city).mean())
            same, n = float(p.same.mean()), len(p)
            se = np.sqrt(exp * (1 - exp) / n)
            o4 = x.groupby("customer_id").store_id.agg(["size", "nunique"])
            o4 = o4[o4["size"] >= 4]
            rows.append(dict(period=label, city=c, stores=int(share.groupby("city").size().max()), repeat_pairs=n,
                             same_store_pct=100 * same, expected_if_random_pct=100 * exp, diff_pp=100 * (same - exp),
                             ci_low_pp=100 * (same - exp - 1.96 * se), ci_high_pp=100 * (same - exp + 1.96 * se),
                             customers_4plus=len(o4), multi_store_pct=100 * float((o4["nunique"] > 1).mean())))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 2. as-if closure
def as_if_closure(e: pd.DataFrame) -> tuple[pd.DataFrame, dict, np.ndarray]:
    pre = e[~e.is_post_launch]
    g = pre.groupby("customer_id").agg(pre_orders=("order_id", "size"), closed_share=("night_enabled_store", "mean"),
                                       city=("city", "first")).reset_index()
    g["closed_share"] = 1 - g.closed_share
    night = e[e.is_post_launch & e.is_night]
    g["night_orders"] = g.customer_id.map(night.groupby("customer_id").size()).fillna(0.0)
    g["night_active"] = (g.night_orders > 0).astype(float)
    g["exposure"] = np.where(g.closed_share == 0, "All earlier orders from stores open at night",
                             np.where(g.closed_share == 1, "All earlier orders from stores shut at night", "Both kinds"))
    tab = g.groupby("exposure").agg(customers=("customer_id", "size"), pre_orders=("pre_orders", "mean"),
                                    night_orders=("night_orders", "mean"), sd=("night_orders", "std"),
                                    night_active_pct=("night_active", lambda s: 100 * s.mean())).reset_index()
    tab["se"] = tab.sd / np.sqrt(tab.customers)
    m = smf.ols("night_orders ~ closed_share + pre_orders + C(city)", g).fit(cov_type="HC1")
    b, se = float(m.params["closed_share"]), float(m.bse["closed_share"])
    base = float(m.predict(g.assign(closed_share=0.0)).mean())       # demand if every earlier store were open at night
    ratio, rse = 1 + b / base, se / base
    draws = np.random.default_rng(SEED).normal(ratio, rse, N_SIM)
    return tab.drop(columns="sd"), dict(effect_orders=b, se=se, p_value=float(m.pvalues["closed_share"]), baseline_orders=base,
                                        demand_kept_pct=100 * ratio, ci_low_pct=100 * (ratio - 1.96 * rse),
                                        ci_high_pct=100 * (ratio + 1.96 * rse), customers=len(g)), draws


# ------------------------------------------------------------------ 3. speed
def speed(e: pd.DataFrame) -> tuple[pd.DataFrame, dict, np.ndarray]:
    """Night orders in the 28 days after a customer's FIRST night order, by how long that order took."""
    n = e[e.is_post_launch & e.is_night]
    first = n.groupby("customer_id").head(1)
    end = n.order_ts_ist.max()
    first = first[first.order_ts_ist <= end - pd.Timedelta(days=28)]
    j = n.merge(first[["customer_id", "order_ts_ist"]].rename(columns={"order_ts_ist": "t0"}), on="customer_id")
    later = j[(j.order_ts_ist > j.t0) & (j.order_ts_ist <= j.t0 + pd.Timedelta(days=28))].groupby("customer_id").size()
    f = first.assign(later=first.customer_id.map(later).fillna(0.0), week=(first.order_ts_ist - pd.Timestamp("2026-09-28")).dt.days // 7)
    f["band"] = pd.cut(f.delivered_minutes, [0, 8, 10, 12, 15, 18, 40], labels=["4-8", "9-10", "11-12", "13-15", "16-18", "19+"])
    tab = f.groupby("band", observed=True).agg(customers=("customer_id", "size"), later_night_orders=("later", "mean"),
                                               sd=("later", "std"), reordered_pct=("later", lambda s: 100 * (s > 0).mean())).reset_index()
    tab["se"] = tab.sd / np.sqrt(tab.customers)
    m = smf.ols("later ~ delivered_minutes + C(city) + C(week) + C(experiment_group)", f).fit(cov_type="HC1")
    lt = smf.ols("later ~ late + C(city) + C(week) + C(experiment_group)", f.assign(late=1 - f.on_time)).fit(cov_type="HC1")
    b, se, mean = float(m.params["delivered_minutes"]), float(m.bse["delivered_minutes"]), float(f.later.mean())
    draws = np.random.default_rng(SEED + 1).normal(b, se, N_SIM) / mean        # relative change per extra minute
    return tab.drop(columns="sd"), dict(
        customers=len(f), mean_later_orders=mean, per_minute_pct=100 * b / mean, per_minute_ci_pct=[100 * (b - 1.96 * se) / mean, 100 * (b + 1.96 * se) / mean],
        late_effect_pct=100 * float(lt.params["late"]) / mean,
        late_effect_ci_pct=[100 * (float(lt.params["late"]) + s * 1.96 * float(lt.bse["late"])) / mean for s in (-1, 1)],
        min_minutes=float(f.delivered_minutes.min()), max_minutes=float(f.delivered_minutes.max())), draws


def promise(e: pd.DataFrame) -> pd.DataFrame:
    """HYPOTHETICAL delivery time with fewer stores: travel time grows with 1/sqrt(stores) (square-root law)."""
    n = e[e.is_post_launch & e.is_night]
    rows = []
    for k in (4, 3, 2):
        for ts in TRAVEL_SHARES if k < 4 else (0.0,):
            mins = n.delivered_minutes * (1 - ts + ts * np.sqrt(4 / k))
            rows.append(dict(stores=k, travel_share=ts, mean_minutes=float(mins.mean()), extra_minutes=float(mins.mean() - n.delivered_minutes.mean()),
                             **{f"within_{m}_min_pct": 100 * float((mins <= m).mean()) for m in (15, 18, 20, 25)}))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 4. load and capacity
def store_hours(e: pd.DataFrame) -> pd.DataFrame:
    n = e[e.is_post_launch & e.is_night]
    h = n.groupby(["city", "store_id", "order_date", "hour_ist"]).agg(orders=("order_id", "size"), on_time=("on_time", "mean"),
                                                                     minutes=("delivered_minutes", "mean")).reset_index()
    return h


def load_curve(h: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    b = pd.cut(h.orders, BANDS, labels=["1-3", "4-6", "7-9", "10-12", "13-15", "16-18", "19+"])
    t = h.assign(band=b, ot=h.on_time * h.orders, mn=h.minutes * h.orders).groupby("band", observed=True).agg(
        store_hours=("orders", "size"), orders=("orders", "sum"), ot=("ot", "sum"), mn=("mn", "sum")).reset_index()
    t["on_time_pct"], t["avg_minutes"] = 100 * t.ot / t.orders, t.mn / t.orders
    t["se_pp"] = 100 * np.sqrt(t.on_time_pct / 100 * (1 - t.on_time_pct / 100) / t.orders)
    m = smf.wls("on_time ~ orders + C(hour_ist) + C(city)", h, weights=h.orders).fit(cov_type="HC1")
    s, se = 100 * float(m.params["orders"]), 100 * float(m.bse["orders"])
    return t.drop(columns=["ot", "mn"]), dict(on_time_pp_per_extra_order=s, ci=[s - 1.96 * se, s + 1.96 * se],
                                              max_store_hour=int(h.orders.max()), p99_store_hour=float(h.orders.quantile(.99)))


def capacity(e: pd.DataFrame, h: pd.DataFrame, boot: dict) -> pd.DataFrame:
    """Orders per store in the busiest hour (00:00) for each option. City-hour counts are the observed 56 nights, scaled to
    everyone paying INR 25 and spread at random over the open stores, which is how orders are routed today (test 1)."""
    rng = np.random.default_rng(SEED)
    peak = e[e.is_post_launch & e.is_night & (e.hour_ist == 0)].groupby(["city", "order_date"]).size()
    observed = e[e.is_post_launch & e.is_night].groupby("city").size()
    hi, p99 = h.orders.max(), h.orders.quantile(.99)
    rows = []
    for c in CITIES:
        u = boot[c]["point"]
        pay = float(u["orders"]) / observed[c]
        for k in (4, 3, 2):
            for keep in ((1.0,) if k == 4 else (0.9, 1.0)):
                lam = np.repeat(peak[c].to_numpy() * pay * keep / k, 200)
                x = rng.poisson(lam)                       # splitting a Poisson stream at random stays Poisson
                rows.append(dict(city=c, stores=k, demand_kept=keep, recommended=k == risk.PLAN[c], peak_hour_mean=float(x.mean()),
                                 peak_hour_p95=float(np.percentile(x, 95)), above_p99_pct=100 * float((x > p99).mean()),
                                 above_max_pct=100 * float((x > hi).mean()), observed_p99=float(p99), observed_max=int(hi)))
    return pd.DataFrame(rows)


def riders(e: pd.DataFrame) -> pd.DataFrame:
    n = e[e.is_post_launch & e.is_night]
    g = n.groupby(["city", "order_date"]).agg(orders=("order_id", "size"), riders=("rider_id", "nunique")).reset_index()
    p = n[n.hour_ist == 0].groupby(["city", "order_date"]).agg(orders=("order_id", "size"), minutes=("delivered_minutes", "mean"),
                                                                riders=("rider_id", "nunique")).reset_index()
    out = g.groupby("city").agg(orders_per_night=("orders", "mean"), riders_per_night=("riders", "mean")).reset_index()
    q = p.assign(busy=p.orders * 2 * p.minutes / 60).groupby("city").agg(peak_hour_orders=("orders", "mean"), peak_hour_riders=("riders", "mean"),
                                                                          riders_busy_round_trip=("busy", "mean")).reset_index()
    out = out.merge(q, on="city")
    out["orders_per_rider_night"] = out.orders_per_night / out.riders_per_night
    return out


# ------------------------------------------------------------------ what it adds up to
def implied_retention(clos: np.ndarray, slope: np.ndarray, prom: pd.DataFrame, boot: dict) -> pd.DataFrame:
    """Indicative only: store attachment x (extra minutes x sensitivity to minutes), each with its sampling error."""
    rows = []
    for c in [c for c in CITIES if risk.PLAN[c] < 4]:
        k = risk.PLAN[c]
        extra = float(prom[(prom.stores == k) & (prom.travel_share == 1.0)].extra_minutes.iloc[0])      # the slower bound
        keep = np.minimum(clos, 1.0) * np.minimum(1 + extra * slope, 1.0)                                 # never credit a gain
        bar = risk.break_even_retention(boot[c]["point"], k)
        rows.append(dict(city=c, stores=k, extra_minutes=extra, implied_kept_pct=100 * float(np.median(keep)),
                         lo95_pct=100 * float(np.percentile(keep, 2.5)), hi95_pct=100 * float(np.percentile(keep, 97.5)),
                         base_case_pct=100 * risk.BASE_RETENTION, needed_to_beat_closing_pct=100 * bar))
    return pd.DataFrame(rows)


def run(verbose=True) -> dict:
    e = _load()
    boot = {c: v for c, v in risk.bootstrap(risk.city_inputs(), n_boot=10).items()}       # only the point estimates are used
    ro = routing(e)
    cl, cs, cd = as_if_closure(e)
    sp, ss, sd = speed(e)
    pr = promise(e)
    h = store_hours(e)
    lc, ls = load_curve(h)
    cap, rd = capacity(e, h, boot), riders(e)
    imp = implied_retention(cd, sd, pr, boot)
    for name, df in [("port_routing", ro), ("port_as_if_closure", cl), ("port_speed", sp), ("port_promise", pr), ("port_load", lc),
                     ("port_capacity", cap), ("port_riders", rd), ("port_implied_retention", imp)]:
        df.to_csv(TABLES_DIR / f"{name}.csv", index=False)
    allc = ro[ro.city == "All cities"].set_index("period")
    s = dict(routing_night=allc.loc["Night"].to_dict(), routing_day=allc.loc["Day"].to_dict(), as_if_closure=cs, speed=ss, load=ls,
             base_retention=risk.BASE_RETENTION)
    (TABLES_DIR / "port_summary.json").write_text(json.dumps(s, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30)
        for d in (ro, cl, sp, pr, lc, cap, rd, imp):
            print(d.round(3).to_string(), "\n")
        print(json.dumps(s, indent=1, default=float))
    return s


if __name__ == "__main__":
    run()
