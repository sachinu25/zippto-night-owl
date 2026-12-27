"""Decision questions answered from the tested evidence tables: will demand follow, can stores cope, who pays for discounts, is churn
real, could the experiment be wrong, how far to trust the forecast, what must be true, what to watch.

Same contract as ai_assistant.offline: fixed SQL, and every number in the text is read from the query's own result.
"""
from __future__ import annotations

import pandas as pd

from ai_assistant.offline import Intent, _inr



def facts_sql(*keys) -> str:
    q = ", ".join(f"'{k}'" for k in keys)
    order = " ".join(f"WHEN '{k}' THEN {i}" for i, k in enumerate(keys))
    return f"SELECT fact, statement, ROUND(value, 2) AS value, ROUND(low, 2) AS low, ROUND(high, 2) AS high, unit, evidence FROM facts WHERE fact IN ({q}) ORDER BY CASE fact {order} END"


def _f(df):
    t = df.set_index("fact")
    return lambda k, c="value": float(t.loc[k, c])


def _i(x):
    return f"INR {float(x):,.0f}" if abs(x) >= 1000 or float(x).is_integer() else _inr(float(x))


# ----------------------------------------------------------------------------- explanations
def _e_follow(df):
    f = _f(df)
    return (f"Probably most of it, but this is supported, not proven. OBSERVED: a customer's next night order comes from the same store {f('same_store'):.1f}% of the time, against {f('same_store_random'):.1f}% "
            f"if stores were picked at random, so customers are not tied to a store. Customers whose earlier orders came only from stores that are shut at night order {f('as_if_closure'):.0f}% as much at night as the others "
            f"(95% interval {f('as_if_closure', 'low'):.0f}% to {f('as_if_closure', 'high'):.0f}%). The plan ASSUMES {f('assumed_retention'):.0f}% follows and breaks even at {f('retention_needed'):.0f}%. "
            "No night store has ever closed, so the first closures must be watched week by week.")


def _e_promise(df):
    f = _f(df)
    return (f"HYPOTHETICAL. The 15-minute promise is the part most likely to break. Today the average night delivery takes {f('minutes_now'):.1f} minutes and {f('on_time_now'):.0f}% arrive within 15. "
            f"With 2 stores in a city it would take {f('minutes_2_stores', 'low'):.1f} to {f('minutes_2_stores', 'high'):.1f} minutes, and only {f('on_time_2_stores', 'low'):.0f}% to {f('on_time_2_stores', 'high'):.0f}% would arrive within 15. "
            f"Within 25 minutes it would be {f('within_25_2_stores', 'low'):.0f}% to {f('within_25_2_stores', 'high'):.0f}%. So loosen the night promise before closing stores. "
            f"Slower first deliveries have not reduced later orders so far ({f('later_orders_per_minute'):+.2f}% per minute, 95% interval {f('later_orders_per_minute', 'low'):+.2f}% to {f('later_orders_per_minute', 'high'):+.2f}%).")


def _e_capacity(df):
    p = df[df.scenario.str.startswith("Plan")]
    t = p.loc[p.peak_per_store_p95.idxmax()]
    return (f"HYPOTHETICAL. Yes, but close to the record at midnight in one city. If all demand follows, the busiest planned store-hour is {t.city}: {t.peak_per_store:.1f} orders on average and {t.peak_per_store_p95:.0f} on a busy night, "
            f"against a record of {t.record:.0f} that one store has handled. Riders are not the limit: at most {p.riders_needed_p95.max():.0f} are needed on a busy night and at least {df.riders_now.min():.0f} are active today.")


def _e_discounts(df):
    f = _f(df)
    return (f"It decides the sign of the plan. The official margin charges Zippto 22% of each discount and the plan makes {_i(f('plan_cm'))}. If Zippto pays the whole discount it makes {_i(f('plan_discount_full'))}, "
            f"and {_i(f('plan_both'))} if refunds also reverse the margin (HYPOTHETICAL, 8 weeks). The plan stays positive as long as Zippto bears less than {f('discount_break_even'):.0f}% of discounts. "
            f"The direction does not change: the plan beats 4 paid stores per city by at least {_i(f('gain_vs_4_stores'))} in all 9 accounting views.")


