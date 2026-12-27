"""How far can the 4-week night forecast be trusted, what would change it, and can the stores carry it?

  1. Rolling test     every night from night 21 on is used as a forecast origin (the original backtest used 4), always
                      28 nights ahead or to the end of the data. The model never sees the future.
  2. Against simple   gain over "same as last week" and over "mean of the last 14 nights", with a moving-block bootstrap
                      interval, because errors on neighbouring origins are not independent.
  3. The total        interval for the 4-week TOTAL. Adding up daily intervals would be wrong: a level that is too high is too
                      high every night. Width from the total errors of the rolling test, never less than Poisson noise.
  4. Scenarios        the same four weeks under the plan. HYPOTHETICAL: uses the plan's demand assumptions.
  5. Capacity         busiest-hour load per store and riders needed, against the most a store has handled.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from src.config import CITIES, PROCESSED_DIR, TABLES_DIR
from src.decision import risk
from src.forecasting import forecast as F

SEED, FIRST_ORIGIN, BLOCK = 20261226, 21, 7
SIMPLE = {"seasonal_naive": "Same night last week", "mean_14": "Mean of the last 14 nights"}


def rolling(y: np.ndarray, models: list[str]) -> pd.DataFrame:
    rows = []
    for o in range(FIRST_ORIGIN, len(y) - 6):
        h = min(F.H, len(y) - o)
        for m in models:
            fc = F.MODELS[m](y[:o].copy(), h)
            rows.append(dict(origin=o, horizon=h, model=m, abs_error=float(np.abs(fc - y[o:o + h]).sum()), actual=float(y[o:o + h].sum()), forecast=float(fc.sum()),
                             total_error_pct=100 * float(fc.sum() / y[o:o + h].sum() - 1)))
    return pd.DataFrame(rows)


def compare(r: pd.DataFrame, chosen: str, series: str) -> list[dict]:
    """WAPE gain of the chosen model over each simple rule; interval from a circular moving-block bootstrap over origins."""
    piv, act = r.pivot(index="origin", columns="model", values="abs_error"), r.groupby("origin").actual.first()
    rng, n = np.random.default_rng(SEED), len(piv)
    idx = (rng.integers(0, n, (4000, int(np.ceil(n / BLOCK))))[:, :, None] + np.arange(BLOCK)).reshape(4000, -1)[:, :n] % n
    a, out = act.to_numpy(), []
    for m, label in SIMPLE.items():
        d = (piv[m] - piv[chosen]).to_numpy()
        b = 100 * d[idx].sum(1) / a[idx].sum(1)
        lo, hi = np.percentile(b, [2.5, 97.5])
        out.append(dict(series=series, chosen=chosen, simple_rule=label, origins=n, wape_chosen_pct=100 * piv[chosen].sum() / a.sum(),
                        wape_simple_pct=100 * piv[m].sum() / a.sum(), gain_pp=100 * d.sum() / a.sum(), gain_lo95=float(lo), gain_hi95=float(hi),
                        better_in_pct_of_origins=100 * float((d > 0).mean()), clearly_better=bool(lo > 0)))
    return out


def totals(r: pd.DataFrame, chosen: str, y: np.ndarray, series: str) -> dict:
    d = r[(r.model == chosen) & (r.horizon >= 14)]                       # long horizons only: the 4-week total is a long horizon
    rmse = float(np.sqrt((d.total_error_pct ** 2).mean()))
    point = float(F.MODELS[chosen](y.copy(), F.H).sum())
    sd = max(rmse / 100 * point, np.sqrt(point))
    return dict(series=series, model=chosen, forecast_28d=point, lo80=point - 1.2816 * sd, hi80=point + 1.2816 * sd, lo95=point - 1.96 * sd, hi95=point + 1.96 * sd,
                error_pct=100 * sd / point, bias_pct=float(d.total_error_pct.mean()), origins_used=len(d), last_28d=float(y[-28:].sum()),
                inside_80_pct=100 * float((d.total_error_pct.abs() <= 1.2816 * 100 * sd / point).mean()), inside_95_pct=100 * float((d.total_error_pct.abs() <= 1.96 * 100 * sd / point).mean()))


def scenarios(tot: pd.DataFrame, boot: dict, late_lift: float) -> pd.DataFrame:
    """The same 28 nights under today's set-up, everyone paying, and the plan. The fee effect uses the lift of the last two
    weeks, because the launch spike is over by the time the plan starts."""
    t = tot.set_index("series")
    share_free = float((pd.read_parquet(PROCESSED_DIR / "dim_experiment_assignment.parquet").experiment_group == "free_delivery").mean())
    pay = 1 / (1 + share_free * late_lift)
    rows = []
    for name, keep, k in [("Nothing changes", None, None), ("Everyone pays INR 25, 4 stores per city", 1.0, {c: 4 for c in CITIES}),
                          ("Plan, 80% of demand follows", .8, risk.PLAN), ("Plan, 90% follows (base case)", .9, risk.PLAN), ("Plan, all demand follows", 1.0, risk.PLAN)]:
        o, cm = {}, 0.0
        for c in CITIES:
            f = float(t.loc[c, "forecast_28d"])
            u = boot[c]["point"]
            o[c] = f if keep is None else f * pay * (keep if k[c] < 4 else 1.0)
            unit = u["goods"] - u["rider"] - 7.0 + (25.0 if keep is not None else 25.0 * (1 - share_free * (1 + late_lift) / (1 + share_free * late_lift)))
            cm += o[c] * unit - (k[c] if k else 4) * 28 * 2300.0
        rows.append(dict(scenario=name, kind="FORECAST" if keep is None else "HYPOTHETICAL", orders_28d=sum(o.values()), cm_28d=cm, **{f"orders_{c}": o[c] for c in CITIES}))
    return pd.DataFrame(rows)


def capacity_plan(tot: pd.DataFrame, boot: dict, late_lift: float) -> pd.DataFrame:
    """Busiest hour (00:00) of a planned night. Orders are spread at random over open stores, as today. Riders: orders x round
    trip; the way back is assumed as long as the way out, and trips lengthen with 1/sqrt(stores) (upper bound)."""
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet", columns=["city", "is_post_launch", "is_night", "hour_ist", "order_date", "delivered_minutes", "store_id", "rider_id"])
    n = e[e.is_post_launch & e.is_night]
    top = int(n.groupby(["store_id", "order_date", "hour_ist"]).size().max())
    rng = np.random.default_rng(SEED)
    s = scenarios(tot, boot, late_lift).set_index("scenario")
    rows = []
    for c in CITIES:
        d = n[n.city == c]
        share = float((d.hour_ist == 0).mean())
        spread = d[d.hour_ist == 0].groupby("order_date").size()
        phi = max(1.0, float(spread.var() / spread.mean()))
        per = d.groupby("order_date").rider_id.nunique().mean()
        for name, k in [("Nothing changes", 4), ("Plan, 90% follows (base case)", risk.PLAN[c]), ("Plan, all demand follows", risk.PLAN[c])]:
            lam = float(s.loc[name, f"orders_{c}"]) / 28 * share
            night = np.maximum(rng.normal(lam, np.sqrt(phi * lam), 40_000), 0)
            x = rng.poisson(night / k)
            trip = 2 * float(d.delivered_minutes.mean()) * np.sqrt(4 / k)
            p95 = float(np.percentile(night, 95))
            rows.append(dict(city=c, scenario=name, stores=k, peak_hour_orders=lam, peak_per_store=lam / k, peak_per_store_p95=float(np.percentile(x, 95)),
                             most_handled_so_far=top, nights_above_record_pct=100 * float((x > top).mean()), round_trip_minutes=trip,
                             riders_needed_average=lam * trip / 60, riders_needed_p95=p95 * trip / 60, riders_active_per_night_now=float(per)))
    return pd.DataFrame(rows)


def run(verbose=True) -> dict:
    s = F.series()
    chosen = {k: v["best_model"] for k, v in json.loads((TABLES_DIR / "forecast_summary.json").read_text()).items() if isinstance(v, dict) and "best_model" in v}
    comp, tot = [], []
    for col in s.columns:
        y = s[col].to_numpy(float)
        r = rolling(y, sorted({chosen[col], *SIMPLE}))
        comp += compare(r, chosen[col], col)
        tot.append(totals(r, chosen[col], y, col))
    comp, tot = pd.DataFrame(comp), pd.DataFrame(tot)
    lift = json.loads((TABLES_DIR / "experiment_summary.json").read_text())["novelty_early_vs_late"]["lift_weeks_15_16_pct"] / 100
    boot = risk.bootstrap(risk.city_inputs(), n_boot=10)
    sc, cap = scenarios(tot, boot, lift), capacity_plan(tot, boot, lift)
    for name, d in [("fcval_vs_simple", comp), ("fcval_totals", tot), ("fcval_scenarios", sc), ("fcval_capacity", cap)]:
        d.to_csv(TABLES_DIR / f"{name}.csv", index=False)
    out = dict(total=tot.set_index("series").loc["Total"].to_dict(), clearly_better_than_last_week=int(comp[comp.simple_rule == SIMPLE["seasonal_naive"]].clearly_better.sum()),
               clearly_better_than_mean14=int(comp[comp.simple_rule == SIMPLE["mean_14"]].clearly_better.sum()), series=len(tot))
    (TABLES_DIR / "fcval_summary.json").write_text(json.dumps(out, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
        for d in (comp, tot, sc, cap):
            print(d.round(2).to_string(), "\n")
    return out


if __name__ == "__main__":
    run()
