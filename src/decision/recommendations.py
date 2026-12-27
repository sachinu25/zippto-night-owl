"""City recommendation engine: Expand / Maintain / Optimize / Restrict, with evidence.

Inputs are OBSERVED (cleaned data, experiment estimates) except the counterfactual P&L, which comes
from the what-if simulator and is HYPOTHETICAL (assumptions listed in every row).

Decision rules (policy parameters, stated so a CFO can disagree with them):
  Expand    all customers pay INR 25 with today's 4 stores is profitable in the base AND the
            conservative case, and orders per store-night are >= 1.10 x the paid break-even.
  Maintain  all-pay with 4 stores is profitable in the base case.
  Optimize  all-pay with 4 stores loses money, but consolidating to fewer stores (minimum 2, the
            smallest change that works) is profitable in the base case (90% of demand retained).
  Restrict  none of the above (night operations destroy value in every tested configuration).
Confidence:
  High      the recommended configuration's CM has the same sign in conservative, base and optimistic cases
  Medium    same sign in two of three
  Low       the sign depends on the case, or (Optimize) the break-even demand retention is within 5 pp
            of the assumed 90% (2 stores vs closing hinges on an untested assumption)
Sequencing: Optimize cities move now, not after a pilot at 4 stores. Keeping 4 stores is the worst option there,
and very little demand has to follow for consolidation to beat it (retention_to_beat_waiting). What stays open is
whether the smaller network beats closing, which is reviewed on 8 weeks of cumulative retention (src/decision/risk.py).
Not modelled: rider travel distance / delivery time after consolidation, store capacity limits,
competitive response, brand effects.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from src.bonus.whatif import PRESETS, Scenario, baseline_inputs, retention_break_even, simulate
from src.config import CITIES, NIGHT_STORE_COST, PROCESSED_DIR, TABLES_DIR

EXPAND_UTILISATION = 1.10
MIN_STORES = 2
RETENTION_SAFETY = 0.05   # Low confidence if break-even retention is within 5 pp of the assumed 90%


def _city_cm(base, city, stores, **kw):
    r = simulate(Scenario(share_free=0.0, lift_basis="steady", stores={city: stores}, **kw), base).set_index("city")
    return float(r.loc[city, "cm"]), r.loc[city]


def _trend(econ: pd.DataFrame) -> pd.Series:
    n = econ[econ.is_post_launch & econ.is_night]
    w = n.groupby(["city", "week_num"]).size().unstack(0)
    out = {}
    for c in w.columns:
        y = w[c].to_numpy(float)
        slope = np.polyfit(np.arange(len(y)), y, 1)[0]
        out[c] = 100 * slope / y.mean()
    return pd.Series(out)


def recommend(econ: pd.DataFrame | None = None, base: dict | None = None) -> pd.DataFrame:
    econ = econ if econ is not None else pd.read_parquet(PROCESSED_DIR / "order_economics.parquet")
    base = base or baseline_inputs(econ)
    night = econ[econ.is_post_launch & econ.is_night]
    trend = _trend(econ)
    rows = []
    for c in CITIES:
        d = night[night.city == c]
        b = base[c]
        stores_now = b["stores"]
        vcm_paid = d[d.experiment_group == "control"].variable_cm.mean()
        be_paid = NIGHT_STORE_COST / vcm_paid
        cm4 = {k: _city_cm(base, c, stores_now, **PRESETS[k])[0] for k in PRESETS}
        all_pay = _city_cm(base, c, stores_now, **PRESETS["Base case"])[1]
        # smallest consolidation (fewest stores closed) that is profitable in the base case
        option = None
        for k in range(stores_now - 1, MIN_STORES - 1, -1):
            cm_k = {p: _city_cm(base, c, k, **PRESETS[p])[0] for p in PRESETS}
            if cm_k["Base case"] > 0:
                option = (k, cm_k)
                break
        util = all_pay["orders_per_store_night"]
        if cm4["Base case"] > 0 and cm4["Conservative"] > 0 and util >= EXPAND_UTILISATION * be_paid:
            cat, stores_rec, cms = "Expand", stores_now, cm4
        elif cm4["Base case"] > 0:
            cat, stores_rec, cms = "Maintain", stores_now, cm4
        elif option is not None:
            cat, (stores_rec, cms) = "Optimize", option
        else:
            cat, stores_rec, cms = "Restrict", 0, {p: 0.0 for p in PRESETS}
        signs = [np.sign(v) for v in cms.values()]
        agree = max(signs.count(1.0), signs.count(-1.0))
        conf = {3: "High", 2: "Medium"}.get(agree, "Low") if cat != "Restrict" else "Medium"
        ret_be = retention_break_even(c, base, stores_rec) if cat == "Optimize" else np.nan
        if cat == "Optimize" and ret_be > PRESETS["Base case"]["demand_retention"] - RETENTION_SAFETY:
            conf = "Low"   # break-even retention too close to the assumed 90%: the decision hinges on the pilot
        ret_wait = np.nan
        if cat == "Optimize":                  # r * orders_margin - fixed(k) = CM of 4 paid stores
            fixed = stores_rec * 56 * NIGHT_STORE_COST
            full = _city_cm(base, c, stores_rec, **{**PRESETS["Base case"], "demand_retention": 1.0})[0]
            ret_wait = (cm4["Base case"] + fixed) / (full + fixed)
        action = {
            "Expand": f"Keep all {stores_now} night stores, charge INR 25; candidate for more night marketing or capacity.",
            "Maintain": f"Keep {stores_now} night stores, charge INR 25; monitor orders per store-night against {be_paid:.0f}.",
            "Optimize": (f"Charge INR 25 and move to {stores_rec} night stores now: that beats keeping {stores_now} "
                         f"if at least {100 * ret_wait:.0f}% of night demand follows. Review after 8 weeks; close nights "
                         f"if less than {100 * ret_be:.0f}% has followed."),
            "Restrict": "Close night operations in this city (no tested configuration covers the store cost).",
        }[cat]
        rows.append(dict(
            city=c, category=cat, confidence=conf, recommended_night_stores=stores_rec, action=action,
            observed_night_cm_8wk=float(d.cm.sum()), observed_cm_per_night_order=float(d.cm.mean()),
            observed_orders_per_store_night=len(d) / (stores_now * 56),
            paid_variable_cm_per_order=float(vcm_paid), paid_break_even_orders=float(be_paid),
            modelled_orders_per_store_night_all_pay=float(util),
            weekly_night_order_trend_pct=float(trend[c]),
            cm_all_pay_4_stores_base=cm4["Base case"], cm_recommended_conservative=cms["Conservative"],
            cm_recommended_base=cms["Base case"], cm_recommended_optimistic=cms["Optimistic"],
            retention_break_even=ret_be, retention_to_beat_waiting=ret_wait,
            evidence=(f"Observed: {len(d):,} night orders, {len(d) / (stores_now * 56):.1f} per store-night, "
                      f"CM {d.cm.mean():+.2f}/order. Paying customers earn {vcm_paid:.2f} before store cost, so a "
                      f"store-night needs {be_paid:.0f} paid orders. Night orders trend {trend[c]:+.1f}% per week."),
            assumptions=("HYPOTHETICAL P&L from the what-if simulator: all customers pay INR 25, steady-state demand "
                         "response (+3.7% lift for free delivery), consolidation keeps 90% of demand (base case); "
                         "conservative/optimistic cases vary retention, rider cost and demand."),
        ))
    return pd.DataFrame(rows)


def run(verbose=True) -> pd.DataFrame:
    df = recommend()
    df.to_csv(TABLES_DIR / "city_recommendations.csv", index=False)
    (TABLES_DIR / "city_recommendations.json").write_text(json.dumps(df.to_dict("records"), indent=2, default=float))
    if verbose:
        pd.set_option("display.width", 250)
        print(df[["city", "category", "confidence", "recommended_night_stores", "cm_all_pay_4_stores_base",
                  "cm_recommended_conservative", "cm_recommended_base", "cm_recommended_optimistic",
                  "retention_break_even", "weekly_night_order_trend_pct"]].round(2).to_string())
    return df


if __name__ == "__main__":
    run()