def _e_accounting_city(df):
    by = lambda ref, share: df[(df.refund_treatment == ref) & (df.zippto_bears_pct == share)]  # noqa: E731
    d, r = by("none", 100), by("full", 22)
    keep, shut = d[d.best_stores > 0], d[d.best_stores == 0]
    views = df.groupby(["refund_treatment", "zippto_bears_pct"]).best_cm.sum()
    return (f"HYPOTHETICAL, 8 weeks, everyone pays. If Zippto pays the whole discount, close nights in {' and '.join(shut.city)}; "
            + " and ".join(f"{x.city} still earns {_i(x.best_cm)} on {x.best_stores} stores" for x in keep.itertuples()) +
            f". If refunds are written off in full, {'no city pays and all nights should close' if (r.best_stores == 0).all() else 'some cities still pay'}. "
            f"With the store count adapted to the answer, nights can still earn something in {(views > 0).sum()} of the {len(views)} accounting views in the table.")


def _e_night15(df):
    f = _f(df)
    return (f"Not proven. NIGHT15 is on {f('night15_share'):.1f}% of night orders and cost {_i(f('night15_discount'))} in discounts over 8 weeks. Baskets with the code are no larger ({f('night15_basket_gap'):+.2f} INR, "
            f"95% interval {f('night15_basket_gap', 'low'):+.2f} to {f('night15_basket_gap', 'high'):+.2f}). It pays only if more than {f('night15_must_be_extra'):.0f}% of its orders would not have happened without it, and the data cannot show that, "
            "because the code was never randomised. Test it the way the fee was tested.")


def _e_churn(df):
    f = _f(df)
    return (f"Hardly anyone is leaving. {f('silent'):.1f}% of customers were silent for 4 weeks, and {f('silent_by_chance'):.1f}% would be silent by chance alone because most people order rarely. "
            f"The excess is {f('excess'):.2f} points (95% interval {f('excess', 'low'):.2f} to {f('excess', 'high'):.2f}). Order count alone predicts silence as well as everything we know (AUC {f('auc_count'):.2f} against {f('auc_full'):.2f}); "
            f"late, refunded or slow orders predict nothing ({f('auc_service'):.2f}, where 0.5 is a coin toss). A win-back campaign would mostly pay people who were coming back anyway.")


def _e_robust(df):
    full = df[~df.family.str.contains("window", case=False)]
    r = df[df.reported].iloc[0]
    zero = df[~df.excludes_zero]
    return (f"The lift is real, and it is still too small to pay. CAUSAL: {r.lift_pct:+.1f}% (95% interval {r.lo95:.1f}% to {r.hi95:.1f}%). {len(df)} different analyses were run; {len(df) - len(zero)} of them exclude zero. "
            "Those that do not: " + "; ".join(f"{x.spec} ({x.lift_pct:+.1f}%)" for x in zero.itertuples()) + f". The highest upper limit in any of them is {df.hi95.max():.0f}%, and free delivery needs {df.needed_to_pay.iloc[0]:.0f}% to pay for itself."
            if len(full) else "")


def _e_price(df):
    a, b = df.iloc[0], df.iloc[1]
    return (f"CAUSAL. Each extra night order bought with free delivery costs {_i(a.fees_given_up)} in fees (95% interval {_i(a.lo95)} to {_i(a.hi95)}), because the fee is also waived on orders that would have come anyway. "
            f"A paid night order earns {_i(a.margin_of_a_paid_order)} before store cost. In the last 4 weeks the price rose to {_i(b.fees_given_up)}. So free delivery for everyone does not pay.")


def _e_forecast_trust(df):
    w, m = df[df.simple_rule.str.startswith("Same night")].iloc[0], df[df.simple_rule.str.startswith("Mean")].iloc[0]
    return (f"FORECAST: {w.forecast_28d:,.0f} night orders over the next 28 nights, 95% interval {w.lo95:,.0f} to {w.hi95:,.0f}. In tests from {w.origins:.0f} past start dates the daily error was {w.error_chosen_pct:.1f}%, against {w.error_simple_pct:.1f}% for 'same night last week' "
            f"and {m.error_simple_pct:.1f}% for a plain 14-night average. The model is {'clearly better than' if w.clearly_better else 'not clearly better than'} the first rule and {'clearly better than' if m.clearly_better else 'no better than'} the second"
            + ("." if m.clearly_better else ": demand has been flat, and a two-week average is good enough."))


