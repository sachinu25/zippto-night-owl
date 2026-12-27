"""Bonus B - 4-week (28-day) night-demand forecast, total and by city.

Series: daily cleaned delivered night orders (00:00-04:00 IST), 56 nights since launch
(28 Sep - 22 Nov 2026). Forecast horizon: 23 Nov - 20 Dec 2026.

Candidate models (all simple and explainable; every model only sees its training window):
  naive           last observed value
  seasonal_naive  value from the same weekday last week
  moving_avg_7    mean of the last 7 nights (flat)
  mean_14         mean of the last 14 nights (flat)
  ses             simple exponential smoothing, alpha chosen by in-sample one-step SSE
  linear_trend    OLS level + slope over the training window (extrapolates the decline)
  novelty_decay   y = plateau + amp * exp(-t / tau): launch/novelty spike decaying to a plateau
                  (structural model motivated by the experiment's fading lift)
  holt_winters    additive Holt-Winters, level + weekly (7-day) seasonality; smoothing parameters
                  chosen by one-step SSE on the training window only

Backtesting: rolling origin at nights 28, 35, 42 and 49, forecasting up to 28 nights ahead
(truncated at the end of data). Metrics pooled over all origin-horizon pairs: MAE, RMSE, WAPE and
bias (sum of errors / sum of actuals; positive = over-forecast). Interval coverage is checked
honestly: the interval width for one origin uses only the errors from the OTHER origins.
Hourly: night hours 00-03 per day, forecast top-down (daily forecast x hour shares of the last
28 training nights), backtested against an hourly seasonal-naive baseline.
Prediction intervals: point +/- z * RMSE of the chosen model's backtest errors (80% and 95%),
never narrower than the Poisson noise sqrt(point).
Assumptions: the 50/50 free-delivery experiment, the 16 night stores and the fee policy stay
unchanged; no festival/seasonal effects (none can be estimated from 8 weeks of history).
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit

from src.config import PROCESSED_DIR, TABLES_DIR

H = 28
ORIGINS = [28, 35, 42, 49]


# ------------------------------------------------------------------ models
def f_naive(y, h):
    return np.repeat(y[-1], h)


def f_seasonal_naive(y, h):
    last_week = y[-7:]
    return np.array([last_week[i % 7] for i in range(h)], dtype=float)


def f_mean14(y, h):
    return np.repeat(y[-14:].mean(), h)


def f_ses(y, h):
    best = None
    for a in np.linspace(0.05, 0.95, 19):
        lvl, sse = y[0], 0.0
        for v in y[1:]:
            sse += (v - lvl) ** 2
            lvl = a * v + (1 - a) * lvl
        if best is None or sse < best:
            best, best_lvl = sse, lvl
    return np.repeat(best_lvl, h)


def f_linear(y, h):
    t = np.arange(len(y))
    b, a = np.polyfit(t, y, 1)
    return a + b * np.arange(len(y), len(y) + h)


def _decay(t, plateau, amp, tau):
    return plateau + amp * np.exp(-t / tau)


def f_novelty(y, h):
    t = np.arange(len(y), dtype=float)
    try:
        p, _ = curve_fit(_decay, t, y, p0=[y[-14:].mean(), max(y[:7].mean() - y[-14:].mean(), 1.0), 7.0],
                         bounds=([0, 0, 1], [np.inf, np.inf, 60]), maxfev=20000)
        return _decay(np.arange(len(y), len(y) + h, dtype=float), *p)
    except Exception:
        return f_mean14(y, h)


def f_ma7(y, h):
    return np.repeat(y[-7:].mean(), h)


def _hw_fit(y, a, g, m=7):
    lvl = y[:m].mean()
    seas = list(y[:m] - lvl)
    sse = 0.0
    for t in range(m, len(y)):
        s = seas[t - m]
        sse += (y[t] - (lvl + s)) ** 2
        new_lvl = a * (y[t] - s) + (1 - a) * lvl
        seas.append(g * (y[t] - new_lvl) + (1 - g) * s)
        lvl = new_lvl
    return sse, lvl, seas


def f_holt_winters(y, h, m=7):
    if len(y) < 2 * m:
        return f_seasonal_naive(y, h)
    best = None
    for a in (0.05, 0.1, 0.2, 0.3, 0.5):
        for g in (0.0, 0.05, 0.1, 0.2, 0.3):
            sse, lvl, seas = _hw_fit(y, a, g, m)
            if best is None or sse < best[0]:
                best = (sse, lvl, seas)
    _, lvl, seas = best
    n = len(y)
    return np.array([lvl + seas[n - m + (k % m)] for k in range(h)], dtype=float)


MODELS = {"naive": f_naive, "seasonal_naive": f_seasonal_naive, "moving_avg_7": f_ma7, "mean_14": f_mean14,
          "ses": f_ses, "linear_trend": f_linear, "novelty_decay": f_novelty, "holt_winters": f_holt_winters}
BASELINE = "seasonal_naive"


# ------------------------------------------------------------------ backtest
def backtest(y: np.ndarray, model) -> pd.DataFrame:
    rows = []
    for o in ORIGINS:
        if o >= len(y):
            continue
        h = min(H, len(y) - o)
        fc = model(y[:o].copy(), h)          # model sees ONLY the training window
        for k in range(h):
            rows.append(dict(origin=o, horizon=k + 1, actual=y[o + k], forecast=fc[k]))
    return pd.DataFrame(rows)


def scores(bt: pd.DataFrame) -> dict:
    e = bt.forecast - bt.actual
    return dict(MAE=float(e.abs().mean()), RMSE=float(np.sqrt((e ** 2).mean())),
                WAPE=float(e.abs().sum() / bt.actual.abs().sum()), bias_pct=float(100 * e.sum() / bt.actual.sum()),
                n=len(bt))


def interval_coverage(bt: pd.DataFrame) -> dict:
    """Empirical coverage of the 80%/95% intervals, each origin judged with the RMSE of the other origins."""
    hit80 = hit95 = n = 0
    for o in bt.origin.unique():
        other = bt[bt.origin != o]
        rmse = np.sqrt(((other.forecast - other.actual) ** 2).mean())
        cur = bt[bt.origin == o]
        sd = np.maximum(rmse, np.sqrt(np.maximum(cur.forecast, 1)))
        err = (cur.actual - cur.forecast).abs()
        hit80 += int((err <= 1.2816 * sd).sum()); hit95 += int((err <= 1.96 * sd).sum()); n += len(cur)
    return dict(coverage80=hit80 / n, coverage95=hit95 / n, n=n)


def hourly_series() -> pd.DataFrame:
    econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    n = econ[econ.is_post_launch & econ.is_night]
    s = n.groupby(["order_date", "hour_ist"]).size().unstack().reindex(columns=range(4)).fillna(0)
    return s.reindex(pd.date_range("2026-09-28", "2026-11-22", freq="D")).fillna(0)


def hourly(daily_model, verbose=False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Top-down hourly forecast and its backtest vs an hourly seasonal-naive baseline."""
    hs = hourly_series()
    Y = hs.to_numpy(float)                     # days x 4 hours
    tot = Y.sum(axis=1)
    rows = []
    for o in ORIGINS:
        h = min(H, len(tot) - o)
        share = Y[o - 28:o].sum(axis=0) / Y[o - 28:o].sum()     # training window only
        daily = MODELS[daily_model](tot[:o].copy(), h)
        for k in range(h):
            for hr in range(4):
                rows.append(dict(origin=o, horizon=k + 1, hour=hr, actual=Y[o + k, hr],
                                 top_down=daily[k] * share[hr], seasonal_naive=Y[o + k - 7, hr]))
    bt = pd.DataFrame(rows)
    met = []
    for m in ["top_down", "seasonal_naive"]:
        e = bt[m] - bt.actual
        met.append(dict(model=m if m == "seasonal_naive" else f"top_down({daily_model})",
                        MAE=float(e.abs().mean()), RMSE=float(np.sqrt((e ** 2).mean())),
                        WAPE=float(e.abs().sum() / bt.actual.sum()), bias_pct=float(100 * e.sum() / bt.actual.sum()),
                        n=len(bt)))
    share = Y[-28:].sum(axis=0) / Y[-28:].sum()
    daily = MODELS[daily_model](tot.copy(), H)
    resid_sd = np.sqrt(((bt.top_down - bt.actual) ** 2).groupby(bt.hour).mean())
    future = pd.date_range(hs.index[-1] + pd.Timedelta(days=1), periods=H, freq="D")
    fc = []
    for d, p in zip(future, daily):
        for hr in range(4):
            pt = p * share[hr]
            sd = max(resid_sd[hr], np.sqrt(max(pt, 1)))
            fc.append(dict(date=d, hour=hr, forecast=pt, lo80=max(0, pt - 1.2816 * sd), hi80=pt + 1.2816 * sd,
                           lo95=max(0, pt - 1.96 * sd), hi95=pt + 1.96 * sd, label="FORECAST"))
    return pd.DataFrame(fc), pd.DataFrame(met)


