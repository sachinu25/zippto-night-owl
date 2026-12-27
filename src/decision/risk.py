"""Decision risk engine: how sure is the recommended plan, what would overturn it, and can a pilot tell?

Four questions, each with its own output table (reports/tables/decision_*.csv, pilot_*.csv):
  1. City options    CM of 4 / 3 / 2 night stores or closing, under three refund treatments, with sampling
                     intervals (user-level bootstrap) and the load per store-night against observed loads.
  2. Retention map   CM and P(CM > 0) of the recommended store count for every demand-retention level.
  3. Sensitivity     one-at-a-time swings of the plan total (tornado).
  4. Pilot design    precision of a pilot, duration needed, and error rates of two stopping rules.
  6. Accounting      who pays for refunds and discounts: two choices the cost sheet leaves open.
  5. Cost of waiting what each week at 4 paid stores costs against the plan, and how little demand has to
                     follow for consolidation to beat doing nothing.
Options that would push a store's average load above the busiest city's observed average are shown but never
called best: nothing in the data says a store can sustain them.
Plus a Monte Carlo that combines sampling noise with a JUDGEMENTAL prior on retention.

What is OBSERVED: order rates, baskets, discounts, refunds, costs. What is NOT: demand retention after a
consolidation. It was never measured, so tables 1-3 condition on it and only the Monte Carlo puts a prior on
it. That prior is an opinion (RETENTION_PRIORS), stated so a reader can replace it.

Everyone pays INR 25 in every option here. The control arm already measures demand at INR 25, so these
results do not depend on the free-delivery lift at all (tested).
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from src.bonus.whatif import PRESET_PLAN
from src.config import (CITIES, GROSS_MARGIN, NIGHT_STORE_COST, PACKAGING_COST, PROCESSED_DIR, TABLES_DIR,
                        load_rider_cost)

NIGHTS, WEEKS, FEE, STORES_NOW = 56, 8, 25.0, 4
BASE_RETENTION = 0.90
N_BOOT, N_SIM, SEED = 4000, 20000, 20261226
PLAN = {c: PRESET_PLAN["stores"].get(c, STORES_NOW) for c in CITIES}
REFUNDS = {"none": "Official definition (refunds not deducted)",
           "margin": "Goods margin on refunded amount reversed",
           "full": "Refunded amount fully written off"}
# (min, mode, max) of a PERT distribution. JUDGEMENT, not data.
# Share of the discount borne by Zippto ON TOP of the official formula, which charges only 22% of it to margin.
DISCOUNTS = {0.0: "Zippto bears 22% of each discount (official formula)", 0.5: "Zippto bears 61% of each discount",
             1.0: "Zippto bears the whole discount"}
RETENTION_PRIORS = {"central": (0.70, 0.90, 1.00), "pessimistic": (0.60, 0.80, 1.00)}


# ------------------------------------------------------------------ observed inputs
def city_inputs(econ: pd.DataFrame | None = None, users: pd.DataFrame | None = None) -> dict:
    """Per-user sums needed to rebuild the all-pay P&L, for each city."""
    if econ is None:
        econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    if users is None:
        users = pd.read_parquet(PROCESSED_DIR / "dim_experiment_assignment.parquet").merge(
            pd.read_parquet(PROCESSED_DIR / "dim_customers.parquet"), on="customer_id")
    n = econ[econ.is_post_launch & econ.is_night].copy()
    n["goods"] = GROSS_MARGIN * (n.gmv - n.discount)
    n["rider"] = n.hour_ist.map(load_rider_cost()).astype(float)
    n["ref_margin"] = n.cm - n.cm_refund_margin      # cost of refunds, positive
    n["ref_full"] = n.cm - n.cm_refund_full
    n["disc_extra"] = (1 - GROSS_MARGIN) * n.discount     # discount cost the official formula leaves out
    out = {}
    for c in CITIES:
        d, u = n[n.city == c], users[users.city == c]
        g = d.groupby("customer_id")[["goods", "rider", "ref_margin", "ref_full"]].sum()
        g["orders"] = d.groupby("customer_id").size()
        g["disc_extra"] = d.groupby("customer_id").disc_extra.sum()
        g = g.reindex(u.customer_id).fillna(0.0)
        ctrl = (u.experiment_group == "control").to_numpy()
        daily = d[d.experiment_group == "control"].groupby("order_date").size()
        load = d.groupby(["store_id", "order_date"]).size()
        out[c] = dict(n=len(u), ctrl=g[ctrl].to_numpy(), free=g[~ctrl].to_numpy(),
                      control_orders=int(g.orders[ctrl].sum()),
                      dispersion=float(max(1.0, daily.var() / daily.mean())),
                      load_mean=float(load.mean()), load_max=int(load.max()))
    return out


def _unit(ctrl_sum, free_sum, n_ctrl, n_users) -> dict:
    """All-pay orders over 8 weeks and margin per order. Columns: goods, rider, ref_margin, ref_full, orders,
    disc_extra."""
    tot = ctrl_sum + free_sum                                  # baskets pooled over both arms, as in the simulator
    o = tot[..., 4]
    return dict(orders=n_users * ctrl_sum[..., 4] / n_ctrl, goods=tot[..., 0] / o, rider=tot[..., 1] / o,
                margin=tot[..., 2] / o, full=tot[..., 3] / o, disc_extra=tot[..., 5] / o)


def bootstrap(inp: dict, n_boot: int = N_BOOT, seed: int = SEED) -> dict:
    """Point estimate and user-level bootstrap draws of the unit economics, per city.
    Multinomial weights on users keep each customer's orders together (orders are clustered in users)."""
    rng = np.random.default_rng(seed)
    out = {}
    for c, d in inp.items():
        nc, nf = len(d["ctrl"]), len(d["free"])
        point = _unit(d["ctrl"].sum(0), d["free"].sum(0), nc, d["n"])
        cs, fs = np.empty((n_boot, 6)), np.empty((n_boot, 6))
        for i in range(n_boot):
            cs[i] = np.bincount(rng.integers(0, nc, nc), minlength=nc) @ d["ctrl"]
            fs[i] = np.bincount(rng.integers(0, nf, nf), minlength=nf) @ d["free"]
        out[c] = dict(point=point, draws=_unit(cs, fs, nc, d["n"]))
    return out


