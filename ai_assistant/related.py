"""For each prepared answer: the headline facts to show as cards, and the questions a reader would ask next.
Card values come from the `facts` table through the same guarded query path as everything else."""
from __future__ import annotations

from functools import lru_cache

from ai_assistant.engine import run_query
from ai_assistant.guard import validate

RELATED: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "why_night_unprofitable": (("night_cm_per_order", "day_cm_per_order", "extra_order_margin", "break_even_orders"), ("Why is Gurugram losing money at night?", "Which stores are below break-even?", "Margin per order by hour at night", "What would it take to break even?")),
    "stores_below_break_even": (("break_even_orders", "break_even_orders_paid", "extra_order_margin"), ("Orders per store-night by store", "Will customers follow if we close stores?", "How many stores should each city keep?")),
    "city_night_loss": (("night_cm_total", "night_cm_per_order", "plan_cm"), ("Which city should we optimize first?", "Why is Gurugram losing money at night?", "Why is Hyderabad losing money at night?")),
    "optimize_city_first": (("night_cm_total", "plan_cm", "retention_needed"), ("Tell me about Gurugram", "What should the CFO do next?", "How many stores should each city keep?")),
    "cfo_next_steps": (("plan_cm", "plan_conservative", "retention_needed", "cost_of_waiting"), ("What must be true for the plan to work?", "What are the risks in the plan?", "What would make us stop?", "How should we pilot the plan?")),
    "scenario_compare": (("plan_conservative", "plan_cm", "plan_optimistic", "night_cm_total"), ("What must be true for the plan to work?", "Does the plan still work if refunds are deducted?", "What does it cost to wait?")),
    "must_be_true": (("plan_cm", "retention_needed", "assumed_retention"), ("Will customers follow if we close stores?", "What would make us stop?", "Compare the options")),
    "plan_risk": (("plan_cm", "plan_refund_full", "plan_discount_full", "retention_needed"), ("Does the plan still work if refunds are deducted?", "Who pays for the discounts?", "What must be true for the plan to work?")),
    "refunds_in_plan": (("plan_cm", "plan_refund_margin", "plan_refund_full"), ("Who pays for the discounts?", "Refund rate by city at night", "What are the risks in the plan?")),
    "discount_funding": (("plan_cm", "plan_discount_full", "discount_break_even", "plan_both"), ("Which cities should close if Zippto pays all discounts?", "Is the NIGHT15 code worth it?", "Does the plan still work if refunds are deducted?")),
    "accounting_by_city": (("plan_cm", "plan_discount_full", "plan_refund_full", "discount_break_even"), ("Who pays for the discounts?", "Does the plan still work if refunds are deducted?", "What should the CFO do next?")),
    "cost_of_waiting": (("cost_of_waiting", "plan_cm", "gain_vs_4_stores"), ("What should the CFO do next?", "How should we pilot the plan?", "What are the risks in the plan?")),
    "pilot_design": (("retention_needed", "assumed_retention", "cost_of_waiting"), ("What would make us stop?", "What does it cost to wait?", "Will customers follow if we close stores?")),
    "tripwires": (("retention_needed", "past_action_line"), ("How should we pilot the plan?", "Is anything out of control right now?", "What must be true for the plan to work?")),
    "monitor": (("past_action_line", "night_cm_per_order"), ("What would make us stop?", "On-time rate by week at night", "Refund rate by week at night")),
    "habit_formation": (("lift", "half_life", "plateau_upper", "lift_needed"), ("What does an extra order cost us?", "How sure are we about the experiment?", "What happens if fees increase?")),
    "experiment": (("lift", "lift_needed", "shuffles_as_extreme", "plateau_upper"), ("Is free delivery creating long-term habits?", "How sure are we about the experiment?", "What does an extra order cost us?")),
    "experiment_checks": (("lift", "shuffles_as_extreme", "lift_needed"), ("Is free delivery creating long-term habits?", "What does an extra order cost us?", "Orders per customer free vs paid delivery at night")),
    "experiment_price": (("price_per_extra_order_8wk", "price_per_extra_order_4wk", "margin_paid_order", "lift_needed"), ("Is free delivery creating long-term habits?", "What if we charge INR 35 at night?", "How sure are we about the experiment?")),
    "night15": (("night15_share", "night15_discount", "night15_must_be_extra", "night15_basket_gap"), ("Who pays for the discounts?", "Average order value with NIGHT15", "Discount rate by hour at night")),
    "minimum_order": (("break_even_basket_free", "break_even_basket_paid", "same_customer_gap"), ("Margin per order by basket size at night", "Average order value night vs day", "What would it take to break even?")),
    "one_lever": (("break_even_orders", "break_even_basket_free", "lift_needed"), ("Should we set a minimum order?", "How many stores should each city keep?", "What if we charge INR 35 at night?")),
    "opening_hours": (("extra_order_margin", "break_even_orders"), ("Margin per order by hour at night", "Orders by hour at night", "How many stores should each city keep?")),
    "store_count": (("retention_needed", "plan_peak", "on_time_2_stores", "on_time_now"), ("Will customers follow if we close stores?", "Can the remaining stores cope?", "What happens to delivery time if we close stores?")),
    "demand_follow": (("same_store", "same_store_random", "as_if_closure", "assumed_retention"), ("What must be true for the plan to work?", "What happens to delivery time if we close stores?", "How should we pilot the plan?")),
    "promise": (("minutes_now", "minutes_2_stores", "on_time_2_stores", "within_25_2_stores"), ("Can the remaining stores cope?", "Will customers follow if we close stores?", "On-time rate by city at night")),
    "capacity": (("store_hour_record", "plan_peak", "riders_needed"), ("What happens to delivery time if we close stores?", "Orders by hour at night", "What is the expected demand next month?")),
    "spillover": (("same_customer_gap", "night_orders"), ("Average order value night vs day", "Will customers follow if we close stores?", "Are we losing customers?")),
    "churn": (("silent", "silent_by_chance", "auc_full", "auc_count"), ("Repeat rate by tenure at night", "Which customer segments matter?", "Is free delivery creating long-term habits?")),
    "segments": (("silent", "same_customer_gap", "plateau_upper"), ("Are we losing customers?", "Repeat rate by tenure at night", "Orders per customer by city at night")),
    "demand_forecast": (("orders_28d", "typical_error", "cm_28d_no_change", "cm_28d_plan"), ("How accurate is the forecast?", "Can the remaining stores cope?", "Orders by week at night")),
    "forecast_plan": (("cm_28d_no_change", "cm_28d_plan", "orders_28d"), ("How accurate is the forecast?", "What are the risks in the plan?", "What does it cost to wait?")),
    "forecast_trust": (("orders_28d", "typical_error"), ("What is the expected demand next month?", "Orders by week at night", "Can the remaining stores cope?")),
    "city_brief": ((), ("What should the CFO do next?", "Which city should we optimize first?", "What are the risks in the plan?")),
    "fee_what_if": (("lift_needed", "price_per_extra_order_8wk", "margin_paid_order"), ("Is free delivery creating long-term habits?", "What does an extra order cost us?", "What should the CFO do next?")),
}
SHORT = {"as_if_closure": "Night demand if usual stores are shut, vs open", "same_store_random": "Same store if picked at random", "same_store": "Next order from the same store", "auc_full": "Predicting silence, all behaviours (AUC)",
         "auc_count": "Predicting silence, order count alone (AUC)", "break_even_basket_free": "Break-even basket, free delivery", "break_even_basket_paid": "Break-even basket, INR 25 fee", "retention_needed": "Demand that must follow",
         "night15_must_be_extra": "Orders that must be extra to pay", "night15_basket_gap": "Basket with the code minus without", "past_action_line": "Measures past their action line, of 16", "cost_of_waiting": "Cost of waiting, per week",
         "gain_vs_4_stores": "Plan minus 4 paid stores, lowest view", "plan_discount_full": "Plan if Zippto pays all discounts", "plan_both": "Plan if refunds reverse margin and Zippto pays discounts", "plan_refund_margin": "Plan if refunds reverse margin",
         "plan_refund_full": "Plan if refunds are written off", "cm_28d_no_change": "Next 28 nights, no change", "cm_28d_plan": "Next 28 nights, plan", "shuffles_as_extreme": "Random shuffles as extreme, of 200,000",
         "break_even_orders": "Orders a store-night needs today", "break_even_orders_paid": "Orders needed if all pay INR 25", "price_per_extra_order_8wk": "Fees given up per extra order, 8 weeks", "price_per_extra_order_4wk": "Fees given up per extra order, last 4 weeks",
         "margin_paid_order": "Margin of a paid order, before store cost", "extra_order_margin": "Margin of one more order", "minutes_2_stores": "Average delivery with 2 stores", "minutes_now": "Average delivery today", "on_time_now": "Within 15 minutes today",
         "on_time_2_stores": "Within 15 minutes with 2 stores", "within_25_2_stores": "Within 25 minutes with 2 stores", "store_hour_record": "Record orders in a store-hour", "plan_peak": "Busiest planned store-hour", "lift_needed": "Lift needed to pay",
         "lift": "Extra night orders from free delivery", "plateau_upper": "Highest lasting lift the data allows", "half_life": "Extra orders halve every", "same_customer_gap": "Night minus day basket, same customers"}
