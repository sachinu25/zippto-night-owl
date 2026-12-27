"""One registry of headline facts, read from the published tables.

facts.csv has one row per number that the copilot, the memo, the deck or a judge may quote: its value, interval, unit, evidence
label and the table it comes from. Nothing is computed here, so a fact can never disagree with its source table.
"""
from __future__ import annotations

import json

import pandas as pd

from src.config import TABLES_DIR


def _j(name):
    return json.loads((TABLES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _t(name):
    return pd.read_csv(TABLES_DIR / f"{name}.csv")


def build() -> pd.DataFrame:
    a, p, m, c, r, f, d, i = (_j(x) for x in ("answers", "port_summary", "margin_summary", "churn_summary", "robust_summary", "fcval_summary",
                                              "decision_risk_summary", "intel_summary"))
    pr = _t("whatif_presets").set_index("scenario").cm
    price, acc, prom, be = _t("robust_price_of_order"), _t("decision_accounting"), _t("port_promise"), _t("margin_break_even_basket")
    must = _t("whatif_must_be_true").set_index("lever").break_even
    wait, mon, cap = _t("decision_cost_of_waiting"), _t("monitor_status"), _t("fcval_capacity")
    ds = _t("fcval_scenarios").set_index("scenario").cm_28d
    exp = _t("experiment_outcomes").iloc[0]
    n = "none"
    rows = []

    def add(topic, key, statement, value, unit, evidence, source, lo=None, hi=None, kind="95% interval"):
        rows.append(dict(topic=topic, fact=key, statement=statement, value=float(value), low=lo, high=hi, range_type=kind if lo is not None else "", unit=unit, evidence=evidence, source=source))

    add("night economics", "night_orders", "Night orders delivered since launch", a["q12_night_orders"]["control"] + a["q12_night_orders"]["free_delivery"], "orders", "OBSERVED", "answers")
    add("night economics", "night_cm_total", "Night contribution margin over 8 weeks", a["q06_cm_total_night"], "INR", "OBSERVED", "answers")
    add("night economics", "night_cm_per_order", "Contribution margin per night order", a["q06_cm_per_order_night"], "INR", "OBSERVED", "answers")
    add("night economics", "day_cm_per_order", "Contribution margin per day order", a["q06_cm_per_order_day"], "INR", "OBSERVED", "answers")
    add("night economics", "break_even_orders", "Orders a store-night needs to break even today", i["break_even_orders_blended"], "orders", "OBSERVED", "intel_summary")
    add("night economics", "break_even_orders_paid", "Orders a store-night needs if everyone pays INR 25", i["break_even_orders_paid"], "orders", "OBSERVED", "intel_summary")
    add("night economics", "extra_order_margin", "Margin of one more night order once a store is open", i["marginal_cm_per_extra_night_order"], "INR", "OBSERVED", "intel_summary")
    # experiment
    add("experiment", "lift", "Extra night orders from free delivery, 8 weeks", exp.rel_lift_pct, "%", "CAUSAL", "experiment_outcomes", exp.rel_lift_ci_low, exp.rel_lift_ci_high)
    add("experiment", "lift_needed", "Lift needed for free delivery to pay for itself", r["lift_needed_to_pay_pct"], "%", "OBSERVED", "robust_summary")
    add("experiment", "shuffles_as_extreme", "Random re-shuffles as extreme as the result, out of 200,000", r["randomisation"]["as_extreme"], "shuffles", "CAUSAL", "robust_summary")
    add("experiment", "half_life", "Weeks for the extra orders to halve", r["steady_state"]["half_life_weeks"], "weeks", "CAUSAL", "robust_summary")
    add("experiment", "plateau_upper", "Highest lasting lift the data allows (95%)", r["steady_state"]["plateau_upper95"], "%", "CAUSAL", "robust_summary")
    for _, x in price.iloc[:2].iterrows():
        add("experiment", "price_per_extra_order_" + ("8wk" if "8" in x.window else "4wk"), f"Fees given up per extra night order, {x.window.lower()}", x.fee_given_up_per_extra_order, "INR", "CAUSAL", "robust_price_of_order", x.lo95, x.hi95)
    add("experiment", "margin_paid_order", "Margin of a paid night order before store cost", price.margin_of_a_paid_order[0], "INR", "OBSERVED", "robust_price_of_order")
    # will demand follow
    rn, cl, sp = p["routing_night"], p["as_if_closure"], p["speed"]
    add("demand", "same_store", "Next night order comes from the same store", rn["same_store_pct"], "%", "OBSERVED", "port_routing", rn["expected_if_random_pct"] + rn["ci_low_pp"], rn["expected_if_random_pct"] + rn["ci_high_pp"])
    add("demand", "same_store_random", "Same store if orders were routed at random", rn["expected_if_random_pct"], "%", "OBSERVED", "port_routing")
    add("demand", "as_if_closure", "Night demand of customers whose usual stores are shut at night, against customers whose stores are open", cl["demand_kept_pct"], "%", "OBSERVED", "port_summary", cl["ci_low_pct"], cl["ci_high_pct"])
    add("demand", "assumed_retention", "Demand assumed to follow when stores close", 100 * p["base_retention"], "%", "JUDGEMENT", "port_summary")
    add("demand", "later_orders_per_minute", "Change in later orders per extra delivery minute", sp["per_minute_pct"], "%", "OBSERVED", "port_summary", *sp["per_minute_ci_pct"])
    # delivery promise and capacity
    now, two = prom[prom.stores == 4].iloc[0], prom[prom.stores == 2]
    add("promise", "minutes_now", "Average night delivery time with 4 stores", now.mean_minutes, "minutes", "OBSERVED", "port_promise")
    add("promise", "on_time_now", "Night orders within 15 minutes with 4 stores", now.within_15_min_pct, "%", "OBSERVED", "port_promise")
    add("promise", "minutes_2_stores", "Average night delivery time with 2 stores", two.mean_minutes.mean(), "minutes", "HYPOTHETICAL", "port_promise", two.mean_minutes.min(), two.mean_minutes.max(), "range of two travel-time assumptions")
    add("promise", "on_time_2_stores", "Night orders within 15 minutes with 2 stores", two.within_15_min_pct.mean(), "%", "HYPOTHETICAL", "port_promise", two.within_15_min_pct.min(), two.within_15_min_pct.max(), "range of two travel-time assumptions")
    add("promise", "within_25_2_stores", "Night orders within 25 minutes with 2 stores", two.within_25_min_pct.mean(), "%", "HYPOTHETICAL", "port_promise", two.within_25_min_pct.min(), two.within_25_min_pct.max(), "range of two travel-time assumptions")
    add("capacity", "store_hour_record", "Most orders one store has handled in a night hour", p["load"]["max_store_hour"], "orders", "OBSERVED", "port_summary")
    follow = cap[cap.scenario == "Plan, all demand follows"]
    add("capacity", "plan_peak", "Busiest planned store-hour, 95th percentile night", follow.peak_per_store_p95.max(), "orders", "HYPOTHETICAL", "fcval_capacity")
    add("capacity", "riders_needed", "Riders needed on a busy night, largest city", follow.riders_needed_p95.max(), "riders", "HYPOTHETICAL", "fcval_capacity")
    # orders and discounts
    add("order size", "break_even_basket_free", "Basket that covers rider and packaging with free delivery", be.break_even_basket[0], "INR", "OBSERVED", "margin_break_even_basket")
    add("order size", "break_even_basket_paid", "Basket that covers rider and packaging with the INR 25 fee", be.break_even_basket[1], "INR", "OBSERVED", "margin_break_even_basket")
    sc, nn = m["same_customer"], m["night15"]
    add("order size", "same_customer_gap", "Night basket minus day basket, same customers", sc["diff"], "INR", "OBSERVED", "margin_summary", *sc["ci"])
    add("promo code", "night15_share", "Night orders that use NIGHT15", nn["share_pct"], "%", "OBSERVED", "margin_summary")
    add("promo code", "night15_discount", "NIGHT15 discounts given in 8 weeks", nn["discount_total"], "INR", "OBSERVED", "margin_summary")
    add("promo code", "night15_must_be_extra", "NIGHT15 orders that must be extra for the code to pay", nn["orders_that_must_be_extra_pct"], "%", "OBSERVED", "margin_summary")
    add("promo code", "night15_basket_gap", "Basket with NIGHT15 minus basket without a code", nn["basket_diff"], "INR", "OBSERVED", "margin_summary", *nn["basket_diff_ci"])
    # churn
    me = c["memoryless"]
    add("churn", "silent", "Customers silent for 4 weeks", me["actual_silent_pct"], "%", "OBSERVED", "churn_summary")
    add("churn", "silent_by_chance", "Silent for 4 weeks if nobody had left", me["expected_silent_pct"], "%", "OBSERVED", "churn_summary")
    add("churn", "excess", "Silent beyond chance, percentage points", me["excess_pp"], "points", "OBSERVED", "churn_summary", me["excess_lo95"], me["excess_hi95"])
    add("churn", "auc_full", "How well all behaviours rank who goes silent (AUC, 0.5 = coin toss)", c["auc_full"], "AUC", "OBSERVED", "churn_summary")
    add("churn", "auc_count", "The same with order count alone (AUC)", c["auc_count_only"], "AUC", "OBSERVED", "churn_summary")
    add("churn", "auc_service", "The same with late, refunded and slow orders alone (AUC)", c["auc_service"], "AUC", "OBSERVED", "churn_summary")
    # forecast
    t = f["total"]
    add("forecast", "orders_28d", "Night orders over the next 28 nights", t["forecast_28d"], "orders", "FORECAST", "fcval_totals", t["lo95"], t["hi95"])
    add("forecast", "typical_error", "Typical error of a 4-week total", t["error_pct"], "%", "OBSERVED", "fcval_totals")
    add("forecast", "cm_28d_no_change", "Night margin over the next 28 nights if nothing changes", ds["Nothing changes"], "INR", "FORECAST", "fcval_scenarios")
    add("forecast", "cm_28d_plan", "Night margin over the next 28 nights under the plan", ds["Plan, 90% follows (base case)"], "INR", "HYPOTHETICAL", "fcval_scenarios")
    # plan
    add("plan", "plan_cm", "Plan margin over 8 weeks, base case", d["plan_cm"], "INR", "HYPOTHETICAL", "decision_risk_summary", *d["plan_cm_ci95"])
    add("plan", "plan_conservative", "Plan margin over 8 weeks, conservative case", pr["Conservative"], "INR", "HYPOTHETICAL", "whatif_presets")
    add("plan", "plan_optimistic", "Plan margin over 8 weeks, optimistic case", pr["Optimistic"], "INR", "HYPOTHETICAL", "whatif_presets")
    add("plan", "plan_refund_margin", "Plan margin if refunds reverse the goods margin", d["plan_cm_refund_margin"], "INR", "HYPOTHETICAL", "decision_accounting")
    add("plan", "plan_refund_full", "Plan margin if refunds are written off in full", d["plan_cm_refund_full"], "INR", "HYPOTHETICAL", "decision_accounting")
    add("plan", "plan_discount_full", "Plan margin if Zippto pays the whole discount", d["plan_cm_discount_full"], "INR", "HYPOTHETICAL", "decision_accounting")
    add("plan", "plan_both", "Plan margin if refunds reverse margin and Zippto pays the whole discount", d["plan_cm_refund_margin_discount_full"], "INR", "HYPOTHETICAL", "decision_accounting")
    add("plan", "discount_break_even", "Share of discounts Zippto can bear before the plan loses money", d["discount_break_even_pct"], "%", "HYPOTHETICAL", "decision_risk_summary")
    add("plan", "gain_vs_4_stores", "Plan margin minus 4 paid stores per city, lowest of 9 accounting views", acc.gain_vs_4_stores.min(), "INR", "HYPOTHETICAL", "decision_accounting", acc.gain_vs_4_stores.min(), acc.gain_vs_4_stores.max(), "range over 9 accounting views")
    add("plan", "retention_needed", "Share of demand that must follow for the plan to break even", 100 * must["demand_retention"], "%", "HYPOTHETICAL", "whatif_must_be_true")
    add("plan", "cost_of_waiting", "Margin given up per week by keeping 4 paid stores in every city", wait[wait.refund_treatment == n].cost_of_waiting_per_week.sum(), "INR per week", "HYPOTHETICAL", "decision_cost_of_waiting")
    add("monitor", "past_action_line", "City measures past their action line in the latest week, out of 16", (mon.status == "Action").sum(), "measures", "OBSERVED", "monitor_status")
    return pd.DataFrame(rows)


def run(verbose=True) -> int:
    t = build()
    assert t.fact.is_unique and t.value.notna().all()
    t.to_csv(TABLES_DIR / "facts.csv", index=False)
    if verbose:
        print(t.drop(columns="source").round(2).to_string())
    return len(t)


if __name__ == "__main__":
    run()
