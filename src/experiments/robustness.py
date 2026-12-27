"""Could the A/B result be wrong? Attempts to break it, and what an early stop would have cost.

  1. Randomisation test   shuffle the 42,000 labels 200,000 times. No distributional assumption at all.
  2. Specification curve  the lift under every defensible analysis choice, not only the one reported.
  3. Power                the smallest lift the test could see, over 8 weeks and over the last two.
  4. Peeking              the lift someone reading the dashboard would have seen each week, with a band that stays
                          valid when all eight weekly looks are taken together (from re-shuffled labels).
  5. Steady state         the lift once the novelty has worn off: pooled late weeks, and a decay curve with a plateau.
  6. Price of an extra order   fee income given up per extra night order: the number a CFO can compare with margin.

The randomised comparison is causal for "free against INR 25". It says nothing causal about stores, hours or baskets.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import optimize, stats
from statsmodels.genmod import families

from src.config import PROCESSED_DIR, TABLES_DIR
from src.experiments.analysis import CTRL, T, compare_means

SEED, N_PERM, FEE = 20261226, 200_000, 25.0


def _lift(t, c, name, family, **kw) -> dict:
    r = compare_means(t, c, name)
    return dict(spec=name, family=family, lift_pct=r["rel_lift_pct"], lo95=r["rel_lift_ci_low"], hi95=r["rel_lift_ci_high"], p_value=r["p_value"],
                n_users=r["n_t"] + r["n_c"], **kw)


def randomisation_test(u: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    """Exact re-randomisation within each city. Night orders take few distinct values, so a shuffle is a draw from a
    multivariate hypergeometric distribution: 200,000 shuffles take seconds."""
    rng = np.random.default_rng(SEED)
    tot, n_t = np.zeros(N_PERM), 0
    for _, d in u.groupby("city"):
        v, k = np.unique(d.night_orders.astype(int), return_counts=True)
        nt = int((d.experiment_group == T).sum())
        tot += rng.multivariate_hypergeometric(k, nt, size=N_PERM, method="marginals") @ v
        n_t += nt
    n_c, s = len(u) - n_t, float(u.night_orders.sum())
    diff = tot / n_t - (s - tot) / n_c
    obs = float(u[u.experiment_group == T].night_orders.mean() - u[u.experiment_group == CTRL].night_orders.mean())
    more = int((np.abs(diff) >= abs(obs)).sum())
    h, edge = np.histogram(diff, bins=60)
    return dict(observed_diff=obs, shuffles=N_PERM, as_extreme=more, p_value=(more + 1) / (N_PERM + 1), null_sd=float(diff.std()),
                largest_shuffled_diff=float(np.abs(diff).max()), z=float(obs / diff.std())), pd.DataFrame(dict(diff=(edge[1:] + edge[:-1]) / 2, shuffles=h))


def specifications(u: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    u = u.assign(treat=(u.experiment_group == T).astype(int))
    y = lambda d, col="night_orders": (d[d.treat == 1][col], d[d.treat == 0][col])
    rows = [_lift(*y(u), "Reported result: every assigned user", "Reported", reported=True)]
    base = float(u[u.treat == 0].night_orders.mean())
    for name, f in [("Adjusted for city, tenure and earlier orders", "night_orders ~ treat + C(city) + C(signup_cohort) + pre_orders + pre_active"),
                    ("City as strata", "night_orders ~ treat + C(city)")]:
        m = smf.ols(f, u).fit(cov_type="HC1")
        ci = m.conf_int().loc["treat"]
        rows.append(dict(spec=name, family="Model", lift_pct=100 * m.params["treat"] / base, lo95=100 * ci[0] / base, hi95=100 * ci[1] / base,
                         p_value=float(m.pvalues["treat"]), n_users=len(u)))
    m = smf.glm("night_orders ~ treat + C(city) + C(signup_cohort) + pre_orders", u, family=families.Poisson()).fit(cov_type="HC1")
    ci = np.exp(m.conf_int().loc["treat"])
    rows.append(dict(spec="Poisson count model", family="Model", lift_pct=100 * (np.exp(m.params["treat"]) - 1), lo95=100 * (ci[0] - 1), hi95=100 * (ci[1] - 1),
                     p_value=float(m.pvalues["treat"]), n_users=len(u)))
    cap = u.night_orders.quantile(.99)
    rows.append(_lift(*y(u.assign(w=u.night_orders.clip(upper=cap)), "w"), f"Heaviest 1% capped at {cap:.0f} orders", "Outliers"))
    rows.append(_lift(*y(u[u.night_orders <= cap]), "Heaviest 1% removed", "Outliers"))
    rows.append(_lift(*y(u, "night_orders_incl_cancelled"), "Cancelled orders counted", "Outcome"))
    rows.append(_lift(*y(u, "night_converted"), "Any night order (yes/no)", "Outcome"))
    rows.append(_lift(*y(u[u.pre_active == 1]), "Only customers active before launch", "Sample"))
    for c in sorted(u.city.unique()):
        rows.append(_lift(*y(u[u.city != c]), f"Without {c}", "Sample"))
    for name, wk in [("Without launch week", range(10, 17)), ("Without launch fortnight", range(11, 17)), ("Second half only (weeks 13-16)", range(13, 17)),
                     ("Last two weeks only", range(15, 17))]:
        g = panel[panel.week_num.isin(wk)].groupby(["customer_id", "experiment_group"], observed=True).night_orders.sum().reset_index()
        g["treat"] = (g.experiment_group == T).astype(int)
        rows.append(_lift(*y(g), name, "Time window"))
    d = pd.DataFrame(rows)
    d["reported"] = d.reported.eq(True)
    d["excludes_zero"] = (d.lo95 > 0) | (d.hi95 < 0)
    return d


def power(u: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    z = stats.norm.ppf(.975) + stats.norm.ppf(.8)
    rows = []
    for name, wk in [("All 8 weeks", range(9, 17)), ("Last 4 weeks", range(13, 17)), ("Last 2 weeks", range(15, 17)), ("One week", range(16, 17))]:
        g = panel[panel.week_num.isin(wk)].groupby(["customer_id", "experiment_group"], observed=True).night_orders.sum().reset_index()
        t, c = g[g.experiment_group == T].night_orders, g[g.experiment_group == CTRL].night_orders
        r = compare_means(t, c, name)
        se = 100 * np.sqrt(t.var() / len(t) + c.var() / len(c)) / c.mean()
        rows.append(dict(window=name, lift_pct=r["rel_lift_pct"], lo95=r["rel_lift_ci_low"], hi95=r["rel_lift_ci_high"], se_pp=se,
                         smallest_detectable_lift_pct=z * se, distinguishable_from_zero=bool(r["rel_lift_ci_low"] > 0)))
    return pd.DataFrame(rows)


def peeking(panel: pd.DataFrame, u: pd.DataFrame, need: float) -> tuple[pd.DataFrame, float]:
    """Cumulative lift at the end of each week. The wide band holds for all 8 looks together: its width comes from the largest
    weekly z-score seen in 2,000 re-shuffles of the labels, so repeat customers and overlapping weeks are accounted for."""
    p = panel.pivot_table(index=["customer_id", "experiment_group"], columns="week_num", values="night_orders", observed=True).reset_index()
    t = (p.experiment_group == T).to_numpy()
    cum = p[list(range(9, 17))].to_numpy(dtype=np.float32).cumsum(1)
    n, nt, nc = len(t), int(t.sum()), int((~t).sum())
    se0 = cum.std(0, ddof=1) * np.sqrt(1 / nt + 1 / nc)
    rng, tot, top = np.random.default_rng(SEED), cum.sum(0), []
    for _ in range(2000):
        a = cum[rng.permutation(n)[:nt]].sum(0)
        top.append(np.abs((a / nt - (tot - a) / nc) / se0).max())
    crit = float(np.percentile(top, 95))
    rows = []
    for i in range(8):
        a, b = cum[t, i].astype(float), cum[~t, i].astype(float)
        diff, se = a.mean() - b.mean(), np.sqrt(a.var(ddof=1) / nt + b.var(ddof=1) / nc)
        w, wc = p[9 + i].to_numpy()[t].mean(), p[9 + i].to_numpy()[~t].mean()
        rows.append(dict(week=i + 1, week_num=9 + i, weekly_lift_pct=100 * (w / wc - 1), cumulative_lift_pct=100 * diff / b.mean(),
                         lo95=100 * (diff - 1.96 * se) / b.mean(), hi95=100 * (diff + 1.96 * se) / b.mean(),
                         all_looks_lo=100 * (diff - crit * se) / b.mean(), all_looks_hi=100 * (diff + crit * se) / b.mean(),
                         lift_needed_to_pay_pct=need))
    return pd.DataFrame(rows), crit


def steady_state(weekly: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """lift(week) = plateau + amp x exp(-(week - 1) / tau), weighted by each week's precision.
    Eight weeks pin down how high the plateau can be, not how low, so only an upper limit is reported."""
    x = weekly.week_num.to_numpy(float) - 9
    y, se = weekly.rel_lift_pct.to_numpy(), (weekly.rel_lift_ci_high - weekly.rel_lift_ci_low).to_numpy() / 3.92
    f = lambda t, p, a, tau: p + a * np.exp(-t / tau)
    fit = lambda v: optimize.curve_fit(f, x, v, p0=[4, 40, 1.5], sigma=se, bounds=([-50, 0, .2], [50, 200, 20]), maxfev=20000)[0]
    par = fit(y)
    rng = np.random.default_rng(SEED)
    boot = np.array([fit(f(x, *par) + rng.normal(0, se)) for _ in range(500)])
    curve = pd.DataFrame(dict(week=x + 1, observed_lift_pct=y, lo95=y - 1.96 * se, hi95=y + 1.96 * se, fitted_lift_pct=f(x, *par)))
    flat = float((y / se ** 2).sum() / (1 / se ** 2).sum())
    q_flat = float((((y - flat) / se) ** 2).sum())
    return curve, dict(plateau_pct=float(par[0]), plateau_upper95=float(np.percentile(boot[:, 0], 95)), starting_extra_pct=float(par[1]), half_life_weeks=float(par[2] * np.log(2)),
                       chi2=float((((y - f(x, *par)) / se) ** 2).sum()), dof=len(x) - 3,
                       constant_lift_p=float(stats.chi2.sf(q_flat, len(x) - 1)))


def price_of_an_order(u: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    """Fee income given up per extra night order. Every free order gives up INR 25, including the ones that would have come anyway."""
    g = u.set_index("customer_id")
    vcm = float(g[g.experiment_group == CTRL].night_variable_cm.sum() / g[g.experiment_group == CTRL].night_orders.sum())
    rng = np.random.default_rng(SEED)
    rows = []
    for name, wk in [("All 8 weeks", range(9, 17)), ("Last 4 weeks", range(13, 17)), ("Last 2 weeks", range(15, 17))]:
        s = panel[panel.week_num.isin(wk)].groupby(["customer_id", "experiment_group"], observed=True).night_orders.sum().reset_index()
        t, c = s[s.experiment_group == T].night_orders.to_numpy(), s[s.experiment_group == CTRL].night_orders.to_numpy()
        cost = lambda a, b: FEE * a / (a - b) if a > b else np.inf
        bt = rng.multinomial(len(t), np.bincount(t.astype(int)) / len(t), 4000) @ np.arange(int(t.max()) + 1) / len(t)
        bc = rng.multinomial(len(c), np.bincount(c.astype(int)) / len(c), 4000) @ np.arange(int(c.max()) + 1) / len(c)
        d = np.sort([cost(a, b) for a, b in zip(bt, bc)])              # infinite when a resample shows no extra orders
        lo, hi = d[int(.025 * len(d))], d[int(.975 * len(d))]
        rows.append(dict(window=name, free_orders_per_user=t.mean(), paid_orders_per_user=c.mean(), users_per_extra_order=1 / (t.mean() - c.mean()),
                         fee_given_up_per_extra_order=cost(t.mean(), c.mean()), lo95=float(lo),
                         hi95=float(hi) if np.isfinite(hi) else np.nan,
                         margin_of_a_paid_order=vcm))
    return pd.DataFrame(rows)


def run(verbose=True) -> dict:
    u = pd.read_parquet(PROCESSED_DIR / "experiment_users.parquet")
    panel = pd.read_parquet(PROCESSED_DIR / "experiment_weekly_panel.parquet")
    need = json.loads((TABLES_DIR / "experiment_summary.json").read_text())["financials"]["break_even_lift_pct"]
    rt, hist = randomisation_test(u)
    spec, pw, (pk, crit) = specifications(u, panel), power(u, panel), peeking(panel, u, need)
    st, ss = steady_state(pd.read_csv(TABLES_DIR / "experiment_weekly.csv"))
    pr = price_of_an_order(u, panel)
    for name, d in [("robust_shuffles", hist), ("robust_specifications", spec), ("robust_power", pw), ("robust_peeking", pk), ("robust_steady_state", st),
                    ("robust_price_of_order", pr)]:
        d.to_csv(TABLES_DIR / f"{name}.csv", index=False)
    full = spec[spec.family != "Time window"]
    s = dict(all_looks_critical_z=crit, randomisation=rt, steady_state=ss, lift_needed_to_pay_pct=need, specifications=len(spec), full_window_specs=len(full),
             full_window_min=float(full.lift_pct.min()), full_window_max=float(full.lift_pct.max()), full_window_excluding_zero=int(full.excludes_zero.sum()),
             highest_upper_bound_pct=float(spec.hi95.max()), any_spec_reaches_break_even=bool((spec.hi95 >= need).any()))
    (TABLES_DIR / "robust_summary.json").write_text(json.dumps(s, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30)
        for d in (spec, pw, pk, st, pr):
            print(d.round(3).to_string(), "\n")
        print(json.dumps(s, indent=1, default=float))
    return s


if __name__ == "__main__":
    run()