def series() -> pd.DataFrame:
    econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    n = econ[econ.is_post_launch & econ.is_night]
    s = n.groupby(["order_date", "city"]).size().unstack().fillna(0)
    s["Total"] = s.sum(axis=1)
    idx = pd.date_range("2026-09-28", "2026-11-22", freq="D")
    return s.reindex(idx).fillna(0)


def run(verbose=True):
    s = series()
    future = pd.date_range(s.index[-1] + pd.Timedelta(days=1), periods=H, freq="D")
    bt_rows, fc_rows, choice = [], [], {}
    for col in s.columns:
        y = s[col].to_numpy(dtype=float)
        sc = {}
        for name, m in MODELS.items():
            bt = backtest(y, m)
            sc[name] = scores(bt)
            bt_rows.append(bt.assign(series=col, model=name))
        best = min(sc, key=lambda k: sc[k]["WAPE"])
        sc[best]["interval_coverage"] = interval_coverage(backtest(y, MODELS[best]))
        rmse = sc[best]["RMSE"]
        point = MODELS[best](y, H)
        sd = np.maximum(rmse, np.sqrt(np.maximum(point, 1)))
        for d, p, sdi in zip(future, point, sd):
            fc_rows.append(dict(date=d, series=col, model=best, forecast=p,
                                lo80=max(0.0, p - 1.2816 * sdi), hi80=p + 1.2816 * sdi,
                                lo95=max(0.0, p - 1.96 * sdi), hi95=p + 1.96 * sdi, label="FORECAST"))
        choice[col] = dict(best_model=best, scores=sc,
                           improvement_vs_baseline_wape_pp=100 * (sc[BASELINE]["WAPE"] - sc[best]["WAPE"]),
                           forecast_28d_total=float(point.sum()),
                           history_last_28d_total=float(y[-28:].sum()))
    fc = pd.DataFrame(fc_rows)
    bt_all = pd.concat(bt_rows, ignore_index=True)
    # coherence: sum of city forecasts vs total forecast
    city_sum = fc[fc.series != "Total"].groupby("date").forecast.sum()
    tot = fc[fc.series == "Total"].set_index("date").forecast
    choice["coherence_gap_pct"] = float(100 * (city_sum.sum() - tot.sum()) / tot.sum())
    hist = s.reset_index().rename(columns={"index": "date"}).melt(id_vars="date", var_name="series", value_name="actual")
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    fc.to_csv(TABLES_DIR / "forecast_28d.csv", index=False)
    hist.to_csv(TABLES_DIR / "forecast_history.csv", index=False)
    bt_all.to_csv(TABLES_DIR / "forecast_backtest.csv", index=False)
    metr = pd.DataFrame([dict(series=k, model=m, **{kk: vv for kk, vv in v.items() if kk != "interval_coverage"})
                         for k, d in choice.items() if isinstance(d, dict) for m, v in d["scores"].items()])
    fh, mh = hourly(choice["Total"]["best_model"])
    fh.to_csv(TABLES_DIR / "forecast_hourly_28d.csv", index=False)
    mh.to_csv(TABLES_DIR / "forecast_hourly_metrics.csv", index=False)
    choice["hourly"] = dict(metrics=mh.to_dict("records"))
    metr.to_csv(TABLES_DIR / "forecast_metrics.csv", index=False)
    (TABLES_DIR / "forecast_summary.json").write_text(json.dumps(choice, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 200)
        print(metr.pivot_table(index="model", columns="series", values="WAPE").round(4))
        for k, v in choice.items():
            if isinstance(v, dict) and "best_model" in v:
                print(k, v["best_model"], round(v["forecast_28d_total"]), round(v["history_last_28d_total"]),
                      round(v["improvement_vs_baseline_wape_pp"], 2))
        print("coherence gap %", choice["coherence_gap_pct"])
    return choice


if __name__ == "__main__":
    run()
