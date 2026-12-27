"""Churn: who stops ordering, can we see it coming, and is "churn" even the right word here?

  1. Out-of-time test   train on customers at the end of week 8 (outcome: weeks 9-12), judge on the end of week 12
                        (outcome: weeks 13-16). No random split, so nothing from the future leaks into training.
  2. Benchmarks         the full model (12 behaviours) against order count alone and against recency alone.
  3. No-churn test      if customers never churned and simply ordered at their own steady rate (gamma-Poisson), how many
                        would be silent for 4 weeks by chance? Compare with what happened, before the launch and after it.
  4. Drivers            standardised odds ratios. Associations, not causes.

Outcome: an active customer (1+ delivered order in the last 8 weeks) places no order in the next 4 weeks.
statsmodels only; AUC and calibration are computed here, so no extra dependency is needed.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import optimize, special, stats
from statsmodels.genmod import families

from src.config import PROCESSED_DIR, TABLES_DIR

START = pd.Timestamp("2026-08-03")
LOOKBACK, AHEAD, TRAIN_END, TEST_END = 8, 4, 8, 12
FEATURES = {"log_orders": "Orders in the last 8 weeks (log)", "recency_weeks": "Weeks since the last order", "trend": "Share of orders in the last 4 weeks",
            "aov": "Average basket", "tenure_months": "Months since sign-up", "discount_share": "Share of orders with a discount",
            "late_share": "Share of orders delivered late", "refund_share": "Share of orders refunded", "avg_minutes": "Average delivery minutes",
            "evening_share": "Share of orders 18:00-23:00", "weekend_share": "Share of orders at weekends", "stores": "Different stores used"}


def frame(e: pd.DataFrame, end: int) -> pd.DataFrame:
    w = e[e.week_num.between(end - LOOKBACK + 1, end)]
    t = START + pd.Timedelta(weeks=end)
    f = w.groupby("customer_id").agg(city=("city", "first"), orders=("order_id", "size"), last=("order_ts_ist", "max"), aov=("gmv", "mean"),
                                     signup=("signup_date", "first"), discount_share=("disc", "mean"), late_share=("late", "mean"),
                                     refund_share=("is_refunded", "mean"), avg_minutes=("delivered_minutes", "mean"), evening_share=("evening", "mean"),
                                     weekend_share=("weekend", "mean"), stores=("store_id", "nunique"), trend=("recent", "mean"))
    f["log_orders"], f["recency_weeks"] = np.log(f.orders), (t - f["last"]).dt.total_seconds() / 604800
    f["tenure_months"] = (t - f.signup).dt.days / 30.4
    nxt = e[e.week_num.between(end + 1, end + AHEAD)].groupby("customer_id").size()
    f["silent"] = (f.index.map(nxt).fillna(0).to_numpy() == 0).astype(int)
    return f.drop(columns=["last", "signup"])


def _prep(e: pd.DataFrame, end: int) -> pd.DataFrame:
    e = e.assign(disc=(e.discount > 0).astype(float), late=1.0 - e.on_time.astype(float), is_refunded=e.is_refunded.astype(float),
                 evening=e.hour_ist.between(18, 23).astype(float), weekend=(e.order_date.dt.day_of_week >= 5).astype(float),
                 recent=(e.week_num > end - 4).astype(float))
    return frame(e, end)


def auc(y: np.ndarray, p: np.ndarray) -> float:
    r = stats.rankdata(p)
    n1 = y.sum(); n0 = len(y) - n1
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def auc_ci(y, p, n=300, seed=20261226):
    rng = np.random.default_rng(seed)
    v = [auc(y[i], p[i]) for i in (rng.integers(0, len(y), len(y)) for _ in range(n))]
    return [float(x) for x in np.percentile(v, [2.5, 97.5])]


def fit_models(tr: pd.DataFrame, te: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    mu, sd = tr[list(FEATURES)].mean(), tr[list(FEATURES)].std()
    z = lambda d: pd.concat([(d[list(FEATURES)] - mu) / sd, d[["city", "silent"]]], axis=1)
    ztr, zte, y = z(tr), z(te), te.silent.to_numpy()
    specs = {"Everything we know (12 behaviours + city)": " + ".join(FEATURES) + " + C(city)", "Order count only": "log_orders",
             "Recency only": "recency_weeks", "Service quality only (late, refund, minutes)": "late_share + refund_share + avg_minutes"}
    rows, full = [], None
    for name, rhs in specs.items():
        m = smf.glm("silent ~ " + rhs, ztr, family=families.Binomial()).fit()
        p = m.predict(zte).to_numpy()
        lo, hi = auc_ci(y, p)
        rows.append(dict(model=name, auc=auc(y, p), auc_lo95=lo, auc_hi95=hi, brier=float(((p - y) ** 2).mean()),
                         log_loss=float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()), predicted_silent_pct=100 * float(p.mean()),
                         actual_silent_pct=100 * float(y.mean())))
        if full is None:
            full, best = m, p
    d = pd.DataFrame(dict(feature=list(FEATURES), label=list(FEATURES.values()), odds_ratio=[float(np.exp(full.params[k])) for k in FEATURES],
                          lo95=[float(np.exp(full.conf_int().loc[k, 0])) for k in FEATURES], hi95=[float(np.exp(full.conf_int().loc[k, 1])) for k in FEATURES],
                          p_value=[float(full.pvalues[k]) for k in FEATURES]))
    d["effect_size"] = np.log(d.odds_ratio).abs()
    return pd.DataFrame(rows), d.sort_values("effect_size", ascending=False), best


def memoryless(e: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """How many customers would go silent for 4 weeks if nobody ever churned?

    Gamma-Poisson with no churn, fitted on 4-week order counts only (zero-truncated likelihood), then used to predict silence
    in the following 4 weeks. The clean test is weeks 1-4 to 5-8: before the night launch, when total demand was flat."""
    signup = e.groupby("customer_id").signup_date.first()
    counts = e.pivot_table(index="customer_id", columns="week_num", values="order_id", aggfunc="size").fillna(0)
    rows, detail, first = [], [], None
    for label, a in [("Before the night launch (weeks 1-4, then 5-8)", 1), ("After the launch (weeks 9-12, then 13-16)", 9)]:
        d = counts[signup.reindex(counts.index) <= START + pd.Timedelta(weeks=a - 1)]
        x, silent = d.loc[:, a:a + 3].sum(axis=1), d.loc[:, a + 4:a + 7].sum(axis=1) == 0
        silent, x = silent[x > 0], x[x > 0]
        k, c = np.unique(x, return_counts=True)

        def nll(t):
            r, b = np.exp(t)
            lp = special.gammaln(r + k) - special.gammaln(r) - special.gammaln(k + 1) + r * np.log(b / (b + 4)) + k * np.log(4 / (b + 4))
            return -float((c * (lp - np.log1p(-(b / (b + 4)) ** r))).sum())
        r, b = np.exp(optimize.minimize(nll, [1.0, 1.0], method="Nelder-Mead", options=dict(maxiter=4000)).x)
        p = ((b + 4) / (b + 8)) ** (r + x)
        se = 100 * float(np.sqrt((p * (1 - p)).sum()) / len(p))
        exp_, act = 100 * float(p.mean()), 100 * float(silent.mean())
        rows.append(dict(window=label, customers=len(x), expected_silent_pct=exp_, actual_silent_pct=act, excess_pp=act - exp_,
                         excess_lo95=act - exp_ - 1.96 * se, excess_hi95=act - exp_ + 1.96 * se, share_explained_by_chance_pct=min(100.0, 100 * exp_ / act)))
        if first is None:
            first = rows[0]
            g = pd.DataFrame(dict(x=x, p=p, s=silent)).assign(bucket=lambda t: np.where(t.x >= 7, "7+", t.x.astype(int).astype(str))).groupby("bucket")
            detail = g.agg(customers=("s", "size"), expected_silent_pct=("p", lambda v: 100 * v.mean()), actual_silent_pct=("s", lambda v: 100 * v.mean())).reset_index()
            detail["se_pp"] = 100 * np.sqrt(detail.expected_silent_pct / 100 * (1 - detail.expected_silent_pct / 100) / detail.customers)
            detail = detail.rename(columns={"bucket": "orders_in_4_weeks"})
    return pd.DataFrame(rows), detail, first


def run(verbose=True) -> dict:
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet", columns=["order_id", "customer_id", "city", "store_id", "order_ts_ist", "order_date", "hour_ist",
                        "week_num", "gmv", "discount", "on_time", "is_refunded", "delivered_minutes", "signup_date"])
    tr, te = _prep(e, TRAIN_END), _prep(e, TEST_END)
    models, drivers, p = fit_models(tr, te)
    win, mem, ms = memoryless(e)
    q = pd.qcut(pd.Series(p).rank(method="first"), 10, labels=range(1, 11))
    dec = pd.DataFrame(dict(decile=q.to_numpy(), p=p, y=te.silent.to_numpy(), orders=te.orders.to_numpy())).groupby("decile", observed=True).agg(
        customers=("y", "size"), predicted_pct=("p", lambda s: 100 * s.mean()), actual_pct=("y", lambda s: 100 * s.mean()), avg_orders_8wk=("orders", "mean")).reset_index()
    for name, d in [("churn_models", models), ("churn_drivers", drivers), ("churn_memoryless", mem), ("churn_windows", win), ("churn_deciles", dec)]:
        d.to_csv(TABLES_DIR / f"{name}.csv", index=False)
    top = dec.iloc[-1]
    s = dict(train_customers=len(tr), test_customers=len(te), silent_pct=100 * float(te.silent.mean()), memoryless=ms,
             auc_full=float(models.auc.iloc[0]), auc_count_only=float(models.auc.iloc[1]), auc_service=float(models.auc.iloc[3]), top_decile_actual_pct=float(top.actual_pct),
             significant_drivers=drivers[drivers.p_value < 0.05 / len(FEATURES)].label.tolist())
    (TABLES_DIR / "churn_summary.json").write_text(json.dumps(s, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30)
        for d in (models, drivers, win, mem, dec):
            print(d.round(4).to_string(), "\n")
        print(json.dumps(s, indent=1, default=float))
    return s


if __name__ == "__main__":
    run()
