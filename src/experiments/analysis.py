"""Free-night-delivery experiment readout (intention-to-treat).

Design facts verified in the data
  * Unit of randomisation: customer (experiment_assignment.csv, one row per customer, 42,000 rows,
    all assigned 2026-09-28 = launch day). Treatment = night delivery fee INR 0 (free_delivery)
    vs INR 25 (control). Day fee is INR 15 for both groups. Fee compliance is 100% (audit step 6).
  * Analysis population: ALL 42,000 assigned users, zero-order users included (ITT).
    Outcome window: since launch (weeks 9-16, 56 days). Pre-period (weeks 1-8) used for balance
    checks and CUPED variance reduction.

Statistics
  * User-level outcomes -> Welch two-sample t-test, 95% CI on the absolute difference,
    delta-method CI on the relative lift, Cohen's d. Binary outcomes use the same machinery
    (difference in proportions with unpooled SE).
  * Ratio metrics (AOV, CM per order) -> delta method on ratio-of-sums per group, which treats
    the user (not the order) as the independent unit.
  * Multiple testing: Holm-Bonferroni over the secondary-metric family.
  * Robustness: bootstrap CI (users resampled), CUPED, Poisson GLM rate ratio, cancelled-orders
    sensitivity, Mann-Whitney.
  * Novelty: weekly lift with CIs, treatment x week interaction (OLS, user-clustered SE),
    first-2-weeks vs last-2-weeks lift with bootstrap CI.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy import stats

from src.config import (LAUNCH_TS, NIGHT_STORE_COST, PROCESSED_DIR, TABLES_DIR)

RNG = np.random.default_rng(20260928)
T, CTRL = "free_delivery", "control"


# --------------------------------------------------------------------------- data
def build_user_frame() -> tuple[pd.DataFrame, pd.DataFrame]:
    econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    allo = pd.read_parquet(PROCESSED_DIR / "orders_clean.parquet")
    expt = pd.read_parquet(PROCESSED_DIR / "dim_experiment_assignment.parquet")
    cust = pd.read_parquet(PROCESSED_DIR / "dim_customers.parquet")
    u = expt.merge(cust, on="customer_id", how="left")
    u["tenure_days_at_launch"] = (LAUNCH_TS - u["signup_date"]).dt.days
    u["signup_cohort"] = pd.cut(u["tenure_days_at_launch"], [-1, 90, 180, 365, 10_000],
                                labels=["<3m", "3-6m", "6-12m", "12m+"]).astype(str)
    pre = econ[~econ["is_post_launch"]]
    post = econ[econ["is_post_launch"]]
    pn, pdn = post[post["is_night"]], post[~post["is_night"]]

    def per_user(df, col=None, how="size"):
        g = df.groupby("customer_id")
        s = g.size() if how == "size" else g[col].sum()
        return u["customer_id"].map(s).fillna(0.0).to_numpy()

    u["pre_orders"] = per_user(pre)
    u["pre_gmv"] = per_user(pre, "gmv", "sum")
    u["pre_cm"] = per_user(pre, "variable_cm", "sum")
    u["pre_active"] = (u["pre_orders"] > 0).astype(float)
    u["night_orders"] = per_user(pn)
    u["day_orders"] = per_user(pdn)
    u["total_orders"] = u["night_orders"] + u["day_orders"]
    u["night_gmv"] = per_user(pn, "gmv", "sum")
    u["night_discount"] = per_user(pn, "discount", "sum")
    u["night_fee"] = per_user(pn, "delivery_fee", "sum")
    u["night_net_revenue"] = per_user(pn, "net_revenue", "sum")
    u["night_variable_cm"] = per_user(pn, "variable_cm", "sum")
    u["night_refunds"] = per_user(pn, "refund_amount", "sum")
    u["day_gmv"] = per_user(pdn, "gmv", "sum")
    u["day_variable_cm"] = per_user(pdn, "variable_cm", "sum")
    u["total_net_revenue"] = per_user(post, "net_revenue", "sum")
    u["total_variable_cm"] = per_user(post, "variable_cm", "sum")
    u["night_converted"] = (u["night_orders"] > 0).astype(float)
    u["any_converted"] = (u["total_orders"] > 0).astype(float)
    u["night_repeat"] = (u["night_orders"] >= 2).astype(float)
    # retention: night-active in weeks 13-16 (second half)
    first = pn[pn["week_num"] <= 12].groupby("customer_id").size()
    second = pn[pn["week_num"] >= 13].groupby("customer_id").size()
    u["night_active_w9_12"] = u["customer_id"].isin(first.index).astype(float)
    u["night_active_w13_16"] = u["customer_id"].isin(second.index).astype(float)
    # cancelled-orders sensitivity (orders placed, not only delivered)
    pc = allo[allo["is_post_launch"] & allo["is_night"]]
    u["night_orders_incl_cancelled"] = u["customer_id"].map(pc.groupby("customer_id").size()).fillna(0)
    # weekly panel
    wk = pn.groupby(["customer_id", "week_num"]).size().rename("night_orders").reset_index()
    panel = u[["customer_id", "experiment_group"]].merge(pd.DataFrame({"week_num": range(9, 17)}), how="cross")
    panel = panel.merge(wk, on=["customer_id", "week_num"], how="left").fillna({"night_orders": 0})
    return u, panel


# --------------------------------------------------------------------------- stats
def compare_means(x_t: np.ndarray, x_c: np.ndarray, name: str) -> dict:
    x_t, x_c = np.asarray(x_t, float), np.asarray(x_c, float)
    mt, mc = x_t.mean(), x_c.mean()
    vt, vc = x_t.var(ddof=1), x_c.var(ddof=1)
    nt, nc = len(x_t), len(x_c)
    se = np.sqrt(vt / nt + vc / nc)
    diff = mt - mc
    dof = (vt / nt + vc / nc) ** 2 / ((vt / nt) ** 2 / (nt - 1) + (vc / nc) ** 2 / (nc - 1))
    tstat = diff / se if se > 0 else np.nan
    p = 2 * stats.t.sf(abs(tstat), dof) if se > 0 else np.nan
    z = stats.norm.ppf(0.975)
    # relative lift with delta method: var(mt/mc) ~ vt/(nt mc^2) + mt^2 vc/(nc mc^4)
    lift = mt / mc - 1 if mc != 0 else np.nan
    se_lift = np.sqrt(vt / (nt * mc ** 2) + (mt ** 2) * vc / (nc * mc ** 4)) if mc != 0 else np.nan
    pooled_sd = np.sqrt(((nt - 1) * vt + (nc - 1) * vc) / (nt + nc - 2))
    return dict(metric=name, treatment_mean=mt, control_mean=mc, abs_diff=diff,
                ci_low=diff - z * se, ci_high=diff + z * se, p_value=p,
                rel_lift_pct=100 * lift, rel_lift_ci_low=100 * (lift - z * se_lift),
                rel_lift_ci_high=100 * (lift + z * se_lift), cohens_d=diff / pooled_sd if pooled_sd else np.nan,
                n_t=nt, n_c=nc)


def ratio_of_sums(num_t, den_t, num_c, den_c, name: str) -> dict:
    """Delta-method comparison of ratio metrics (e.g. AOV) with the user as unit."""
    def ratio_stats(num, den):
        num, den = np.asarray(num, float), np.asarray(den, float)
        n = len(num); mn, md = num.mean(), den.mean()
        r = mn / md
        cov = np.cov(num, den, ddof=1)
        var = (cov[0, 0] - 2 * r * cov[0, 1] + r ** 2 * cov[1, 1]) / (n * md ** 2)
        return r, var
    rt, vt = ratio_stats(num_t, den_t)
    rc, vc = ratio_stats(num_c, den_c)
    diff = rt - rc; se = np.sqrt(vt + vc); z = stats.norm.ppf(0.975)
    p = 2 * stats.norm.sf(abs(diff / se))
    lift = rt / rc - 1
    se_l = np.sqrt(vt / rc ** 2 + rt ** 2 * vc / rc ** 4)
    return dict(metric=name, treatment_mean=rt, control_mean=rc, abs_diff=diff, ci_low=diff - z * se,
                ci_high=diff + z * se, p_value=p, rel_lift_pct=100 * lift,
                rel_lift_ci_low=100 * (lift - z * se_l), rel_lift_ci_high=100 * (lift + z * se_l),
                cohens_d=np.nan, n_t=len(num_t), n_c=len(num_c))


def holm(pvals: pd.Series) -> pd.Series:
    order = pvals.sort_values().index
    m = len(pvals); adj = {}; running = 0.0
    for i, k in enumerate(order):
        running = max(running, min(1.0, (m - i) * pvals[k]))
        adj[k] = running
    return pd.Series(adj)[pvals.index]


def bootstrap_lift(x_t, x_c, n_boot=2000):
    x_t, x_c = np.asarray(x_t, float), np.asarray(x_c, float)
    lifts = np.empty(n_boot)
    for b in range(n_boot):
        mt = x_t[RNG.integers(0, len(x_t), len(x_t))].mean()
        mc = x_c[RNG.integers(0, len(x_c), len(x_c))].mean()
        lifts[b] = mt / mc - 1
    return 100 * np.percentile(lifts, [2.5, 97.5])


# --------------------------------------------------------------------------- readout
def run(verbose: bool = True) -> dict:
    u, panel = build_user_frame()
    t, c = u[u.experiment_group == T], u[u.experiment_group == CTRL]
    out = {}
    # ---- A. randomisation
    n_t, n_c = len(t), len(c)
    chi = stats.chisquare([n_t, n_c])
    out["srm"] = dict(n_treatment=n_t, n_control=n_c, share_treatment=n_t / (n_t + n_c),
                      chi2=chi.statistic, p_value=chi.pvalue,
                      verdict="no sample-ratio mismatch" if chi.pvalue > 0.01 else "SRM detected")
    out["assignment"] = dict(assigned_at=sorted(u["assigned_at"].astype(str).unique().tolist()),
                             unassigned_customers=int(u["experiment_group"].isna().sum()),
                             invalid_groups=int((~u["experiment_group"].isin([T, CTRL])).sum()))
    bal = []
    for col in ["pre_orders", "pre_gmv", "pre_cm", "pre_active", "tenure_days_at_launch"]:
        r = compare_means(t[col], c[col], col)
        sd = np.sqrt((t[col].var() + c[col].var()) / 2)
        r["std_mean_diff"] = r["abs_diff"] / sd if sd else 0
        bal.append(r)
    bal = pd.DataFrame(bal)
    city_ct = pd.crosstab(u["city"], u["experiment_group"])
    coh_ct = pd.crosstab(u["signup_cohort"], u["experiment_group"])
    out["balance"] = bal[["metric", "treatment_mean", "control_mean", "std_mean_diff", "p_value"]].to_dict("records")
    out["city_balance_p"] = stats.chi2_contingency(city_ct)[1]
    out["cohort_balance_p"] = stats.chi2_contingency(coh_ct)[1]
    out["city_split"] = city_ct.to_dict()

    # ---- B/C. outcomes (ITT, all assigned users)
    rows = [compare_means(t["night_orders"], c["night_orders"], "night_orders_per_user [PRIMARY]")]
    sec = [
        ("night_converted", "night conversion (>=1 night order)"),
        ("any_converted", "any-order conversion"),
        ("total_orders", "total orders per user"),
        ("day_orders", "day orders per user"),
        ("night_repeat", "night repeat (>=2 night orders) per assigned user"),
        ("night_net_revenue", "night net revenue per user (INR)"),
        ("night_variable_cm", "night variable CM per user (INR, pre store cost)"),
        ("total_net_revenue", "total net revenue per user (INR)"),
        ("total_variable_cm", "total variable CM per user (INR)"),
        ("night_active_w13_16", "night-active in weeks 13-16 (retention proxy)"),
    ]
    for col, name in sec:
        rows.append(compare_means(t[col], c[col], name))
    rows.append(ratio_of_sums(t["night_gmv"], t["night_orders"], c["night_gmv"], c["night_orders"],
                              "night AOV (GMV per night order, INR)"))
    rows.append(ratio_of_sums(t["night_variable_cm"], t["night_orders"], c["night_variable_cm"], c["night_orders"],
                              "night variable CM per night order (INR)"))
    # retention among those active in first half
    ta, ca = t[t.night_active_w9_12 == 1], c[c.night_active_w9_12 == 1]
    rows.append(compare_means(ta["night_active_w13_16"], ca["night_active_w13_16"],
                              "returning night user (wk13-16 | active wk9-12) [conditional, not ITT]"))
    res = pd.DataFrame(rows)
    secondary = res.index[1:]
    res["p_holm"] = np.nan
    res.loc[secondary, "p_holm"] = holm(res.loc[secondary, "p_value"]).values
    res.loc[0, "p_holm"] = res.loc[0, "p_value"]
    out["outcomes"] = res.to_dict("records")

    # ---- robustness on primary
    out["bootstrap_lift_ci_pct"] = bootstrap_lift(t["night_orders"], c["night_orders"]).tolist()
    mw = stats.mannwhitneyu(t["night_orders"], c["night_orders"])
    out["mann_whitney_p"] = mw.pvalue
    # CUPED (pre-period orders as covariate) for total orders
    theta = np.cov(u["total_orders"], u["pre_orders"])[0, 1] / u["pre_orders"].var()
    u["total_orders_cuped"] = u["total_orders"] - theta * (u["pre_orders"] - u["pre_orders"].mean())
    cu = compare_means(u.loc[u.experiment_group == T, "total_orders_cuped"],
                       u.loc[u.experiment_group == CTRL, "total_orders_cuped"], "total orders per user (CUPED)")
    out["cuped_total_orders"] = cu
    out["cuped_theta"] = theta
    rr = None
    try:
        # statsmodels.api is partly blocked on the build machine (Windows Application Control
        # blocks one compiled tsa extension), so import the needed submodules directly.
        import statsmodels.formula.api as smf
        from statsmodels.genmod import families
        u["treat"] = (u.experiment_group == T).astype(int)
        pois = smf.glm("night_orders ~ treat + C(city) + C(signup_cohort) + pre_orders + pre_active", data=u,
                       family=families.Poisson()).fit(cov_type="HC1")
        adj = smf.ols("night_orders ~ treat + C(city) + C(signup_cohort) + pre_orders + pre_active",
                      data=u).fit(cov_type="HC1")
        out["regression_adjusted_ate"] = dict(
            ate=float(adj.params["treat"]), ci=[float(v) for v in adj.conf_int().loc["treat"]],
            p_value=float(adj.pvalues["treat"]),
            lift_pct=float(100 * adj.params["treat"] / u.loc[u.treat == 0, "night_orders"].mean()))
        rr = dict(rate_ratio=float(np.exp(pois.params["treat"])),
                  ci=[float(np.exp(pois.conf_int().loc["treat", 0])), float(np.exp(pois.conf_int().loc["treat", 1]))],
                  p_value=float(pois.pvalues["treat"]))
        # novelty: treat x week interaction, user-clustered SE
        panel["treat"] = (panel.experiment_group == T).astype(int)
        panel["wk"] = panel["week_num"] - 9
        ols = smf.ols("night_orders ~ treat * wk", data=panel).fit(
            cov_type="cluster", cov_kwds={"groups": pd.factorize(panel["customer_id"])[0]})
        out["novelty_interaction"] = dict(
            treat_effect_week9=float(ols.params["treat"]),
            treat_x_week_slope=float(ols.params["treat:wk"]),
            slope_ci=[float(ols.conf_int().loc["treat:wk", 0]), float(ols.conf_int().loc["treat:wk", 1])],
            slope_p=float(ols.pvalues["treat:wk"]),
            control_week_slope=float(ols.params["wk"]),
            control_slope_p=float(ols.pvalues["wk"]))
    except ImportError as exc:  # pragma: no cover - environment-specific
        print("statsmodels unavailable:", exc)
    out["poisson_rate_ratio"] = rr
    out["sensitivity_incl_cancelled"] = compare_means(t["night_orders_incl_cancelled"],
                                                      c["night_orders_incl_cancelled"],
                                                      "night orders per user incl. cancelled")

    # ---- D. novelty: week by week
    wk = []
    for w, g in panel.groupby("week_num"):
        r = compare_means(g.loc[g.experiment_group == T, "night_orders"],
                          g.loc[g.experiment_group == CTRL, "night_orders"], f"week {w}")
        r["week_num"] = w
        wk.append(r)
    wk = pd.DataFrame(wk)
    out["weekly"] = wk[["week_num", "treatment_mean", "control_mean", "abs_diff", "ci_low", "ci_high",
                        "rel_lift_pct", "rel_lift_ci_low", "rel_lift_ci_high", "p_value"]].to_dict("records")
    # first two vs last two weeks lift (bootstrap over users)
    pw = panel.pivot_table(index=["customer_id", "experiment_group"], columns="week_num",
                           values="night_orders").reset_index()
    early = pw[[9, 10]].sum(axis=1).to_numpy(); late = pw[[15, 16]].sum(axis=1).to_numpy()
    is_t = (pw["experiment_group"] == T).to_numpy()
    def lifts(idx_t, idx_c):
        le = early[idx_t].mean() / early[idx_c].mean() - 1
        ll = late[idx_t].mean() / late[idx_c].mean() - 1
        return le, ll
    it, ic = np.where(is_t)[0], np.where(~is_t)[0]
    le, ll = lifts(it, ic)
    boots = np.array([np.subtract(*lifts(RNG.choice(it, len(it)), RNG.choice(ic, len(ic)))) for _ in range(1000)])
    out["novelty_early_vs_late"] = dict(lift_weeks_9_10_pct=100 * le, lift_weeks_15_16_pct=100 * ll,
                                        diff_pp=100 * (le - ll),
                                        diff_ci_pp=(100 * np.percentile(boots, [2.5, 97.5])).tolist())

    # ---- E. financial translation
    sn = pd.read_parquet(PROCESSED_DIR / "store_nights.parquet")
    total_store = len(sn) * NIGHT_STORE_COST
    n_users = len(u)
    vcm_t = t["night_variable_cm"].sum() / t["night_orders"].sum()
    vcm_c = c["night_variable_cm"].sum() / c["night_orders"].sum()
    rate_t, rate_c = t["night_orders"].mean(), c["night_orders"].mean()
    scen = {}
    for name, rate, vcm in [("all_users_free_delivery", rate_t, vcm_t), ("all_users_paid_fee_25", rate_c, vcm_c)]:
        orders = rate * n_users
        scen[name] = dict(night_orders_8wk=orders, variable_cm_per_order=vcm,
                          night_variable_cm=orders * vcm, store_cost=total_store,
                          night_cm=orders * vcm - total_store,
                          night_cm_per_order=(orders * vcm - total_store) / orders)
    scen["free_minus_paid_night_cm_8wk"] = scen["all_users_free_delivery"]["night_cm"] - scen["all_users_paid_fee_25"]["night_cm"]
    # incremental economics per treated user: extra orders x their margin vs fee forgone
    extra_orders = rate_t - rate_c
    fee_forgone = rate_c * 25.0
    scen["per_treated_user_8wk"] = dict(
        incremental_night_orders=extra_orders,
        night_variable_cm_diff=t["night_variable_cm"].mean() - c["night_variable_cm"].mean(),
        total_variable_cm_diff=t["total_variable_cm"].mean() - c["total_variable_cm"].mean(),
        fee_revenue_forgone_on_baseline_orders=fee_forgone)
    # break-even: lift needed for free delivery to match paid CM (store cost fixed)
    be_rate = rate_c * vcm_c / vcm_t if vcm_t > 0 else np.inf
    scen["break_even_lift_pct"] = 100 * (be_rate / rate_c - 1) if vcm_t > 0 else None
    out["financials"] = scen

    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    res.to_csv(TABLES_DIR / "experiment_outcomes.csv", index=False)
    wk.to_csv(TABLES_DIR / "experiment_weekly.csv", index=False)
    bal.to_csv(TABLES_DIR / "experiment_balance.csv", index=False)
    u.to_parquet(PROCESSED_DIR / "experiment_users.parquet", index=False)
    panel.to_parquet(PROCESSED_DIR / "experiment_weekly_panel.parquet", index=False)
    (TABLES_DIR / "experiment_summary.json").write_text(json.dumps(out, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 250)
        print(json.dumps({k: out[k] for k in ["srm", "assignment", "city_balance_p", "cohort_balance_p",
                                             "bootstrap_lift_ci_pct", "poisson_rate_ratio",
                                             "novelty_early_vs_late"]}, indent=1, default=float))
        print(out.get("novelty_interaction"))
        print(bal[["metric", "treatment_mean", "control_mean", "std_mean_diff", "p_value"]])
        print(res[["metric", "treatment_mean", "control_mean", "abs_diff", "ci_low", "ci_high", "rel_lift_pct",
                   "rel_lift_ci_low", "rel_lift_ci_high", "p_value", "p_holm"]].round(4).to_string())
        print(wk[["week_num", "treatment_mean", "control_mean", "rel_lift_pct", "rel_lift_ci_low", "rel_lift_ci_high"]].round(3))
        print(json.dumps(out["financials"], indent=1, default=float))
    return out


if __name__ == "__main__":
    run()