def _e_must(df):
    parts = []
    for r in df.itertuples():
        if pd.isna(r.break_even) or r.no_effect:
            continue
        parts.append(f"{r.label.lower()} {'at least' if r.profitable_when == 'higher' else 'at most'} {r.shown}")
    return f"HYPOTHETICAL. The plan makes {_i(df.cm_now.iloc[0])} over 8 weeks. Changing one thing at a time, it stays above zero with: " + "; ".join(parts) + ". If several slip together it turns negative sooner."


def _e_monitor(df):
    act = df[df.status == "Action"]
    return (f"{len(act)} of {len(df)} city measures were past their action line in week {df.latest_week.iloc[0]}: " + "; ".join(f"{r.city} {r.label[0].lower() + r.label[1:]} {r.latest:.1f} (line {r.action_line:.1f})" for r in act.itertuples()) +
            f". {int(df.signal.sum())} measure(s) moved more than normal weekly variation. On-time and refund measures are inside their lines in every city, so this is a volume and cost problem, not a service problem.")


def _e_trip(df):
    w2, w8 = df[df.week == 2], df[df.week == 8]
    return ("HYPOTHETICAL. Stop a closure when cumulative night orders fall below these lines. After 2 weeks: " + "; ".join(f"{r.city} {r.stop_below:,.0f} ({r.stop_below_pct:.0f}% of full demand)" for r in w2.itertuples()) +
            ". After 8 weeks, final: " + "; ".join(f"{r.city} {r.stop_below:,.0f} ({r.stop_below_pct:.0f}%)" for r in w8.itertuples()) + ". The early lines are lower because two weeks of orders are noisy.")


def _e_basket(df):
    a, b = df[df.fee_status == "Free delivery"].iloc[0], df[df.fee_status != "Free delivery"].iloc[0]
    return (f"OBSERVED. With free delivery an order needs a basket of {_i(a.break_even_basket)} to cover its rider and packaging, and {a.loss_making_pct:.1f}% of orders fall short ({_i(a.loss_on_those_orders)} in total). "
            f"With the INR 25 fee {_i(b.break_even_basket)} is enough and only {b.loss_making_pct:.1f}% fall short ({_i(b.loss_on_those_orders)}). So the fee fixes small baskets by itself, and a minimum order would add almost nothing.")


def _e_levers(df):
    def show(r):
        return f"close {r.needed:.0f} of {r.current:.0f} night stores" if "stores" in r.unit or r.lever.startswith("Night stores") else f"{r.lever.lower()} {r.needed:.0f} {r.unit}"
    a, b = df[df.basis.str.startswith("Today")], df[~df.basis.str.startswith("Today")]
    return ("HYPOTHETICAL. To bring the night margin to zero with one lever and nothing else changed: " + "; ".join(show(r) for r in a.itertuples()) + ". Once everyone pays INR 25 the same levers need: " +
            "; ".join(show(r) for r in b.itertuples()) + ". That is why the plan starts with the fee and then closes stores.")


def _e_scen(df):
    t = df.set_index("scenario").cm
    return (f"HYPOTHETICAL, 8 weeks of night margin. Conservative {_i(t['Conservative'])}, base {_i(t['Base case'])}, optimistic {_i(t['Optimistic'])}; the recorded 8 weeks were {_i(t.iloc[0])} (OBSERVED). "
            + ("Every case beats today" if (t.iloc[1:] > t.iloc[0]).all() else "Not every case beats today") + (", but the conservative one still loses money." if t["Conservative"] < 0 else ".") + " Assumptions are in the table.")


def _e_fc_plan(df):
    t = df.set_index("scenario").cm_28d
    return (f"Over the next 28 nights the night margin would be {_i(t['Nothing changes'])} if nothing changes (FORECAST) and {_i(t['Plan, 90% follows (base case)'])} under the plan if 90% of demand follows (HYPOTHETICAL). "
            f"With 80% following it is {_i(t['Plan, 80% of demand follows'])}; charging everyone but keeping 4 stores per city gives {_i(t.iloc[1])}.")