def cm(u: dict, stores: int, retention=1.0, refund="none", rider=1.0, demand=1.0, basket=1.0, store_cost=1.0,
       discount=0.0):
    """8-week night CM. `retention` applies only when stores are consolidated. `discount` is the share of the
    discount Zippto pays beyond the official formula (see DISCOUNTS). Works on scalars and arrays."""
    if stores == 0:
        return 0.0 * u["orders"]
    keep = retention if stores < STORES_NOW else 1.0
    per_order = basket * u["goods"] + FEE - rider * u["rider"] - PACKAGING_COST
    if refund != "none":
        per_order = per_order - basket * u[refund]
    if discount:
        per_order = per_order - discount * basket * u["disc_extra"]
    return u["orders"] * demand * keep * per_order - stores * NIGHTS * NIGHT_STORE_COST * store_cost


def load_per_store_night(u: dict, stores: int, retention=BASE_RETENTION) -> float:
    return float(u["orders"]) * (retention if stores < STORES_NOW else 1.0) / (stores * NIGHTS) if stores else 0.0


def feasible(u: dict, inp: dict) -> list[int]:
    """Store counts whose average load has been observed (busiest city today), plus closing."""
    cap = max(d["load_mean"] for d in inp.values())
    return [k for k in (4, 3, 2, 0) if load_per_store_night(u, k) <= cap]


def retention_to_beat_waiting(u: dict, stores: int, refund="none") -> float:
    """Retention at which `stores` stores beat keeping 4 paid stores."""
    k = stores * NIGHTS * NIGHT_STORE_COST
    return float((cm(u, STORES_NOW, refund=refund) + k) / (cm(u, stores, 1.0, refund) + k))


