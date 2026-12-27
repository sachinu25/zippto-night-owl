"""Weekly night-shift monitor: what moved, is it more than noise, and when to stop a store closure.

  monitor_weekly      four measures per city and week since launch, each with 3-sigma control limits built from the city's own
                      average and the noise expected at that volume (orders: Poisson with the observed night-to-night spread;
                      percentages: binomial). Outside the limits = "signal", otherwise "normal variation".
  monitor_status      latest week per city and measure, its trend over the 8 weeks, and the action threshold.
  monitor_tripwires   for the cities that lose stores: cumulative night orders per week after the change. Below the line, stop.
                      Same rule as in risk.pilot_design: looks after weeks 2-7 allow for noise, week 8 decides.

Weeks 9-16 are OBSERVED. Trip-wires are HYPOTHETICAL: they assume everyone pays INR 25 and demand stays otherwise stable.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from src.config import CITIES, PROCESSED_DIR, TABLES_DIR
from src.decision import risk

MEASURES = {"orders_per_store_night": ("Orders per store-night", "low", None), "on_time_pct": ("On time, %", "low", 75.0),
            "refund_orders_pct": ("Orders refunded, %", "high", 8.0), "cm_per_order": ("Margin per night order, INR", "low", 0.0)}


def weekly(e: pd.DataFrame, sn: pd.DataFrame) -> pd.DataFrame:
    n = e[e.is_post_launch & e.is_night]
    rows = []
    for c in CITIES:
        d, s = n[n.city == c], sn[sn.city == c]
        g = d.groupby("week_num").agg(orders=("order_id", "size"), on_time=("on_time", "mean"), ref=("is_refunded", "mean"), vcm=("variable_cm", "sum"), sd=("variable_cm", "std"))
        k = s.groupby("week_num").size()                                        # store-nights that week
        daily = d.groupby(["week_num", "order_date"]).size()
        phi = max(1.0, float((daily.groupby("week_num").var() / daily.groupby("week_num").mean()).mean()))
        store = 2300.0 * k
        o, p, r = float(g.orders.sum() / k.sum()), float(d.on_time.mean()), float(d.is_refunded.mean())
        cm = float((g.vcm.sum() - store.sum()) / g.orders.sum())
        for w in g.index:
            m = g.orders[w]
            for key, value, centre, sigma in [
                ("orders_per_store_night", m / k[w], o, np.sqrt(phi * o / k[w])), ("on_time_pct", 100 * g.on_time[w], 100 * p, 100 * np.sqrt(p * (1 - p) / m)),
                ("refund_orders_pct", 100 * g.ref[w], 100 * r, 100 * np.sqrt(r * (1 - r) / m)),
                # noise in margin per order: basket noise plus the fixed cost spread over a noisy number of orders
                ("cm_per_order", (g.vcm[w] - store[w]) / m, cm, np.sqrt(g.sd[w] ** 2 / m + (store[w] / m) ** 2 * phi / m))]:
                rows.append(dict(city=c, week_num=int(w), measure=key, label=MEASURES[key][0], value=float(value), centre=centre, lower=max(0.0, centre - 3 * sigma) if key != "cm_per_order" else centre - 3 * sigma,
                                 upper=centre + 3 * sigma, orders=int(m)))
    t = pd.DataFrame(rows)
    t["status"] = np.where((t.value > t.upper) | (t.value < t.lower), "signal", "normal variation")
    return t


def status(t: pd.DataFrame, be: dict) -> pd.DataFrame:
    rows = []
    for (c, key), d in t.groupby(["city", "measure"], sort=False):
        d = d.sort_values("week_num")
        label, bad, line = MEASURES[key]
        line = be[c] if key == "orders_per_store_night" else line
        last = d.iloc[-1]
        after = d[d.week_num >= 11]                                             # the launch fortnight would dominate any trend
        sl = stats.linregress(after.week_num, after.value)
        breach = last.value < line if bad == "low" else last.value > line
        rows.append(dict(city=c, measure=key, label=label, latest_week=int(last.week_num), latest=last.value, average=last.centre, lower=last.lower, upper=last.upper,
                         action_line=line, breached=bool(breach), signal=last.status == "signal", trend_per_week=float(sl.slope), trend_p=float(sl.pvalue),
                         status="Action" if breach else "Watch" if last.status == "signal" or (sl.pvalue < .01 and (sl.slope < 0) == (bad == "low")) else "OK"))
    return pd.DataFrame(rows)


def tripwires(boot: dict, inp: dict) -> pd.DataFrame:
    rows = []
    for c in [c for c in CITIES if risk.PLAN[c] < risk.STORES_NOW]:
        u, d = boot[c]["point"], inp[c]
        lam, phi, be = float(u["orders"]) / risk.WEEKS, d["dispersion"], risk.break_even_retention(u, risk.PLAN[c])
        base_var = phi / d["control_orders"]
        for w in range(1, risk.WEEKS + 1):
            full = lam * w
            noise = 1.96 * np.sqrt(phi * be * full + (be * full) ** 2 * base_var)
            stop = np.nan if w == 1 else be * full - (0 if w == risk.WEEKS else noise)
            rows.append(dict(city=c, stores=risk.PLAN[c], week=w, orders_if_all_follow=full, orders_if_90_follow=risk.BASE_RETENTION * full, break_even_orders=be * full,
                             stop_below=stop, stop_below_share_pct=100 * stop / full, break_even_share_pct=100 * be))
    return pd.DataFrame(rows)


def run(verbose=True) -> dict:
    e, sn = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet"), pd.read_parquet(PROCESSED_DIR / "store_nights.parquet")
    inp = risk.city_inputs(e)
    boot = risk.bootstrap(inp, n_boot=10)                                       # point estimates only
    be = pd.read_csv(TABLES_DIR / "city_recommendations.csv").set_index("city").paid_break_even_orders.to_dict()     # the one definition: margin of paying customers
    t = weekly(e, sn)
    s, w = status(t, be), tripwires(boot, inp)
    for name, d in [("monitor_weekly", t), ("monitor_status", s), ("monitor_tripwires", w)]:
        d.to_csv(TABLES_DIR / f"{name}.csv", index=False)
    if verbose:
        pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30)
        print(t[t.status == "signal"].round(2).to_string(), "\n\n", s.round(3).to_string(), "\n\n", w.round(1).to_string())
    return dict(signals=int((t.status == "signal").sum()), action=int((s.status == "Action").sum()))


if __name__ == "__main__":
    run()