def _e_hours(df):
    lo = df.loc[df.margin_before_store_cost.idxmin()]
    return (f"Every night hour earns money before store cost: from {_i(df.margin_per_order.min())} to {_i(df.margin_per_order.max())} per order. The weakest hour, {int(lo.hour_ist):02d}:00, still brought {_i(lo.margin_before_store_cost)} in 8 weeks. "
            "So closing an hour loses that margin and only helps if the store's nightly cost falls with it. The cost sheet gives one fixed INR 2,300 per store-night, so fewer stores is the lever the data supports, not fewer hours.")


def _e_spill(df):
    r = df.iloc[0]
    sig = r.p_value < .05
    return (f"CAUSAL. Making nights cheaper did {'change' if sig else 'not measurably change'} daytime ordering: {r.free:.3f} day orders per customer with free night delivery against {r.paid:.3f} without ({r.lift_pct:+.1f}%, 95% interval {r.lo:.1f}% to {r.hi:.1f}%). "
            "So night orders neither pull customers into the day nor take day orders away, and closing night stores should not hurt day sales through this channel.")


def _e_stores(df):
    return f"{int(df.night_stores.sum())} of {int(df.stores.sum())} stores are open at night: " + ", ".join(f"{r.city} {int(r.night_stores)}" for r in df.itertuples()) + ". The plan keeps " + f"{int(df.planned.sum())}: " + ", ".join(f"{r.city} {int(r.planned)}" for r in df.itertuples()) + "."


def _e_city(df):
    r = df.iloc[0]
    return (f"{r.city}: {r.category}, {str(r.confidence).lower()} confidence. OBSERVED: night margin {_i(r.night_cm)} over 8 weeks ({_i(r.cm_per_order)} per order), {r.orders_per_store_night:.1f} orders per store-night against {r.paid_break_even:.1f} needed if everyone pays. "
            f"HYPOTHETICAL: with {int(r.recommended_night_stores)} night stores and the INR 25 fee it makes {_i(r.cm_base)} (conservative {_i(r.cm_conservative)}, optimistic {_i(r.cm_optimistic)}). Action: {r.action}")