def break_even_retention(u: dict, stores: int, refund="none") -> float:
    """Retention at which `stores` stores beat the best alternative (4 paid stores, or closing)."""
    alt = max(0.0, float(cm(u, STORES_NOW, refund=refund)))
    return float((alt + stores * NIGHTS * NIGHT_STORE_COST) / (cm(u, stores, 1.0, refund) + stores * NIGHTS * NIGHT_STORE_COST))


# ------------------------------------------------------------------ 1-3: options, retention map, tornado
def city_options(boot: dict, inp: dict) -> pd.DataFrame:
    rows = []
    max_load, busiest = max(d["load_max"] for d in inp.values()), max(d["load_mean"] for d in inp.values())
    for c in CITIES:
        u, d = boot[c]["point"], boot[c]["draws"]
        for ref in REFUNDS:
            pts = {k: float(cm(u, k, BASE_RETENTION, ref)) for k in (4, 3, 2, 0)}
            drw = {k: cm(d, k, BASE_RETENTION, ref) for k in (4, 3, 2, 0)}
            ok = feasible(u, inp)
            best = max(ok, key=pts.get)
            top = np.max(np.column_stack([drw[k] for k in ok]), axis=1)
            for k in pts:
                load = load_per_store_night(u, k)
                rows.append(dict(
                    city=c, refund_treatment=ref, stores=k, option=f"{k} stores" if k else "Close nights",
                    recommended=k == PLAN[c], cm=pts[k], cm_lo95=float(np.percentile(drw[k], 2.5)),
                    cm_hi95=float(np.percentile(drw[k], 97.5)),
                    p_positive=float((drw[k] > 0).mean()) if k else np.nan,
                    p_best=float((drw[k] >= top).mean()) if k in ok else 0.0, best_point=k == best,
                    orders_per_store_night=load, load_observed=k in ok,
                    busiest_city_average_load=busiest, max_observed_store_night=max_load))
    return pd.DataFrame(rows)


def retention_map(boot: dict) -> pd.DataFrame:
    rows = []
    for c in [c for c in CITIES if PLAN[c] < STORES_NOW]:
        for ref in REFUNDS:
            for r in np.round(np.arange(0.60, 1.0001, 0.05), 2):
                x = cm(boot[c]["draws"], PLAN[c], r, ref)
                rows.append(dict(city=c, stores=PLAN[c], refund_treatment=ref, retention=r,
                                 cm=float(cm(boot[c]["point"], PLAN[c], r, ref)), cm_lo95=float(np.percentile(x, 2.5)),
                                 cm_hi95=float(np.percentile(x, 97.5)), p_positive=float((x > 0).mean())))
    return pd.DataFrame(rows)


def plan_total(boot: dict, which="point", **kw):
    kw.setdefault("retention", BASE_RETENTION)
    return sum(cm(boot[c][which], PLAN[c], **kw) for c in CITIES)


def plan_by_refund(boot: dict) -> pd.DataFrame:
    """Plan total under each refund treatment, with the sampling interval of the total."""
    rows = []
    for ref, label in REFUNDS.items():
        x = plan_total(boot, "draws", refund=ref)
        rows.append(dict(refund_treatment=ref, label=label, retention=BASE_RETENTION, cm=float(plan_total(boot, refund=ref)),
                         cm_lo95=float(np.percentile(x, 2.5)), cm_hi95=float(np.percentile(x, 97.5)),
                         p_positive=float((x > 0).mean())))
    return pd.DataFrame(rows)


def accounting(boot: dict) -> pd.DataFrame:
    """Plan, today's paid set-up and the plan's gain under every refund x discount treatment."""
    rows = []
    for ref, rl in REFUNDS.items():
        for sh, dl in DISCOUNTS.items():
            x = plan_total(boot, "draws", refund=ref, discount=sh)
            now = float(sum(cm(boot[c]["point"], STORES_NOW, refund=ref, discount=sh) for c in CITIES))
            v = float(plan_total(boot, refund=ref, discount=sh))
            rows.append(dict(refund_treatment=ref, discount_share=sh, zippto_bears_pct=100 * (GROSS_MARGIN + (1 - GROSS_MARGIN) * sh), refund_label=rl, discount_label=dl, plan_cm=v,
                             plan_lo95=float(np.percentile(x, 2.5)), plan_hi95=float(np.percentile(x, 97.5)),
                             p_positive=float((x > 0).mean()), all_pay_4_stores_cm=now, gain_vs_4_stores=v - now))
    return pd.DataFrame(rows)


