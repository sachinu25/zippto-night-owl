"""Advanced experiment science on top of the primary readout (src/experiments/analysis.py).

Adds:
  1. Heterogeneous treatment effects (HTE) by city, tenure cohort and pre-launch activity
     (existing vs new-to-Zippto customers), with Cochran's Q heterogeneity test and Holm correction.
     EXPLORATORY: subgroups were not pre-registered; only the pooled ITT is the confirmatory result.
  2. Frequency and AOV decomposition, labelled by evidence type (conditional metrics are descriptive).
  3. Contamination / assignment-integrity checks and a misclassification sensitivity analysis.
  4. CM per assigned user with bootstrap CIs.
  5. An evidence ledger separating causal, statistical-association, descriptive and hypothetical claims.
Outputs: reports/tables/experiment_hte.csv, experiment_contamination.csv, experiment_evidence.csv,
experiment_decomposition.csv, experiment_advanced.json.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy import stats

from src.config import PROCESSED_DIR, TABLES_DIR
from src.experiments.analysis import CTRL, T, compare_means, holm, ratio_of_sums

RNG = np.random.default_rng(20261228)


def _subgroups(u: pd.DataFrame) -> list[tuple[str, str, pd.DataFrame]]:
    g = [("city", c, u[u.city == c]) for c in sorted(u.city.unique())]
    g += [("tenure_cohort", c, u[u.signup_cohort == c]) for c in ["<3m", "3-6m", "6-12m", "12m+"]]
    g += [("customer_type", "existing (ordered before launch)", u[u.pre_active == 1]),
          ("customer_type", "new to ordering (no pre-launch order)", u[u.pre_active == 0])]
    return g


def cochran_q(est: np.ndarray, se: np.ndarray) -> tuple[float, float, float]:
    w = 1 / se ** 2
    pooled = (w * est).sum() / w.sum()
    q = float((w * (est - pooled) ** 2).sum())
    df = len(est) - 1
    i2 = max(0.0, (q - df) / q) if q > 0 else 0.0
    return q, float(stats.chi2.sf(q, df)), i2


def hte(u: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    rows = []
    for dim, level, d in _subgroups(u):
        t, c = d[d.experiment_group == T], d[d.experiment_group == CTRL]
        for metric, col in [("night orders per assigned user", "night_orders"),
                            ("night variable CM per assigned user (INR)", "night_variable_cm")]:
            r = compare_means(t[col], c[col], metric)
            se = (r["ci_high"] - r["ci_low"]) / (2 * 1.959964)
            rows.append(dict(dimension=dim, subgroup=level, users=len(d), **r, se=se))
    df = pd.DataFrame(rows)
    df["p_holm_within_metric"] = np.nan
    tests = {}
    for metric in df.metric.unique():
        m = df.metric == metric
        df.loc[m, "p_holm_within_metric"] = holm(df.loc[m, "p_value"]).values
        for dim in df.dimension.unique():
            k = m & (df.dimension == dim)
            q, p, i2 = cochran_q(df.loc[k, "abs_diff"].to_numpy(), df.loc[k, "se"].to_numpy())
            tests[f"{metric} | {dim}"] = dict(Q=q, df=int(k.sum() - 1), p_value=p, I2=i2,
                                             heterogeneous=bool(p < 0.05))
    # Holm across the dimensions tested for each metric (3 heterogeneity tests per metric)
    for metric in df.metric.unique():
        keys = [k for k in tests if k.startswith(metric + " |")]
        adj = holm(pd.Series({k: tests[k]["p_value"] for k in keys}))
        for k in keys:
            tests[k]["p_holm_across_dimensions"] = float(adj[k])
            tests[k]["heterogeneous_after_holm"] = bool(adj[k] < 0.05)
    df["evidence"] = "Exploratory subgroup ITT (randomised within subgroup; not pre-registered)"
    return df, tests


def decomposition(u: pd.DataFrame, orders: pd.DataFrame) -> pd.DataFrame:
    t, c = u[u.experiment_group == T], u[u.experiment_group == CTRL]
    rows = [
        (compare_means(t.night_converted, c.night_converted, "night conversion (>=1 night order), per assigned user"),
         "Causal (ITT)"),
        (compare_means(t.night_orders, c.night_orders, "night orders per assigned user"), "Causal (ITT)"),
        (compare_means(t[t.night_converted == 1].night_orders, c[c.night_converted == 1].night_orders,
                       "night orders per converted user (frequency)"),
         "Descriptive (conditions on a post-treatment outcome; not causal)"),
        (ratio_of_sums(t.night_gmv, t.night_orders, c.night_gmv, c.night_orders, "night AOV (GMV per night order)"),
         "Descriptive (ratio over orders; selection into ordering possible)"),
        (compare_means(t.night_variable_cm, c.night_variable_cm, "night variable CM per assigned user"), "Causal (ITT)"),
        (compare_means(t.total_variable_cm, c.total_variable_cm, "total variable CM per assigned user"), "Causal (ITT)"),
    ]
    df = pd.DataFrame([dict(**r, evidence=e) for r, e in rows])
    # bootstrap CI for CM per assigned user (difference in means)
    for i, col in [(4, "night_variable_cm"), (5, "total_variable_cm")]:
        xt, xc = t[col].to_numpy(), c[col].to_numpy()
        b = [xt[RNG.integers(0, len(xt), len(xt))].mean() - xc[RNG.integers(0, len(xc), len(xc))].mean()
             for _ in range(1000)]
        df.loc[i, "bootstrap_ci_low"], df.loc[i, "bootstrap_ci_high"] = np.percentile(b, [2.5, 97.5])
    return df


def contamination(u: pd.DataFrame, orders: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    n = orders[orders.is_post_launch & orders.is_night]
    expected_fee = np.where(n.experiment_group == T, 0.0, 25.0)
    checks = dict(
        assigned_users=int(len(u)), duplicate_assignments=int(u.customer_id.duplicated().sum()),
        missing_group=int(u.experiment_group.isna().sum()),
        groups=sorted(u.experiment_group.unique().tolist()),
        assigned_on_launch_day=bool((pd.to_datetime(u.assigned_at) == pd.Timestamp("2026-09-28")).all()),
        night_orders_fee_mismatch=int((n.delivery_fee.to_numpy() != expected_fee).sum()),
        night_orders_checked=int(len(n)),
    )
    # misclassification sensitivity: flip a share of labels at random, recompute the lift
    y, g = u.night_orders.to_numpy(float), (u.experiment_group == T).to_numpy()
    obs = y[g].mean() / y[~g].mean() - 1
    rows = []
    for rate in [0.0, 0.01, 0.02, 0.05, 0.10, 0.20]:
        lifts = []
        for _ in range(200 if rate else 1):
            flip = RNG.random(len(g)) < rate
            gg = np.where(flip, ~g, g)
            lifts.append(y[gg].mean() / y[~gg].mean() - 1)
        rows.append(dict(misclassified_share=rate, simulated_lift_pct=100 * np.mean(lifts),
                         simulated_lift_p05=100 * np.percentile(lifts, 5), simulated_lift_p95=100 * np.percentile(lifts, 95),
                         # if the OBSERVED data already contained this share of swapped labels, the true lift is larger
                         implied_true_lift_pct=100 * obs / (1 - 2 * rate) if rate < 0.5 else np.nan))
    return pd.DataFrame(rows), checks


EVIDENCE = [
    ("Free delivery increased night orders per assigned user by about 15% over 8 weeks",
     "Causal (randomised ITT)", "experiment_outcomes.csv primary row; robust to bootstrap, Poisson, regression adjustment"),
    ("The effect declines over the weeks (novelty)", "Causal (ITT by week) + statistical trend test",
     "treat x week slope p < 1e-13; weekly CIs include 0 by week 16"),
    ("Free delivery reduced night variable CM per assigned user", "Causal (randomised ITT)",
     "night variable CM per user -31%, CI excludes 0"),
    ("Free delivery did not change day orders", "Causal (ITT), null result", "+0.95%, p = 0.28: absence of evidence, not proof of zero"),
    ("Effect differs by city / cohort", "Exploratory subgroup analysis", "see experiment_hte.csv and Cochran's Q"),
    ("Converted users order more often under free delivery", "Descriptive only",
     "conditions on conversion, which is itself affected by treatment"),
    ("Night customers have an 86% repeat rate", "Descriptive", "consistent with order frequency alone; not evidence of habit"),
    ("Nights lose money because of the fixed store-night cost", "Accounting identity on observed data",
     "reconciles to the cost sheet exactly"),
    ("Consolidating stores would make Hyderabad/Gurugram break even", "Hypothetical model",
     "what-if simulator; demand retention after consolidation was never observed"),
    ("Long-term habit or loyalty from free delivery", "Not supported", "8 weeks of data; the lift is fading, not compounding"),
]


def run(verbose=True) -> dict:
    u = pd.read_parquet(PROCESSED_DIR / "experiment_users.parquet")
    orders = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    h, tests = hte(u)
    dec = decomposition(u, orders)
    cont, checks = contamination(u, orders)
    ev = pd.DataFrame(EVIDENCE, columns=["claim", "evidence_type", "support"])
    h.to_csv(TABLES_DIR / "experiment_hte.csv", index=False)
    dec.to_csv(TABLES_DIR / "experiment_decomposition.csv", index=False)
    cont.to_csv(TABLES_DIR / "experiment_contamination.csv", index=False)
    ev.to_csv(TABLES_DIR / "experiment_evidence.csv", index=False)
    prim = h[h.metric == "night orders per assigned user"]
    out = dict(heterogeneity_tests=tests, integrity_checks=checks,
               subgroups_significant_after_holm=prim[prim.p_holm_within_metric < 0.05].subgroup.tolist(),
               note="Subgroup results are exploratory; the confirmatory result is the pooled ITT.")
    (TABLES_DIR / "experiment_advanced.json").write_text(json.dumps(out, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 250)
        print(prim[["dimension", "subgroup", "users", "rel_lift_pct", "rel_lift_ci_low", "rel_lift_ci_high",
                    "p_value", "p_holm_within_metric"]].round(4).to_string())
        print(json.dumps(tests, indent=1, default=float))
        print(checks)
        print(cont.round(2).to_string())
        print(dec[["metric", "rel_lift_pct", "rel_lift_ci_low", "rel_lift_ci_high", "p_value", "evidence"]].round(3).to_string())
    return out


if __name__ == "__main__":
    run()
