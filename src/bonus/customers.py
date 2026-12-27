"""Customer intelligence: RFM, night vs day behaviour, cohort retention, profitability, discount
dependency, rule-based segments validated on a hold-out window, and a clustering check.

Windows (no look-ahead): features are built on weeks 1-14 (night behaviour on weeks 9-14, the only
weeks with night service); segments are then judged on what customers did in weeks 15-16.
A segment counts as VALIDATED only if its hold-out behaviour differs from all other customers in the
direction its label claims (Welch test, Holm-corrected, p < 0.05). Otherwise it is reported as a
descriptive label, not a real behavioural group.

Outputs: reports/tables/cust_segments.csv, cust_segment_validation.csv, cust_cohort_retention.csv,
cust_clustering.csv, cust_summary.json; data/processed/customer_features.parquet
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy import stats
from scipy.spatial.distance import cdist

from src.config import PROCESSED_DIR, TABLES_DIR
from src.experiments.analysis import holm

RNG = np.random.default_rng(7)
BUILD_END_WEEK, HOLDOUT = 14, (15, 16)

SEGMENT_RULES = [
    ("Night loyalists", "3+ night orders in weeks 9-14 and at least 30% of their since-launch orders at night",
     "night_orders_h", "higher"),
    ("High-value regulars", "top 20% by contribution margin (weeks 1-14) with 8+ orders",
     "cm_h", "higher"),
    ("Discount-sensitive", "3+ orders and at least half of them discounted",
     "discount_share_h", "higher"),
    # tested against Night loyalists: if loyalists do not out-order occasional shoppers in the hold-out,
    # the loyalty distinction is not real (consistent with the Poisson repeat-rate finding)
    ("Occasional night shoppers", "1-2 night orders in weeks 9-14", "night_orders_h", "lower_than_loyalists"),
    ("Daytime-only", "no night order in weeks 9-14, at least one day order since launch",
     "night_orders_h", "lower"),
    ("Inactive since launch", "no order in weeks 9-14", "orders_h", "lower"),
]
ACTIONS = {
    "Night loyalists": "Keep: charge INR 25 (fee does not change their AOV); protect service at 00-02, their peak.",
    "High-value regulars": "Protect: daytime profit pool; never trade their margin for night promotions.",
    "Discount-sensitive": "Cap promos: tighten SAVE15/NIGHT15 eligibility; measure demand with a holdout before scaling.",
    "Occasional night shoppers": "Do not subsidise: free delivery barely raised conversion (+1.7%, n.s.).",
    "Daytime-only": "No night action: free night delivery did not shift day behaviour (no spillover).",
    "Inactive since launch": "Win-back test outside night operations, with a randomised holdout.",
}


def features(e: pd.DataFrame, users: pd.DataFrame, end_week: int, night_from: int = 9) -> pd.DataFrame:
    w = e[e.week_num <= end_week]
    w = w.assign(discounted=w.discount > 0, night_cm=w.cm.where(w.is_night, 0.0))         # column sums below; a function per customer is 100x slower
    post = w[w.week_num >= night_from]
    end_date = pd.Timestamp("2026-08-03") + pd.Timedelta(weeks=end_week)
    f = w.groupby("customer_id").agg(orders=("order_id", "size"), gmv=("gmv", "sum"), cm=("cm", "sum"),
                                     last=("order_date", "max"), discounted=("discounted", "sum"))
    p = post.groupby("customer_id").agg(orders_post=("order_id", "size"), night_orders=("is_night", "sum"), night_cm=("night_cm", "sum"))
    f = users[["customer_id", "city", "experiment_group", "signup_cohort"]].set_index("customer_id").join(f).join(p)
    f[["orders", "gmv", "cm", "discounted", "orders_post", "night_orders", "night_cm"]] = \
        f[["orders", "gmv", "cm", "discounted", "orders_post", "night_orders", "night_cm"]].fillna(0)
    f["recency_days"] = (end_date - f["last"]).dt.days     # NaN = no order in the window
    f["night_share"] = np.where(f.orders_post > 0, f.night_orders / f.orders_post.where(f.orders_post > 0, 1), 0)
    f["discount_share"] = np.where(f.orders > 0, f.discounted / f.orders.where(f.orders > 0, 1), 0)
    return f.drop(columns="last")


def assign(f: pd.DataFrame) -> pd.Series:
    cm80 = f.cm.quantile(0.8)
    seg = np.select(
        [(f.night_orders >= 3) & (f.night_share >= 0.3),
         (f.cm >= cm80) & (f.orders >= 8),
         (f.orders >= 3) & (f.discount_share >= 0.5),
         f.night_orders.between(1, 2),
         (f.night_orders == 0) & (f.orders_post > 0)],
        [r[0] for r in SEGMENT_RULES[:5]], SEGMENT_RULES[5][0])
    return pd.Series(seg, index=f.index, name="segment")


def holdout(e: pd.DataFrame, idx: pd.Index) -> pd.DataFrame:
    h = e[e.week_num.between(*HOLDOUT)].assign(discounted=lambda d: d.discount > 0)
    g = h.groupby("customer_id").agg(orders_h=("order_id", "size"), night_orders_h=("is_night", "sum"),
                                     cm_h=("cm", "sum"), discounted_h=("discounted", "sum"))
    g = g.reindex(idx).fillna(0)
    g["discount_share_h"] = np.where(g.orders_h > 0, g.discounted_h / g.orders_h.where(g.orders_h > 0, 1), np.nan)
    g["active_h"] = (g.orders_h > 0).astype(float)
    return g


def validate(f: pd.DataFrame, h: pd.DataFrame) -> pd.DataFrame:
    rows = []
    d = f.join(h)
    for name, rule, metric, direction in SEGMENT_RULES:
        ins = d[d.segment == name][metric].dropna()
        ref = d[d.segment == "Night loyalists"][metric] if direction == "lower_than_loyalists" else \
            d[d.segment != name][metric]
        ref = ref.dropna()
        t, p = stats.ttest_ind(ins, ref, equal_var=False)
        want = 1 if direction == "higher" else -1
        rows.append(dict(segment=name, rule=rule, customers=int((d.segment == name).sum()),
                         holdout_metric=metric, segment_mean=ins.mean(), comparison_mean=ref.mean(),
                         comparison="Night loyalists" if direction == "lower_than_loyalists" else "all other customers",
                         expected_direction="higher" if want == 1 else "lower", t_stat=t, p_value=p,
                         direction_ok=bool(np.sign(ins.mean() - ref.mean()) == want)))
    v = pd.DataFrame(rows)
    v["p_holm"] = holm(v.p_value.fillna(1.0)).values
    v["validated"] = v.direction_ok & (v.p_holm < 0.05)
    return v


def profile(f: pd.DataFrame, h: pd.DataFrame) -> pd.DataFrame:
    d = f.join(h)
    g = d.groupby("segment").agg(customers=("orders", "size"), avg_orders=("orders", "mean"),
                                 avg_night_orders=("night_orders", "mean"), avg_night_share=("night_share", "mean"),
                                 avg_discount_share=("discount_share", "mean"), avg_recency_days=("recency_days", "mean"),
                                 total_cm=("cm", "sum"), avg_cm=("cm", "mean"), night_cm_total=("night_cm", "sum"),
                                 free_delivery_share=("experiment_group", lambda s: (s == "free_delivery").mean()),
                                 holdout_active=("active_h", "mean"), holdout_night_orders=("night_orders_h", "mean"),
                                 holdout_cm=("cm_h", "mean")).reset_index()
    g["share_of_customers"] = g.customers / g.customers.sum()
    g["share_of_cm"] = g.total_cm / g.total_cm.sum()
    g["recommended_action"] = g.segment.map(ACTIONS)
    return g


def cohort_retention(e: pd.DataFrame) -> pd.DataFrame:
    n = e[e.is_post_launch & e.is_night]
    first = n.groupby("customer_id").week_num.min().rename("cohort_week")
    act = n[["customer_id", "week_num"]].drop_duplicates().join(first, on="customer_id")
    act["weeks_since_first"] = act.week_num - act.cohort_week
    size = first.value_counts().rename("cohort_size")
    r = act.groupby(["cohort_week", "weeks_since_first"]).customer_id.nunique().rename("active").reset_index()
    r = r.join(size, on="cohort_week")
    r["retention"] = r.active / r.cohort_size
    return r


def _silhouette(D: np.ndarray, lab: np.ndarray) -> float:
    """Mean silhouette from a distance matrix: (nearest other cluster - own cluster) / larger of the two."""
    ks, own = np.unique(lab, return_inverse=True)
    member = np.eye(len(ks))[own]
    size, total, row = member.sum(0), D @ member, np.arange(len(D))
    a = total[row, own] / np.maximum(size[own] - 1, 1)
    other = total / size
    other[row, own] = np.inf
    b = other.min(1)
    top = np.maximum(a, b)
    return float(np.divide(b - a, top, out=np.zeros(len(D)), where=top > 0).mean())


def _kmeans(X: np.ndarray, k: int, iters=100, restarts=5) -> tuple[np.ndarray, float]:
    best = None
    for _ in range(restarts):
        C = X[RNG.choice(len(X), k, replace=False)]
        for _ in range(iters):
            lab = ((X[:, None, :] - C[None]) ** 2).sum(-1).argmin(1)
            newC = np.array([X[lab == j].mean(0) if (lab == j).any() else C[j] for j in range(k)])
            if np.allclose(newC, C):
                break
            C = newC
        inertia = ((X - C[lab]) ** 2).sum()
        if best is None or inertia < best[1]:
            best = (lab, inertia)
    return best


def clustering(f: pd.DataFrame) -> pd.DataFrame:
    a = f[f.orders > 0]
    X = np.column_stack([np.log1p(a.orders), np.log1p(a.recency_days.fillna(200).clip(upper=200)), a.night_share,
                         a.discount_share, np.sign(a.cm) * np.log1p(a.cm.abs())])
    X = (X - X.mean(0)) / X.std(0)
    idx = RNG.choice(len(X), min(2500, len(X)), replace=False)
    Xs = X[idx]
    rows, D = [], cdist(Xs, Xs)
    for k in range(2, 7):
        lab, inertia = _kmeans(Xs, k)
        rows.append(dict(k=k, silhouette=_silhouette(D, lab), inertia=inertia, sample=len(Xs)))
    out = pd.DataFrame(rows)
    best = out.silhouette.max()
    out["interpretation"] = ("strong structure" if best > 0.5 else
                             "weak, overlapping structure: use rules, not clusters" if best > 0.25 else
                             "no meaningful cluster structure")
    return out


def poisson_repeat_test(e: pd.DataFrame, kmax: int = 10) -> dict:
    """Is the 85.7% night repeat rate what order frequency alone would produce?

    Fit a zero-truncated Poisson to night orders per night customer since launch (MLE on the mean) and
    test the fit with a chi-square goodness-of-fit test (counts >= kmax pooled; 1 df lost to lambda).
    A good fit means repeat behaviour is consistent with a memoryless ordering process: the high repeat
    rate is not, by itself, evidence of habit formation."""
    from scipy import optimize
    n = e[e.is_post_launch & e.is_night].groupby("customer_id").size()
    lam = optimize.brentq(lambda l: l / (1 - np.exp(-l)) - n.mean(), 1e-3, 50)
    ks = np.arange(1, kmax)
    pk = stats.poisson.pmf(ks, lam) / (1 - np.exp(-lam))
    p = np.append(pk, 1 - pk.sum())
    obs = np.append([(n == k).sum() for k in ks], (n >= kmax).sum())
    exp_ = p * len(n)
    chi2 = float(((obs - exp_) ** 2 / exp_).sum())
    dof = len(obs) - 2
    implied = 1 - (lam * np.exp(-lam)) / (1 - np.exp(-lam))
    return dict(night_customers=int(len(n)), lambda_8wk=float(lam), observed_repeat_rate=float((n >= 2).mean()),
                implied_repeat_rate=float(implied), chi2=chi2, dof=int(dof), p_value=float(1 - stats.chi2.cdf(chi2, dof)),
                min_expected_cell=float(exp_.min()),
                verdict=("zero-truncated Poisson fits (no evidence of misfit): repeat rate is what frequency alone produces"
                         if 1 - stats.chi2.cdf(chi2, dof) > 0.05 else
                         "Poisson rejected: repeat behaviour is not explained by frequency alone"))


def run(verbose=True) -> dict:
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    users = pd.read_parquet(PROCESSED_DIR / "experiment_users.parquet")
    f = features(e, users, BUILD_END_WEEK)
    f["segment"] = assign(f)
    h = holdout(e, f.index)
    val, prof = validate(f, h), profile(f, h)
    # stability: re-segment on weeks 1-16 and compare
    f2 = features(e, users, 16, night_from=11)
    stab = float((assign(f2) == f.segment).mean())
    coh = cohort_retention(e)
    clu = clustering(f)
    f.reset_index().to_parquet(PROCESSED_DIR / "customer_features.parquet", index=False)
    prof.to_csv(TABLES_DIR / "cust_segments.csv", index=False)
    val.to_csv(TABLES_DIR / "cust_segment_validation.csv", index=False)
    coh.to_csv(TABLES_DIR / "cust_cohort_retention.csv", index=False)
    clu.to_csv(TABLES_DIR / "cust_clustering.csv", index=False)
    summ = dict(customers=int(len(f)), validated_segments=val[val.validated].segment.tolist(),
                not_validated=val[~val.validated].segment.tolist(), segment_stability=stab,
                best_silhouette=float(clu.silhouette.max()), clustering_verdict=clu.interpretation.iloc[0],
                build_window="weeks 1-14 (night: 9-14)", holdout_window="weeks 15-16",
                poisson_repeat_test=poisson_repeat_test(e))
    (TABLES_DIR / "cust_summary.json").write_text(json.dumps(summ, indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 250)
        print(prof.drop(columns="recommended_action").round(3).to_string())
        print(val[["segment", "customers", "holdout_metric", "segment_mean", "comparison_mean", "p_holm", "validated"]].round(4).to_string())
        print(clu.round(3).to_string())
        print(json.dumps(summ, indent=1, default=float))
    return summ


if __name__ == "__main__":
    run()