def accounting_by_city(boot: dict, inp: dict) -> pd.DataFrame:
    """For every accounting answer: what the planned stores earn per city, and which store count (observed loads only, or closing) is best."""
    rows = []
    for ref, rl in REFUNDS.items():
        for sh in DISCOUNTS:
            for c in CITIES:
                u = boot[c]["point"]
                x = {k: float(cm(u, k, BASE_RETENTION, ref, discount=sh)) for k in feasible(u, inp)}
                best = max(x, key=x.get)
                rows.append(dict(refund_treatment=ref, refund_label=rl, zippto_bears_pct=100 * (GROSS_MARGIN + (1 - GROSS_MARGIN) * sh), city=c, plan_stores=PLAN[c], plan_cm=x[PLAN[c]], best_stores=best, best_cm=x[best]))
    return pd.DataFrame(rows)


def tornado(boot: dict) -> pd.DataFrame:
    base = float(plan_total(boot))
    f = lambda **kw: float(plan_total(boot, **kw))
    x = plan_total(boot, "draws")
    rows = [("Demand retained after consolidation", "80%", "100%", f(retention=.8), f(retention=1.0), "never measured"),
            ("Refund treatment", "full write-off", "official (none)", f(refund="full"), base, "accounting choice"),
            ("Discount funding", "Zippto pays all", "official (22%)", f(discount=1.0), base, "accounting choice"),
            ("Basket size (AOV)", "-5%", "+5%", f(basket=.95), f(basket=1.05), "illustrative range"),
            ("Rider cost per order", "+10%", "-10%", f(rider=1.1), f(rider=.9), "illustrative range"),
            ("Night demand", "-5%", "+5%", f(demand=.95), f(demand=1.05), "illustrative range"),
            ("Store cost per night", "+5%", "-5%", f(store_cost=1.05), f(store_cost=.95), "illustrative range"),
            ("Sampling noise (95% bootstrap)", "low", "high", *map(float, np.percentile(x, [2.5, 97.5])), "measured")]
    t = pd.DataFrame(rows, columns=["driver", "low_setting", "high_setting", "cm_low", "cm_high", "basis"])
    t["base_cm"], t["swing"] = base, (t.cm_high - t.cm_low).abs()
    t["sign_can_flip"] = (t.cm_low < 0) != (t.cm_high < 0)
    return t.sort_values("swing", ascending=False).reset_index(drop=True)


# ------------------------------------------------------------------ Monte Carlo with a stated prior
def _pert(rng, lo, mode, hi, size):
    a, b = 1 + 4 * (mode - lo) / (hi - lo), 1 + 4 * (hi - mode) / (hi - lo)
    return lo + (hi - lo) * rng.beta(a, b, size)


