"""Bonus C - What-if simulator for night operations (8-week horizon, same as the observed window).

OBSERVED inputs (from cleaned data, since launch, per city):
  assigned users per arm, night orders per user at fee INR 0 (free_delivery arm) and INR 25 (control),
  AOV, discount rate, hour mix of night orders, 4 night stores per city, 56 nights.
HYPOTHETICAL assumptions (explicit parameters, all labelled in the UI):
  * Fee response is linear between the two observed fee points (INR 0 and INR 25):
        rate(F) = rate_25 * (1 + L * (25 - F) / 25),   L = observed lift of INR 0 vs INR 25.
    Fees above INR 25 are an extrapolation (flagged). L can be the full-window lift (+14.9%)
    or the steady-state lift of weeks 15-16 (+3.7%) - the novelty analysis favours the latter.
  * Store consolidation keeps `demand_retention` of a city's orders (default 90%).
  * Shorter operating hours lose the orders of the closed hours; store cost scales with hours
    open (pro-rata) unless `store_cost_fixed_per_night` is True.
  * AOV and discount rate do not respond to the fee (the experiment found no AOV effect).
  * Cost levers (rider cost %, packaging cost per order, discount as % of GMV, store cost per
    store-night) change costs only; customer retention scales the active customer base; the
    exogenous demand change scales order volume. None of these responses was measured.
  * Refunds and discount funding are accounting choices the cost sheet leaves open. The official definition (default)
    deducts no refunds and lets Zippto bear 22% of each discount.
Outputs: orders, net revenue, rider / packaging / store cost, total operating cost, contribution
margin, break-even orders per store-night, and the change against the observed baseline.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from src.config import (BUNDLE_DIR, CITIES, GROSS_MARGIN, NIGHT_STORE_COST, PACKAGING_COST, PROCESSED_DIR,
                        load_rider_cost)

NIGHTS = 56
OBS_FEE = 25.0
REFUND_SHARE = {"none": 0.0, "margin": GROSS_MARGIN, "full": 1.0}      # part of a refund that hits margin


def baseline_inputs(econ: pd.DataFrame | None = None, users: pd.DataFrame | None = None) -> dict:
    if econ is None:
        econ = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    if users is None:
        users = pd.read_parquet(PROCESSED_DIR / "dim_experiment_assignment.parquet").merge(
            pd.read_parquet(PROCESSED_DIR / "dim_customers.parquet"), on="customer_id")
    pn = econ[econ.is_post_launch & econ.is_night]
    out = {}
    nusers = users.groupby(["city", "experiment_group"]).size()
    for c in CITIES:
        d = pn[pn.city == c]
        n_free, n_ctrl = int(nusers[(c, "free_delivery")]), int(nusers[(c, "control")])
        o_free = int((d.experiment_group == "free_delivery").sum())
        o_ctrl = int((d.experiment_group == "control").sum())
        out[c] = dict(users_free=n_free, users_ctrl=n_ctrl,
                      rate_free=o_free / n_free, rate_ctrl=o_ctrl / n_ctrl,
                      aov=float(d.gmv.mean()), disc_rate=float(d.discount.sum() / d.gmv.sum()),
                      refund_rate=float(d.refund_amount.sum() / d.gmv.sum()),
                      hour_mix=(d.hour_ist.value_counts(normalize=True).reindex(range(4)).fillna(0)).to_dict(),
                      stores=int(d.store_id.nunique()), observed_orders=len(d),
                      observed_cm=float(d.variable_cm.sum() - d.store_id.nunique() * NIGHTS * NIGHT_STORE_COST))
    tot_free = sum(v["rate_free"] * v["users_free"] for v in out.values())
    tot_ctrl = sum(v["rate_ctrl"] * v["users_ctrl"] for v in out.values())
    out["_pooled_lift"] = (tot_free / sum(v["users_free"] for k, v in out.items() if not k.startswith("_"))) / \
                          (tot_ctrl / sum(v["users_ctrl"] for k, v in out.items() if not k.startswith("_"))) - 1
    return out


def load_baseline() -> dict:
    """The same inputs as written by the pipeline, for the dashboard and the copilot, which have no order rows."""
    b = json.loads((BUNDLE_DIR / "whatif_baseline.json").read_text(encoding="utf-8"))
    for c in CITIES:
        b[c]["hour_mix"] = {int(h): v for h, v in b[c]["hour_mix"].items()}
    return b


def demand_follow(base=None) -> pd.DataFrame:
    """The recommended plan for different shares of demand that stay when stores close. Only this one input changes."""
    base = base or baseline_inputs()
    rows = []
    for r in (.6, .7, .8, .9, 1.0):
        t = simulate(Scenario(**PRESET_PLAN, demand_retention=r), base).set_index("city").loc["TOTAL"]
        rows.append(dict(demand_that_follows_pct=round(100 * r), plan_cm=round(t.cm, 2), basis="our assumption" if r == .9 else "what if", evidence="HYPOTHETICAL"))
    return pd.DataFrame(rows)


@dataclass
class Scenario:
    fee: float = 25.0                      # night fee charged to paying users (INR)
    share_free: float | None = None        # share of users with free night delivery; None = as observed (~50%)
    lift_basis: str = "full"               # 'full' (+14.9%), 'steady' (weeks 15-16) or 'city'
    steady_lift: float = 0.0367            # weeks 15-16 lift from the experiment
    rider_cost_change_pct: float = 0.0
    demand_change_pct: float = 0.0         # exogenous demand shock
    store_cost_per_night: float = NIGHT_STORE_COST
    stores: dict = field(default_factory=dict)      # city -> number of night stores (default observed 4)
    demand_retention: float = 0.90         # share of orders kept when a city consolidates stores
    hours_open: dict = field(default_factory=dict)  # city -> list of night hours open (default 0-3)
    store_cost_fixed_per_night: bool = False
    cities_open: list = field(default_factory=lambda: list(CITIES))
    packaging_cost: float = PACKAGING_COST     # INR per order
    discount_pct_of_gmv: float | None = None   # None = observed per-city discount rate (about 2.3% of GMV)
    customer_retention_pct: float = 100.0      # share of today's customer base still ordering
    refund_treatment: str = "none"             # none = official; margin = 22% of refunds; full = whole refund
    refund_change_pct: float = 0.0             # change in the refund rate (matters only if refunds are deducted)
    discount_borne_pct: float = 100 * GROSS_MARGIN   # share of each discount Zippto bears (official formula: 22%)


def simulate(sc: Scenario, base: dict | None = None) -> pd.DataFrame:
    base = base or baseline_inputs()
    rider = load_rider_cost()
    rows = []
    for c in CITIES:
        b = base[c]
        if c not in sc.cities_open or sc.stores.get(c, b["stores"]) <= 0:   # no store, no orders
            rows.append(dict(city=c, open=False, night_orders=0, net_revenue=0, rider_cost=0, packaging_cost=0, refund_cost=0, discount_extra=0,
                             variable_cm=0, store_cost=0, total_operating_cost=0, cm=0, cm_per_order=np.nan,
                             orders_per_store_night=0, break_even_orders_per_store_night=np.nan, fee_revenue=0,
                             stores=0))
            continue
        L = {"full": base["_pooled_lift"], "steady": sc.steady_lift,
             "city": b["rate_free"] / b["rate_ctrl"] - 1}[sc.lift_basis]
        r_paid = b["rate_ctrl"] * max(0.0, 1 + L * (OBS_FEE - sc.fee) / OBS_FEE)
        r_free = b["rate_ctrl"] * (1 + L)
        if sc.share_free is None:
            n_free, n_paid = b["users_free"], b["users_ctrl"]
            if sc.lift_basis == "full" and sc.fee == OBS_FEE:   # reproduce observed exactly
                r_free = b["rate_free"]; r_paid = b["rate_ctrl"]
        else:
            n = b["users_free"] + b["users_ctrl"]
            n_free, n_paid = sc.share_free * n, (1 - sc.share_free) * n
        hours = sc.hours_open.get(c, [0, 1, 2, 3])
        hmix = {h: b["hour_mix"].get(h, 0) for h in hours}
        hshare = sum(hmix.values())
        stores_obs = b["stores"]
        stores = sc.stores.get(c, stores_obs)
        retention = 1.0 if stores >= stores_obs else sc.demand_retention
        mult = (1 + sc.demand_change_pct / 100) * hshare * retention * sc.customer_retention_pct / 100
        o_free, o_paid = n_free * r_free * mult, n_paid * r_paid * mult
        orders = o_free + o_paid
        rider_po = (sum(rider[h] * w for h, w in hmix.items()) / hshare if hshare else 0) * (1 + sc.rider_cost_change_pct / 100)
        disc = b["disc_rate"] if sc.discount_pct_of_gmv is None else sc.discount_pct_of_gmv / 100
        goods = GROSS_MARGIN * b["aov"] * (1 - disc)
        net_revenue = orders * goods + o_paid * sc.fee
        rider_total, pack_total = orders * rider_po, orders * sc.packaging_cost
        refund_total = orders * b["aov"] * b["refund_rate"] * (1 + sc.refund_change_pct / 100) * REFUND_SHARE[sc.refund_treatment]
        disc_extra = orders * b["aov"] * disc * (sc.discount_borne_pct / 100 - GROSS_MARGIN)
        vcm = net_revenue - rider_total - pack_total - refund_total - disc_extra
        cost_scale = 1.0 if sc.store_cost_fixed_per_night else len(hours) / 4
        store_cost = stores * NIGHTS * sc.store_cost_per_night * cost_scale
        cm = vcm - store_cost
        vcm_po = vcm / orders if orders else np.nan
        rows.append(dict(city=c, open=True, stores=stores, night_orders=orders, net_revenue=net_revenue,
                         rider_cost=rider_total, packaging_cost=pack_total, variable_cm=vcm, refund_cost=refund_total,
                         discount_extra=disc_extra,
                         store_cost=store_cost, total_operating_cost=rider_total + pack_total + store_cost,
                         cm=cm, cm_per_order=cm / orders if orders else np.nan,
                         orders_per_store_night=orders / (stores * NIGHTS),
                         break_even_orders_per_store_night=(sc.store_cost_per_night * cost_scale / vcm_po
                                                            if orders and vcm_po > 0 else np.nan),
                         fee_revenue=o_paid * sc.fee, lift_used=L))
    df = pd.DataFrame(rows)
    tot = dict(city="TOTAL", open=bool(df.open.any()), stores=df.stores.sum(), night_orders=df.night_orders.sum(),
               net_revenue=df.net_revenue.sum(), rider_cost=df.rider_cost.sum(), packaging_cost=df.packaging_cost.sum(),
               refund_cost=df.refund_cost.sum(), discount_extra=df.discount_extra.sum(),
               variable_cm=df.variable_cm.sum(), store_cost=df.store_cost.sum(),
               total_operating_cost=df.total_operating_cost.sum(), cm=df.cm.sum(), fee_revenue=df.fee_revenue.sum())
    open_ = df[df.open & (df.night_orders > 0)]
    tot["break_even_orders_per_store_night"] = (
        (open_.store_cost.sum() / (open_.stores * NIGHTS).sum()) / (open_.variable_cm.sum() / open_.night_orders.sum())
        if len(open_) and open_.variable_cm.sum() > 0 else np.nan)
    tot["cm_per_order"] = tot["cm"] / tot["night_orders"] if tot["night_orders"] else np.nan
    tot["orders_per_store_night"] = tot["night_orders"] / (tot["stores"] * NIGHTS) if tot["stores"] else 0
    return pd.concat([df, pd.DataFrame([tot])], ignore_index=True)


def recommended_scenarios(base: dict | None = None) -> pd.DataFrame:
    base = base or baseline_inputs()
    scen = {
        "A. As observed (50% free, INR 25 fee)": Scenario(),
        "B. Stop free delivery (all pay INR 25), steady-state lift": Scenario(share_free=0.0, lift_basis="steady"),
        "C. All free delivery (full lift)": Scenario(share_free=1.0),
        "D. All pay INR 25 + HYD/GUR consolidate to 2 stores": Scenario(
            share_free=0.0, lift_basis="steady", stores={"Hyderabad": 2, "Gurugram": 2}),
        "E. D + HYD/GUR close 03:00-04:00": Scenario(
            share_free=0.0, lift_basis="steady", stores={"Hyderabad": 2, "Gurugram": 2},
            hours_open={"Hyderabad": [0, 1, 2], "Gurugram": [0, 1, 2]}),
        "F. All pay INR 25, close HYD/GUR nights": Scenario(
            share_free=0.0, lift_basis="steady", cities_open=["Bengaluru", "Mumbai"]),
        "G. Stop night operations everywhere": Scenario(cities_open=[]),
        "H. Recommended plan: all pay INR 25, MUM 3 stores, HYD/GUR 2 stores": Scenario(
            share_free=0.0, lift_basis="steady", stores={"Mumbai": 3, "Hyderabad": 2, "Gurugram": 2}),
    }
    rows = []
    for k, s in scen.items():
        r = simulate(s, base).set_index("city")
        row = dict(scenario=k, night_orders=r.loc["TOTAL", "night_orders"], night_cm_8wk=r.loc["TOTAL", "cm"],
                   cm_per_order=r.loc["TOTAL", "cm_per_order"])
        for c in CITIES:
            row[f"cm_{c}"] = r.loc[c, "cm"]
        rows.append(row)
    return pd.DataFrame(rows)


# The plan the recommendation engine (src/decision/recommendations.py) arrives at: everyone pays INR 25,
# Bengaluru keeps 4 night stores, Mumbai consolidates to 3, Gurugram and Hyderabad to 2.
# tests/test_upgrade.py checks that the two stay in step.
PRESET_PLAN = dict(share_free=0.0, lift_basis="steady", stores={"Mumbai": 3, "Hyderabad": 2, "Gurugram": 2})
PRESETS = {
    "Conservative": dict(demand_retention=0.80, rider_cost_change_pct=10.0, demand_change_pct=-5.0,
                         customer_retention_pct=95.0),
    "Base case": dict(demand_retention=0.90),
    "Optimistic": dict(demand_retention=1.00, rider_cost_change_pct=-5.0, demand_change_pct=5.0),
}
PRESET_NOTES = {
    "Conservative": "80% of demand follows consolidation, rider cost +10%, demand -5%, 5% of customers lost",
    "Base case": "90% of demand follows consolidation, costs as observed",
    "Optimistic": "all demand follows consolidation, rider cost -5%, demand +5%",
}


def scenario_presets(base: dict | None = None) -> pd.DataFrame:
    """Conservative / base / optimistic versions of the recommended plan (all pay INR 25,
    Mumbai on 3 night stores, Hyderabad and Gurugram on 2). HYPOTHETICAL: assumptions, not measured outcomes."""
    base = base or baseline_inputs()
    obs = simulate(Scenario(), base).set_index("city").loc["TOTAL"]
    rows = [dict(scenario="Observed (historical, 8 weeks)", kind="OBSERVED", assumptions="as recorded",
                 **{k: obs[k] for k in ["night_orders", "net_revenue", "total_operating_cost", "cm",
                                        "break_even_orders_per_store_night"]}, cm_vs_observed=0.0)]
    for name, kw in PRESETS.items():
        r = simulate(Scenario(**PRESET_PLAN, **kw), base).set_index("city")
        t = r.loc["TOTAL"]
        row = dict(scenario=name, kind="HYPOTHETICAL", assumptions=PRESET_NOTES[name],
                   **{k: t[k] for k in ["night_orders", "net_revenue", "total_operating_cost", "cm",
                                        "break_even_orders_per_store_night"]}, cm_vs_observed=t["cm"] - obs["cm"])
        for c in CITIES:
            row[f"cm_{c}"] = r.loc[c, "cm"]
        rows.append(row)
    return pd.DataFrame(rows)


# lever -> (label, unit, lowest, highest) searched by what_must_be_true
LEVERS = {"demand_retention": ("Demand that follows after stores close", "share", 0.0, 1.0),
          "demand_change_pct": ("Night orders", "% change", -90.0, 200.0),
          "customer_retention_pct": ("Customers still ordering", "%", 5.0, 100.0),
          "rider_cost_change_pct": ("Rider cost per order", "% change", -90.0, 200.0),
          "store_cost_per_night": ("Store cost per night", "INR", 100.0, 10_000.0),
          "discount_borne_pct": ("Share of each discount Zippto bears", "%", 0.0, 100.0)}


def what_must_be_true(sc: Scenario, base: dict | None = None) -> pd.DataFrame:
    """For each lever: the value at which this scenario's margin is exactly zero, everything else unchanged.
    `break_even` is empty when no value in the searched range gets there."""
    base = base or baseline_inputs()
    f = lambda k, v: float(simulate(replace(sc, **{k: v}), base).set_index("city").loc["TOTAL", "cm"])
    now, rows = float(simulate(sc, base).set_index("city").loc["TOTAL", "cm"]), []
    for k, (label, unit, lo, hi) in LEVERS.items():
        a, b, fa, fb = lo, hi, f(k, lo), f(k, hi)
        hit = None
        if (fa < 0) != (fb < 0):
            for _ in range(50):
                m = (a + b) / 2
                a, b = (m, b) if (f(k, m) < 0) == (fa < 0) else (a, m)
            hit = (a + b) / 2
        rows.append(dict(lever=k, label=label, unit=unit, setting=getattr(sc, k), break_even=hit, profitable_when="higher" if fb > fa else "lower",
                         no_effect=abs(fb - fa) < 1.0, cm_now=now))
    return pd.DataFrame(rows)


def retention_break_even(city: str, base: dict | None = None, stores: int = 2) -> float:
    """Demand retention at which consolidating `city` to `stores` night stores gives CM = 0 (all pay INR 25)."""
    base = base or baseline_inputs()
    lo, hi = 0.0, 1.0
    f = lambda r: simulate(Scenario(share_free=0.0, lift_basis="steady", stores={city: stores},
                                    demand_retention=r), base).set_index("city").loc[city, "cm"]
    if f(hi) < 0:
        return float("nan")
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if f(mid) < 0 else (lo, mid)
    return hi


if __name__ == "__main__":
    pd.set_option("display.width", 250)
    b = baseline_inputs()
    print("pooled lift", b["_pooled_lift"])
    print(simulate(Scenario(), b).round(2))
    print(recommended_scenarios(b).round(0).to_string())