UNIT = {"INR": "INR {:,.0f}", "%": "{:,.1f}%", "minutes": "{:,.1f} min", "weeks": "{:,.1f} weeks", "AUC": "{:.2f}", "points": "{:.2f} pts", "INR per week": "INR {:,.0f}"}
SMALL = {"night_cm_per_order", "day_cm_per_order", "extra_order_margin", "night15_basket_gap", "same_customer_gap", "margin_paid_order"}


def _value(name: str, v: float, unit: str) -> str:
    form = "INR {:,.2f}" if name in SMALL else UNIT.get(unit, "{:,.0f}")
    text = form.format(abs(v))
    return "-" + text if v < 0 and any(c in "123456789" for c in text) else text


@lru_cache(maxsize=1)
def _facts():
    df = run_query(validate("SELECT fact, statement, value, low, high, range_type, unit, evidence FROM facts"))
    return df.set_index("fact")


def cards(names) -> list[dict]:
    out = []
    for n in names:
        r = _facts().loc[n]
        rng = f" · {r.range_type} {_value(n, r.low, r.unit)} to {_value(n, r.high, r.unit)}" if r.low == r.low and r.high == r.high and str(r.range_type) not in ("", "nan") else ""
        out.append(dict(label=SHORT.get(n, r.statement), value=_value(n, r.value, r.unit), note=r.evidence + rng))
    return out


def enrich(a):
    """Add cards and next questions to an answer that has none of its own."""
    facts, questions = RELATED.get(a.intent, ((), ()))
    if a.status == "answered":
        if facts:
            a.kpis = cards(facts)
        if not a.next_questions:
            a.next_questions = [q for q in questions if q.lower() != a.question.lower()]
    return a