def monte_carlo(boot: dict, inp: dict, n: int = N_SIM, seed: int = SEED) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Plan distribution, and expected value of perfect information (EVPI) on retention by city.
    Retention is drawn independently per city."""
    rows, voi = [], []
    for prior, (lo, mode, hi) in RETENTION_PRIORS.items():
        for ref in REFUNDS:
            rng = np.random.default_rng(seed)
            total = np.zeros(n)
            for c in CITIES:
                idx = rng.integers(0, N_BOOT, n)
                d = {k: v[idx] for k, v in boot[c]["draws"].items()}
                r = _pert(rng, lo, mode, hi, n)
                ks = feasible(boot[c]["point"], inp)
                opt = np.column_stack([cm(d, k, r, ref) for k in ks])
                mine = opt[:, ks.index(PLAN[c])]
                total += mine
                ev = opt.mean(0)
                voi.append(dict(prior=prior, refund_treatment=ref, city=c, best_now=f"{ks[int(ev.argmax())]} stores" if ks[int(ev.argmax())] else "Close nights",
                                expected_cm_plan=float(mine.mean()), expected_cm_best_now=float(ev.max()),
                                evpi_8wk=max(0.0, float(opt.max(1).mean() - ev.max())),
                                p_plan_positive=float((mine > 0).mean())))
            p = np.percentile(total, [5, 50, 95])
            rows.append(dict(prior=prior, refund_treatment=ref, mean=float(total.mean()), p05=p[0], p50=p[1], p95=p[2],
                             p_positive=float((total > 0).mean()), retention_min=lo, retention_mode=mode, retention_max=hi))
    return pd.DataFrame(rows), pd.DataFrame(voi)


# ------------------------------------------------------------------ 4: pilot design
def pilot_design(boot: dict, inp: dict, n: int = N_SIM, seed: int = SEED) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Can a pilot tell "retention is high enough" from "it is not"?

    Retention is estimated as pilot night orders / expected all-pay night orders. The expectation comes from
    the control arm's 56 nights, so its noise is a floor that a longer pilot cannot remove. Counts are Poisson
    scaled by the observed night-to-night dispersion. Assumes demand is otherwise stable over the pilot.
    """
    z = 1.645 + 0.842                                         # one-sided 5% test, 80% power
    prec, rules = [], []
    rng = np.random.default_rng(seed)
    for c in [c for c in CITIES if PLAN[c] < STORES_NOW]:
        u, d = boot[c]["point"], inp[c]
        lam, phi = float(u["orders"]) / WEEKS, d["dispersion"]        # all-pay orders per week
        base_var = phi / d["control_orders"]                          # relative variance of the expectation
        be = break_even_retention(u, PLAN[c])
        gap = BASE_RETENTION - be
        se = lambda w: float(np.sqrt(phi * BASE_RETENTION / (lam * w) + BASE_RETENTION ** 2 * base_var))
        need = next((w for w in range(1, 105) if z * se(w) <= gap), None)
        for w in (4, 8, 12, 26):
            prec.append(dict(city=c, stores=PLAN[c], pilot_weeks=w, break_even_retention=be,
                             break_even_retention_refund_margin=break_even_retention(u, PLAN[c], "margin"),
                             assumed_retention=BASE_RETENTION, gap_pp=100 * gap, se_pp=100 * se(w),
                             smallest_detectable_gap_pp=100 * z * se(w), conclusive=z * se(w) <= gap,
                             weeks_needed=need))
        # stopping rules, simulated week by week for 8 weeks
        for truth, label in [(BASE_RETENTION, "as assumed (90%)"), (be - 0.10, "10 pp below break-even")]:
            exp = np.maximum(1 + np.sqrt(base_var) * rng.standard_normal(n), .5)[:, None]
            wk = np.maximum(rng.normal(lam * truth, np.sqrt(phi * lam * truth), (n, WEEKS)), 0) / (lam * exp)
            below = wk < be
            naive = (below[:, 1:] & below[:, :-1])
            cum = np.cumsum(wk, 1) / np.arange(1, WEEKS + 1)
            se_w = np.array([np.sqrt(phi * be / (lam * w) + be ** 2 * base_var) for w in range(1, WEEKS + 1)])
            early = (cum + 1.96 * se_w < be)[:, 1:-1].any(1)          # looks after weeks 2-7
            final = cum[:, -1] < be
            for rule, stop in [("2 consecutive weeks below break-even (4 weeks)", naive[:, :3].any(1)),
                               ("Cumulative retention, 8 weeks", early | final)]:
                rules.append(dict(city=c, true_retention=label, rule=rule, p_stop=float(stop.mean()),
                                  p_wrong=float(stop.mean() if truth > be else 1 - stop.mean())))
    return pd.DataFrame(prec), pd.DataFrame(rules)