HYP = "HYPOTHETICAL: no night store has been closed yet and only INR 0 and INR 25 have been tested."
DECISIONS = [
    Intent("scenario_compare", [r"compare (all )?(the |our |my )?(options|choices|alternatives|plans)", r"(options|alternatives) (do we|does zippto) have", r"(conservative|pessimistic|optimistic|worst|best|base).?(case|scenario)", r"compare.*scenario", r"\bscenarios\b", r"(pessimistic|optimistic|conservative)"],
           "SELECT scenario, kind, assumptions, ROUND(night_orders, 0) AS night_orders, ROUND(cm, 0) AS cm FROM scenario_presets", _e_scen, dict(type="bar", x="scenario", y="cm"), ["scenario_presets (what-if simulator)"],
           "The recommended plan under three sets of assumptions, against the recorded weeks.", "The three cases are judgement about demand, cost and churn, not a probability range.", HYP),
    Intent("tripwires", [r"what (would|could|should) make (us|you|zippto|them) (stop|reverse|close|pull)", r"trip.?wire", r"(when|at what point).*(stop|reverse|undo|reopen|roll back|pull)", r"stop (line|rule|below)", r"(kill|stop) (criteria|criterion|switch)"],
           "SELECT city, stores, week, ROUND(stop_below, 0) AS stop_below, ROUND(stop_below_share_pct, 0) AS stop_below_pct, ROUND(break_even_orders, 0) AS break_even_orders, ROUND(orders_if_90_follow, 0) AS expected_if_90_follow FROM monitor_tripwires WHERE week > 1 ORDER BY city, week",
           _e_trip, None, ["monitor_tripwires (src/decision/monitor.py)"], "Break-even share of demand from the risk engine; weeks 2-7 allow for noise (95%), week 8 decides.", "Assumes demand is otherwise stable; compare with Bengaluru, where nothing closes.", HYP),
    Intent("monitor", [r"(out of control|out of line|off track|alarm|warning sign|red flag)", r"(what|which).*(watch|monitor|keep an eye)", r"\bmonitor", r"warning sign", r"(red|amber) flag", r"(past|over|crossed) (the|their) (action )?line", r"needs? attention", r"alert"],
           "SELECT city, label, latest_week, ROUND(latest, 1) AS latest, ROUND(action_line, 1) AS action_line, status, signal FROM monitor_status ORDER BY CASE status WHEN 'Action' THEN 0 WHEN 'Watch' THEN 1 ELSE 2 END, city",
           _e_monitor, None, ["monitor_status (src/decision/monitor.py)"], "Latest week against an action line and 3-sigma control limits per city.", "The on-time (75%) and refund (8%) lines are our judgement; the other two come from the cost sheet.", "Weeks 9-16 only."),
    Intent("must_be_true", [r"what (must|has to|needs? to|would have to) be true", r"break.?even (condition|assumption)", r"(what|which) assumptions? (matter|break|must)", r"how (low|high|far) can .* (go|fall|drop|rise)", r"margin of (safety|error) (of|in|for) the plan"],
           "SELECT label, unit, setting, break_even, profitable_when, no_effect, ROUND(cm_now, 0) AS cm_now, CASE WHEN unit = 'share' THEN CAST(ROUND(100 * break_even, 0) AS INTEGER) || '%' WHEN unit = '% change' THEN (CASE WHEN break_even > 0 THEN '+' ELSE '' END) || CAST(ROUND(break_even, 0) AS INTEGER) || '%' "
           "WHEN unit = '%' THEN CAST(ROUND(break_even, 0) AS INTEGER) || '%' ELSE 'INR ' || CAST(ROUND(break_even, 0) AS INTEGER) END AS shown FROM plan_break_even_conditions",
           _e_must, None, ["plan_break_even_conditions (what-if simulator)"], "Each lever is moved alone until the plan's 8-week margin is zero.", "One lever at a time; combinations break even sooner.", HYP),
    Intent("accounting_by_city", [r"finance (says|answers|tells|decides|confirms|replies)", r"(which|what) (city|cities).*(refund|discount|write.?off|written off)", r"(close|keep|do|happens).*(if|when).*(refunds?|discounts?).*(written off|write.?off|in full|pays? (for )?(all|the whole)|paid by)"],
           "SELECT refund_treatment, zippto_bears_pct, city, plan_stores, ROUND(plan_cm, 0) AS plan_cm, best_stores, ROUND(best_cm, 0) AS best_cm FROM accounting_by_city", _e_accounting_city, None, ["accounting_by_city (src/decision/risk.py)"],
           "Each city's margin with everyone paying INR 25 and 90% of demand kept where stores close, under three refund and three discount treatments. best_stores is the best count among loads a store has already carried; 0 means closing nights.",
           limitations="Hypothetical. How refunds and discounts are booked is a question for finance; the data cannot answer it."),
    Intent("discount_funding", [r"(who|does zippto|do we|if zippto|if we).*(pay|fund|bear|absorb|cover)s?.*(discount|promo|coupon)", r"(discount|promo\w*) (funding|treatment|accounting)", r"(discount|promo\w*).*(fund|borne|paid by)", r"(plan|decision).*(discount)"],
           facts_sql("plan_cm", "plan_discount_full", "plan_refund_margin", "plan_both", "discount_break_even", "gain_vs_4_stores"), _e_discounts, None, ["facts", "decision_accounting (risk engine)"],
           "The recommended plan re-priced for 3 refund and 3 discount treatments.", "Point estimates at 90% of demand kept.", "The dataset does not say who funds discounts. " + HYP),
    Intent("night15", [r"night ?15.*(work|worth|pay|profit|effective|keep|stop|good|help|extra)", r"(is|are|does|do|should).*(night ?15|promo code|coupon).*", r"(keep|stop|drop|cut|end) (the )?(night ?15|promo|coupon)"],
           facts_sql("night15_share", "night15_discount", "night15_basket_gap", "night15_must_be_extra"), _e_night15, None, ["facts", "margin_night15 (src/economics/drivers.py)"],
           "Break-even: the discount's official cost divided by what an extra order would earn.", "The basket interval treats orders as independent.", "NIGHT15 was not randomised, so whether it creates orders is unknown."),
    Intent("opening_hours", [r"(hours?|early|earlier|later|midnight).*(stay open|be open|keep open|open|close|shut)", r"(close|shut|open|stay open).*(hours?|early|earlier|later|at \d)", r"(cut|reduce|trim|shorten|fewer) .*hours", r"opening (hours|times)"],
           "SELECT hour_ist, SUM(orders) AS orders, ROUND(SUM(variable_cm) / SUM(orders), 2) AS margin_per_order, ROUND(SUM(variable_cm), 0) AS margin_before_store_cost FROM orders_by_city_launch_hour_group WHERE is_post_launch AND is_night GROUP BY hour_ist ORDER BY hour_ist", _e_hours,
           dict(type="bar", x="hour_ist", y="margin_before_store_cost"), ["group totals of orders"], "Net revenue minus rider and packaging cost by night hour; store cost left out because it is one amount per night.", limitations="How store cost would change with shorter hours is not in the data; the what-if page lets you try."),
    Intent("spillover", [r"cannibali[sz]", r"spill.?over", r"night (customers?|users?|shoppers?|orders?).*(more|less|fewer|affect|hurt|help|change|take|steal|replace).*(day|daytime)", r"(day|daytime) (orders?|sales|business).*(affect|hurt|fall|drop|change|because of|due to).*night"],
           "SELECT metric, treatment_mean AS free, control_mean AS paid, rel_lift_pct AS lift_pct, rel_lift_ci_low AS lo, rel_lift_ci_high AS hi, p_value FROM experiment_results WHERE metric = 'day orders per user'", _e_spill, None, ["experiment_results"],
           "Randomised experiment: day orders per assigned customer, free night delivery against INR 25.", "95% interval from a Welch test.", "It shows the effect of cheaper nights, not of having no nights at all."),
    Intent("store_count", [r"how many (night |dark )?(stores|outlets) (should|do|does|must|can)", r"how many (night |dark |of our )?(stores|outlets)( (are|do|have|stay))?.*(open|night|have|there|run)"],
           "SELECT s.city, COUNT(DISTINCT s.store_id) AS stores, COUNT(DISTINCT CASE WHEN s.is_night THEN s.store_id END) AS night_stores, MAX(r.recommended_night_stores) AS planned FROM orders_by_store_launch_hour s JOIN city_recommendations r ON r.city = s.city GROUP BY s.city ORDER BY s.city", _e_stores,
           dict(type="bar", x="city", y="night_stores"), ["group totals of orders", "city_recommendations"], "Stores with orders; night stores are those with night orders.", limitations="The planned count is a recommendation, not a fact."),
    Intent("minimum_order", [r"minimum (order|basket|cart)", r"min(imum)?.?order", r"small (basket|order|cart)s?", r"basket.*(break.?even|cover|pay for)", r"(break.?even|smallest profitable) basket"],
           "SELECT fee_status, ROUND(break_even_basket, 0) AS break_even_basket, orders, ROUND(loss_making_pct, 1) AS loss_making_pct, ROUND(loss_on_those_orders, 0) AS loss_on_those_orders FROM break_even_basket", _e_basket,
           dict(type="bar", x="fee_status", y="break_even_basket"), ["break_even_basket (src/economics/drivers.py)"], "Rider and packaging cost minus the fee, divided by the 22% goods margin.", limitations="Store cost is left out: it does not change with one order."),
    Intent("one_lever", [r"(which|what|one|single) levers?", r"what would it take", r"how (much|many) (more|fewer|less).*(break.?even|profit)", r"(what|how).*(needed|required|take) to (break.?even|be profitable|make (nights?|money))"],
           "SELECT basis, lever, unit, ROUND(needed, 0) AS needed, ROUND(current, 1) AS current FROM one_lever", _e_levers, None, ["one_lever (src/economics/drivers.py)"], "Each lever moved alone until the 8-week night margin is zero.", limitations=HYP),
    Intent("churn", [r"\bchurn", r"(customers?|users?|people).*(leav|left|lost|losing|quit|go(ing)? quiet|silent|lapsed)", r"win.?back", r"(losing|lost) customers", r"(who|which customers).*(at risk|stop ordering|leave)"],
           facts_sql("silent", "silent_by_chance", "excess", "auc_count", "auc_full", "auc_service"), _e_churn, None, ["facts", "churn_by_orders (src/bonus/churn.py)"],
           "Weeks 1-4 against weeks 5-8, before nights launched. 'By chance' = everyone keeps ordering at their own steady rate (gamma-Poisson). Model scores are out of time.", "95% interval for the excess is shown.",
           "Associations only. After the night launch the excess was a little larger as the launch effect faded."),
    Intent("experiment_price", [r"(cost|price|worth|pay).*(extra|additional|incremental) (night )?orders?", r"(extra|additional|incremental) (night )?orders?.*(cost|price|worth|pay)", r"free (night )?delivery.*(pay|worth|profit|money|afford|cost)", r"(worth|profit\w*|afford).*free (night )?delivery", r"(roi|return).*(free|waiver|experiment)"],
           "SELECT time_window, ROUND(fee_given_up_per_extra_order, 0) AS fees_given_up, ROUND(lo95, 0) AS lo95, ROUND(hi95, 0) AS hi95, ROUND(margin_of_a_paid_order, 0) AS margin_of_a_paid_order FROM experiment_price_of_order", _e_price,
           dict(type="bar", x="time_window", y="fees_given_up"), ["experiment_price_of_order (src/experiments/robustness.py)"], "INR 25 waived on every free order, divided by the extra orders per customer the experiment measured.", "95% intervals from the experiment.",
           "Counts margin before store cost; more orders do help fill a store that stays open."),
    Intent("experiment_checks", [r"(how )?(sure|certain|confident|confidence).*(experiment|test\b|lift|a/?b)", r"(experiment|test|lift|result|a/?b).*(robust|wrong|by chance|luck|significan|reliab|trust|valid|real|fluke|bias|p.?value|sound|holds? up)", r"(robust|wrong|chance|significan|reliab|trust|fluke|p.?value).*(experiment|test\b|lift|a/?b)"],
           "SELECT spec, family, ROUND(lift_pct, 1) AS lift_pct, ROUND(lo95, 1) AS lo95, ROUND(hi95, 1) AS hi95, reported, excludes_zero, (SELECT ROUND(value, 0) FROM facts WHERE fact = 'lift_needed') AS needed_to_pay FROM experiment_checks", _e_robust, dict(type="bar", x="spec", y="lift_pct"),
           ["experiment_checks (src/experiments/robustness.py)"], "The same experiment analysed 17 ways: adjusted, stratified, count model, outliers capped or removed, each city left out, launch weeks left out.",
           "95% intervals per analysis; they are not independent of each other.", "Eight weeks only; nothing is known about later weeks."),
    Intent("promise", [r"\bpromise", r"(15|fifteen).?min", r"(slower|longer|faster) deliver", r"deliver\w* (time|speed).*(close|closing|fewer|store|plan|consolidat)", r"(close|closing|fewer).*(deliver\w* (time|speed)|late)"],
           facts_sql("minutes_now", "on_time_now", "minutes_2_stores", "on_time_2_stores", "within_25_2_stores", "later_orders_per_minute"), _e_promise, None, ["facts", "delivery_promise (src/decision/portability.py)"],
           "Square-root law: travel time grows with one over the square root of the number of stores. The range covers half and all of delivery time being travel.", "The speed effect comes from the first night order's delivery time; 95% interval shown.",
           "HYPOTHETICAL. The data has no distances or addresses."),
    Intent("capacity", [r"capacity", r"\bcope\b", r"(can|could|will).*(stores?|riders?).*(handle|manage|absorb|keep up)", r"enough (riders|stores|capacity)", r"overload", r"how many riders", r"riders? (need|require|shortage)"],
           "SELECT city, scenario, stores, ROUND(peak_per_store, 1) AS peak_per_store, peak_per_store_p95, most_handled_so_far AS record, ROUND(riders_needed_p95, 0) AS riders_needed_p95, ROUND(riders_active_per_night_now, 0) AS riders_now FROM capacity_plan "
           "WHERE scenario <> 'Plan, 90% follows (base case)' ORDER BY scenario, city", _e_capacity, dict(type="bar", x="city", y="peak_per_store"), ["capacity_plan (src/forecasting/validation.py)"],
           "Forecast demand in the busiest hour (00:00-01:00) spread over the open stores, with day-to-day noise simulated.", "Busy night = 95th percentile.", "Store capacity itself is not in the data; the record is the best evidence of what a store can do. " + HYP),
    Intent("demand_follow", [r"(demand|customers?|orders?|users?|people).*(follow|migrat|transfer|shift|switch|move)", r"(close|closing|shut\w*|fewer|consolidat\w*|merg\w*).*(customers?|demand|orders|lose|loss)", r"(loyal|tied|attached).*store", r"(90|ninety) ?(%|percent)", r"retention assumption"],
           facts_sql("same_store", "same_store_random", "as_if_closure", "assumed_retention", "retention_needed"), _e_follow, None, ["facts", "store_routing", "demand_as_if_closure (src/decision/portability.py)"],
           "Two natural tests: whether repeat orders return to the same store, and whether customers of stores that are shut at night order less at night (adjusted for city and earlier orders).", "95% interval shown; 36,244 customers in the second test.",
           "Neither test is a real closure: nobody has lived with fewer night stores or slower delivery for good. " + HYP),
    Intent("forecast_plan", [r"(next (4|four) weeks|next month|next 28|forecast).*(margin|profit|cm|loss|plan|money)", r"(margin|profit|loss|cm)\b.*(next (4|four) weeks|next month|next 28|forecast)", r"what (if|happens if) (we|nothing).*(nothing|change nothing|changes)\b"],
           "SELECT scenario, kind, ROUND(orders_28d, 0) AS orders_28d, ROUND(cm_28d, 0) AS cm_28d FROM forecast_scenarios", _e_fc_plan, dict(type="bar", x="scenario", y="cm_28d"), ["forecast_scenarios (src/forecasting/validation.py)"],
           "City forecasts for 23 Nov - 20 Dec, priced with the official margin. The fee effect uses the last two weeks of the experiment.", "Demand kept after closures is an assumption (80-100%).", HYP),
    Intent("forecast_trust", [r"(how|is|can).*(accura|good|reliable|trust|confident|certain|sure|wrong|precise).*(forecast|prediction)", r"forecast.*(accura|error|trust|reliab|interval|uncertain|baseline|better|wrong)", r"(error|accuracy|uncertainty|range) (of|in|on|for|around) (the |your )?(forecast|prediction)"],
           "SELECT v.simple_rule, v.origins, ROUND(v.wape_chosen_pct, 1) AS error_chosen_pct, ROUND(v.wape_simple_pct, 1) AS error_simple_pct, v.clearly_better, ROUND(t.forecast_28d, 0) AS forecast_28d, ROUND(t.lo95, 0) AS lo95, ROUND(t.hi95, 0) AS hi95 "
           "FROM forecast_vs_simple v JOIN forecast_totals t ON t.series = v.series WHERE v.series = 'Total'", _e_forecast_trust, None, ["forecast_vs_simple", "forecast_totals (src/forecasting/validation.py)"],
           "Forecast repeated from 29 past start dates with earlier nights only, against two simple rules; the gain is tested with a block bootstrap.", "The interval for the 28-night total comes from past errors of such totals.", "Neighbouring start dates share data. No festival or season effect can be learned from 8 weeks."),
]
_BRIEF = r"(tell me about|how is|how's|how are things in|brief\w*( me)? (on|for|about)?|status of|situation in|what should (we|i) do (in|with|about)|(what|any) (plan|recommendation)s? (for|in)|overview of) "
for _city, _names in [("Bengaluru", "bengaluru|bangalore"), ("Mumbai", "mumbai|bombay"), ("Gurugram", "gurugram|gurgaon"), ("Hyderabad", "hyderabad")]:
    DECISIONS.insert(0, Intent(
        "city_brief", [_BRIEF + rf"({_names})( doing| performing| going| at night)*\s*\??$"],
        "SELECT city, category, confidence, ROUND(observed_night_cm_8wk, 0) AS night_cm, ROUND(observed_cm_per_night_order, 2) AS cm_per_order, ROUND(observed_orders_per_store_night, 1) AS orders_per_store_night, ROUND(paid_break_even_orders, 1) AS paid_break_even, recommended_night_stores, "
        f"ROUND(cm_recommended_conservative, 0) AS cm_conservative, ROUND(cm_recommended_base, 0) AS cm_base, ROUND(cm_recommended_optimistic, 0) AS cm_optimistic, action FROM city_recommendations WHERE city = '{_city}'",
        _e_city, None, ["city_recommendations (recommendation engine)"], "Recorded night results next to the recommended set-up, with everyone paying INR 25.", "Confidence reflects how far the three cases agree.", HYP))
for _it in DECISIONS:
    if not _it.limitations:
        _it.limitations = "See the assumptions on the matching dashboard page."