def cost_of_waiting(boot: dict) -> pd.DataFrame:
    rows = []
    for c in [c for c in CITIES if PLAN[c] < STORES_NOW]:
        for ref in REFUNDS:
            u = boot[c]["point"]
            wait, plan = float(cm(u, STORES_NOW, refund=ref)), float(cm(u, PLAN[c], BASE_RETENTION, ref))
            rows.append(dict(city=c, refund_treatment=ref, stores=PLAN[c], cm_wait_8wk=wait, cm_plan_8wk=plan,
                             cost_of_waiting_per_week=(plan - wait) / WEEKS,
                             retention_to_beat_waiting=retention_to_beat_waiting(u, PLAN[c], ref),
                             retention_to_beat_closing=(PLAN[c] * NIGHTS * NIGHT_STORE_COST) / float(cm(u, PLAN[c], 1.0, ref) + PLAN[c] * NIGHTS * NIGHT_STORE_COST)))
    return pd.DataFrame(rows)


def run(verbose=True) -> dict:
    inp = city_inputs()
    boot = bootstrap(inp)
    opt, rmap, tor = city_options(boot, inp), retention_map(boot), tornado(boot)
    mc, voi = monte_carlo(boot, inp)
    wait = cost_of_waiting(boot)
    prec, rules = pilot_design(boot, inp)
    acc = accounting(boot)
    for name, df in [("decision_city_options", opt), ("decision_retention_map", rmap), ("decision_tornado", tor),
                     ("decision_monte_carlo", mc), ("decision_value_of_information", voi), ("pilot_precision", prec),
                     ("pilot_rules", rules), ("decision_cost_of_waiting", wait), ("decision_plan_total", plan_by_refund(boot)),
                     ("decision_accounting", acc), ("decision_accounting_city", accounting_by_city(boot, inp))]:
        df.to_csv(TABLES_DIR / f"{name}.csv", index=False)
    x = plan_total(boot, "draws")
    summary = dict(
        plan_cm=float(plan_total(boot)), plan_cm_ci95=[float(v) for v in np.percentile(x, [2.5, 97.5])],
        plan_cm_refund_margin=float(plan_total(boot, refund="margin")),
        plan_cm_refund_full=float(plan_total(boot, refund="full")),
        plan_cm_discount_full=float(plan_total(boot, discount=1.0)),
        plan_cm_refund_margin_discount_full=float(plan_total(boot, refund="margin", discount=1.0)),
        # share of each discount Zippto can bear before the plan's margin is gone (official treatment: 22%)
        discount_break_even_pct=100 * (GROSS_MARGIN + (1 - GROSS_MARGIN) * float(plan_total(boot) / (plan_total(boot) - plan_total(boot, discount=1.0)))),
        break_even_retention={r: {c: break_even_retention(boot[c]["point"], PLAN[c], r) for c in CITIES if PLAN[c] < 4} for r in REFUNDS},
        dispersion={c: inp[c]["dispersion"] for c in CITIES},
        weeks_needed={r.city: (None if pd.isna(r.weeks_needed) else int(r.weeks_needed)) for r in prec.drop_duplicates("city").itertuples()},
        next_test_bengaluru_3=dict(cm=float(cm(boot["Bengaluru"]["point"], 3, BASE_RETENTION)),
                                   gain=float(cm(boot["Bengaluru"]["point"], 3, BASE_RETENTION) - cm(boot["Bengaluru"]["point"], 4)),
                                   orders_per_store_night=load_per_store_night(boot["Bengaluru"]["point"], 3),
                                   retention_needed=retention_to_beat_waiting(boot["Bengaluru"]["point"], 3)),
        load_cap=max(d["load_mean"] for d in inp.values()), load_max=max(d["load_max"] for d in inp.values()),
        retention_priors=RETENTION_PRIORS, refund_treatments=REFUNDS, bootstrap_draws=N_BOOT, simulations=N_SIM, seed=SEED)
    (TABLES_DIR / "decision_risk_summary.json").write_text(json.dumps(summary, indent=2))
    if verbose:
        pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
        print(json.dumps(summary, indent=1))
        print(opt.drop(columns=["option", "busiest_city_average_load", "max_observed_store_night"]).query("refund_treatment != 'full'").round(3).to_string())
        for d in (mc, voi, wait):
            print(d.round(3).to_string())
    return summary


if __name__ == "__main__":
    run()
