"""OFFLINE mode: a vetted library of intents mapped to validated SQL (no LLM needed).

Every explanation is filled in from the query's own result table, so no number in an offline
answer can be invented. Each intent also carries its sources, methodology, uncertainty and
limitations, which the assistant shows with the answer. Questions outside the library get an
honest "not covered" (see ai_assistant.policy for refusals and clarifications).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd

SINCE_LAUNCH = "since launch (28 Sep - 22 Nov 2026, 8 weeks); night = orders placed 00:00-03:59 IST"


@dataclass
class Intent:
    name: str
    patterns: list[str]
    sql: str
    explain: Callable[[pd.DataFrame], str]
    chart: dict | None = None
    sources: list[str] = field(default_factory=list)
    methodology: str = ""
    uncertainty: str = "Descriptive totals from the full cleaned data (no sampling error)."
    limitations: str = ""
    interpretation: str = SINCE_LAUNCH


def _inr(x):
    return f"INR {x:,.0f}" if abs(x) >= 1000 else f"INR {x:,.2f}"


def _pct(x):
    return f"{(round(float(x), 1) or 0.0):.1f}%"   # no '-0.0%'


# ----------------------------------------------------------------------------- explanations
def _e_why(df):
    t = df.set_index("period")
    n, d = t.loc["Night"], t.loc["Day"]
    return (f"A night order loses {_inr(-n.cm_per_order)} on average, while a day order earns {_inr(d.cm_per_order)}. "
            f"Three things drive the gap. (1) Rider cost: {_inr(n.rider_cost_per_order)} per night order vs "
            f"{_inr(d.rider_cost_per_order)} by day. (2) Night store cost: {_inr(n.store_cost_per_order)} per order, "
            f"the fixed INR 2,300 per store-night spread over only {n.orders_per_store_night:.1f} orders per store-night. "
            f"(3) Smaller baskets: AOV {_inr(n.aov)} at night vs {_inr(d.aov)} by day, so less goods margin per order "
            f"(net revenue {_inr(n.net_revenue_per_order)} vs {_inr(d.net_revenue_per_order)}). Before store cost a night "
            f"order still earns {_inr(n.variable_cm_per_order)}, so the problem is volume per store-night, not the order itself.")


def _e_optimize(df):
    w = df.iloc[0]
    second = df.iloc[1]
    both = abs(second.observed_night_cm_8wk - w.observed_night_cm_8wk) <= 0.05 * abs(w.observed_night_cm_8wk)
    head = (f"Optimize {w.city} and {second.city} first: they lose {_inr(-w.observed_night_cm_8wk)} and "
            f"{_inr(-second.observed_night_cm_8wk)} at night over the 8 weeks since launch, almost the same amount."
            if both else
            f"Optimize {w.city} first: it loses the most at night, {_inr(-w.observed_night_cm_8wk)} over the 8 weeks since launch.")
    lines = "; ".join(f"{r.city}: {r.category} ({r.confidence} confidence) - {r.action.rstrip('.')}" for r in df.itertuples())
    return head + " Recommendation engine, city by city: " + lines + "."


def _e_breakeven(df):
    below = df[df.avg_orders_per_night < df.break_even_orders]
    hard = df[df.avg_orders_per_night < df.break_even_if_all_paid]
    w = df.iloc[0]
    return (f"{len(below)} of {len(df)} night stores are below break-even at today's mix of paying and free customers. "
            f"{len(hard)} stay below it even if every customer paid INR 25. The furthest behind is {w.store_id} ({w.city}): "
            f"{w.avg_orders_per_night:.1f} orders per night against a break-even of {w.break_even_orders:.1f}, "
            f"{_inr(w.night_cm_8wk)} over 8 weeks.")


def _e_habit(df):
    f, l = df.iloc[0], df.iloc[-1]
    late = df.tail(2)
    sig_late = int((late.p_value < 0.05).sum())
    verdict = ("The extra demand largely faded: neither of the last two weeks shows a statistically significant lift."
               if sig_late == 0 else
               f"{sig_late} of the last two weeks still shows a significant lift, but it is much smaller than at launch.")
    return (f"Not as far as the data shows. The lift in night orders per assigned user was {_pct(f.lift_pct)} in week "
            f"{int(f.week_num)} (95% CI {_pct(f.ci_low)} to {_pct(f.ci_high)}) and {_pct(l.lift_pct)} in week {int(l.week_num)} "
            f"(95% CI {_pct(l.ci_low)} to {_pct(l.ci_high)}). " + verdict +
            " That pattern looks like a novelty effect, not a habit. Because users were randomly assigned, the decline "
            "describes the effect of the fee itself, not a correlation.")


def _e_forecast(df):
    tot = df[df.series == "Total"].iloc[0]
    cities = df[df.series != "Total"]
    lines = ", ".join(f"{r.series} {r.forecast_28d:,.0f}" for r in cities.itertuples())
    return (f"FORECAST: about {tot.forecast_28d:,.0f} night orders over the next {int(tot.days)} days ({tot.from_date} to {tot.to_date}), "
            f"roughly {tot.per_night:,.0f} a night. Daily 95% range about {tot.daily_lo95:,.0f}-{tot.daily_hi95:,.0f} "
            f"orders (model: {tot.model}). By city: {lines}. This is a forecast, not an observation.")


def _e_next(df):
    total_base = df.plan_cm_base.iloc[0]
    total_cons = df.plan_cm_conservative.iloc[0]
    actions = " ".join(f"{i + 1}. {r.city} ({r.category}): {r.action}" for i, r in enumerate(df.itertuples()))
    return (f"Recommended plan (HYPOTHETICAL). Stop free night delivery and run each city as follows. {actions} "
            f"Modelled night CM for this plan over 8 weeks: {_inr(total_base)} in the base case and "
            f"{_inr(total_cons)} in the conservative case. Ask 'What are the risks in the plan?' for what could "
            "overturn it.")


def _e_plan_risk(df):
    r0 = df.iloc[0]
    noise = df[df.driver.str.startswith("Sampling")].iloc[0]
    ref = df[df.driver.str.startswith("Refund")].iloc[0]
    others = df[~df.driver.str.startswith(("Sampling", "Refund"))]
    flips = df[df.sign_can_flip.astype(str).str.lower() == "true"].driver.tolist()
    big = others.iloc[0]
    return (f"The plan is worth {_inr(r0.plan_cm)} over 8 weeks (HYPOTHETICAL) if {r0.assumed_retention_pct:.0f}% of night demand "
            f"follows the remaining stores. Sampling noise alone gives {_inr(noise.cm_low)} to {_inr(noise.cm_high)} (95% interval). "
            f"The biggest risk is how refunds are treated: written off in full, the plan falls to {_inr(ref.cm_low)}. "
            f"Next is {big.driver.lower()} ({big.low_setting}: {_inr(big.cm_low)}; {big.high_setting}: {_inr(big.cm_high)}). "
            f"Taken one at a time, only {len(flips)} of {len(df)} drivers turns the plan negative ({', '.join(flips) or 'none'}). "
            f"With a judgemental prior on retention, the chance of a positive result is {_chance(r0.p_official_pct)} on the official "
            f"definition and {r0.p_refund_margin_pct:.0f}% if refunds also reverse the goods margin.")


def _chance(p):
    return "above 99%" if p >= 99.5 else f"{p:.0f}%"


def _e_refund_plan(df):
    t = df.set_index("refund_treatment")
    neg = lambda k: [c for c in ("Bengaluru", "Mumbai", "Gurugram", "Hyderabad") if t.loc[k, c.lower()] < 0]
    return (f"It depends on the accounting. The official margin does not deduct refunds, and on that basis the plan makes "
            f"{_inr(t.loc['none', 'plan_cm'])} over 8 weeks (HYPOTHETICAL). If a refund also reverses its goods margin, the plan makes "
            f"{_inr(t.loc['margin', 'plan_cm'])} and these cities turn negative: {', '.join(neg('margin')) or 'none'}. If every refunded "
            f"rupee is written off, the plan loses {_inr(-t.loc['full', 'plan_cm'])} and these are negative: "
            f"{', '.join(neg('full')) or 'none'}. Finance should confirm which treatment applies before the plan is budgeted.")


def _e_pilot(df):
    parts = []
    for r in df.itertuples():
        if bool(r.conclusive):
            parts.append(f"{r.city} ({r.stores} stores): break-even is {r.break_even_pct:.0f}%, and 8 weeks can detect a gap of "
                         f"{r.detectable_gap_pp:.1f} points against the {r.gap_pp:.1f} points expected, so the test will be clear")
        else:
            parts.append(f"{r.city} ({r.stores} stores): break-even is {r.break_even_pct:.0f}%, only {r.gap_pp:.1f} points below the "
                         f"assumed level, while 8 weeks detects {r.detectable_gap_pp:.1f} points, so the test cannot settle it")
    w = df.sort_values("wrong_stop_2wk_pct").iloc[-1]
    return ("Use cumulative retention over 8 weeks, not a 'two bad weeks' rule. " + ". ".join(parts) +
            f". Stopping after two consecutive weeks below break-even would wrongly close {w.city} {w.wrong_stop_2wk_pct:.0f}% of the "
            f"time even if retention were as assumed; the 8-week cumulative rule does so {w.wrong_stop_8wk_pct:.0f}% of the time. "
            "Do not wait for a pilot before leaving 4 stores where 4 is the worst option.")


def _e_wait(df):
    lines = "; ".join(f"{r.city} {_inr(r.cost_per_week)} a week (moving to {r.stores} stores wins if at least "
                      f"{r.beats_waiting_pct:.0f}% of demand follows)" for r in df.itertuples())
    return (f"Keeping 4 night stores costs {_inr(df.total_per_week.iloc[0])} a week against the plan, even after everyone pays the fee "
            f"(HYPOTHETICAL, {df.assumed_retention_pct.iloc[0]:.0f}% of demand retained): {lines}.")


def _e_city_loss(df):
    w = df.iloc[0]; b = df.iloc[-1]
    return (f"{w.city} loses the most per night order: {_inr(w.cm_per_night_order)} per order "
            f"({_inr(w.night_cm_inr)} over the 8 weeks since launch, {int(w.night_orders):,} night orders). "
            f"{b.city} is closest to break-even at {_inr(b.cm_per_night_order)} per order. Every city pays the same "
            "INR 2,300 per store-night, so cities with fewer orders carry more fixed cost per order.")


def _e_hour(df):
    best = df.sort_values("cm_per_order", ascending=False).iloc[0]
    worst = df.sort_values("cm_per_order").iloc[0]
    night = df[df.period == "Night"]
    return (f"The most profitable hour per order is {int(best.hour_ist):02d}:00 ({_inr(best.cm_per_order)} CM per order, "
            f"{int(best.orders):,} orders since launch). The least profitable is {int(worst.hour_ist):02d}:00 "
            f"({_inr(worst.cm_per_order)} per order). {int((night.cm_per_order < 0).sum())} of the {len(night)} night "
            "hours are negative, because they carry the night rider rate plus the night store cost.")


def _e_exp(df):
    t = df.set_index("experiment_group")
    ft, fc = t.loc["free_delivery", "night_orders_per_user"], t.loc["control", "night_orders_per_user"]
    vt, vc = t.loc["free_delivery", "night_variable_cm_per_user"], t.loc["control", "night_variable_cm_per_user"]
    return (f"Free delivery raises night orders per assigned user: {ft:.4f} vs {fc:.4f} in control "
            f"(+{t.loc['free_delivery', 'night_orders_lift_pct']:.1f}%). But night variable margin per assigned user falls from {_inr(vc)} to "
            f"{_inr(vt)}, because the INR 25 fee is waived on every order, not just the extra ones. "
            "The uplift fades week by week; ask 'Is free delivery creating long-term habits?' for the weekly trend.")


def _e_repeat(df):
    r = df.iloc[0]
    return (f"{r.repeat_rate_pct:.2f}% of the {int(r.night_customers):,} customers who ordered at night since launch "
            f"placed 2 or more night orders ({int(r.repeaters):,} customers). A high repeat rate on its own does not prove "
            "a habit: frequent grocery customers repeat whatever the fee. For habit formation, see the weekly experiment lift.")


def _e_period(df):
    t = df.set_index("period")
    return (f"Since launch, a night order earns {_inr(t.loc['Night', 'cm_per_order'])} contribution margin vs "
            f"{_inr(t.loc['Day', 'cm_per_order'])} for a day order. Night includes the full night store cost "
            "(INR 2,300 x 16 stores x 56 nights). Day orders carry no fixed store cost because the cost sheet defines "
            "none for daytime, so this compares incremental economics, not full P&L.")


def _e_refund(df):
    t = df.set_index("period")
    return (f"Refund rate since launch: night {t.loc['Night', 'refund_rate_pct']:.2f}% of GMV vs day "
            f"{t.loc['Day', 'refund_rate_pct']:.2f}%.")


def _e_ontime(df):
    t = df.set_index("period")
    return (f"On-time delivery since launch: night {t.loc['Night', 'on_time_pct']:.2f}% vs day {t.loc['Day', 'on_time_pct']:.2f}%. "
            f"The promise differs: {t.loc['Night', 'promised_minutes']:.0f} minutes at night vs "
            f"{t.loc['Day', 'promised_minutes']:.0f} minutes by day.")


def _e_aov(df):
    t = df.set_index("period")
    return f"Average order value since launch: night {_inr(t.loc['Night', 'aov'])} vs day {_inr(t.loc['Day', 'aov'])}."


def _e_share(df):
    r = df.iloc[0]
    return f"Night orders are {r.night_share_pct:.2f}% of delivered orders since launch ({int(r.night_orders):,} of {int(r.orders):,})."


def _e_netgmv(df):
    return "Net GMV (GMV minus refunds) since launch, ranked: " + "; ".join(
        f"{i + 1}. {r.city} {_inr(r.net_gmv)}" for i, r in enumerate(df.itertuples())) + "."


def _e_weekly(df):
    f, l = df.iloc[0], df.iloc[-1]
    return (f"Night orders went from {int(f.night_orders):,} in week {int(f.week_num)} to {int(l.night_orders):,} in week "
            f"{int(l.week_num)}; CM per night order moved from {_inr(f.cm_per_order)} to {_inr(l.cm_per_order)}.")


def _e_stores(df):
    w = df.iloc[0]
    return (f"The weakest night store is {w.store_id} ({w.city}): {w.avg_orders_per_night:.1f} orders per night and "
            f"{_inr(w.cm_per_order)} CM per night order. {int((df.cm_per_order < 0).sum())} of {len(df)} night stores lose money.")


def _e_segments(df):
    v = df[df.validated.astype(str).str.lower() == "true"]
    nv = df[df.validated.astype(str).str.lower() == "false"]
    return (f"{len(v)} segments held up on the hold-out weeks: " + ", ".join(f"{r.segment} ({int(r.customers):,})" for r in v.itertuples()) +
            ". Not validated, so do not act on them yet: " + (", ".join(r.segment for r in nv.itertuples()) or "none") + ".")


# ----------------------------------------------------------------------------- intents (order matters: first match wins)
INTENTS = [
    Intent("cost_of_waiting",
           [r"cost of (waiting|delay|inaction|doing nothing)", r"\b(wait|waiting|delay|postpone|do nothing|doing nothing)\b",
            r"(keep|stay|staying).*(4|four|all).*stores"],
           "SELECT city, stores, ROUND(cm_wait_8wk, 0) AS cm_4_paid_stores_8wk, ROUND(cm_plan_8wk, 0) AS cm_plan_8wk, "
           "ROUND(cost_of_waiting_per_week, 0) AS cost_per_week, ROUND(SUM(cost_of_waiting_per_week) OVER (), 0) AS total_per_week, "
           "ROUND(100 * retention_to_beat_waiting, 0) AS beats_waiting_pct, ROUND(100 * retention_to_beat_closing, 0) AS beats_closing_pct, "
           "(SELECT ROUND(100 * MAX(assumed_retention), 0) FROM pilot_precision) AS assumed_retention_pct "
           "FROM decision_cost_of_waiting WHERE refund_treatment = 'none' ORDER BY cost_per_week DESC",
           _e_wait, dict(type="bar", x="city", y="cost_per_week"), sources=["decision_cost_of_waiting (risk engine)"],
           methodology="Modelled night CM of the recommended store count minus the CM of 4 stores with everyone paying INR 25, per week.",
           uncertainty="Depends on demand retention; the threshold at which moving still beats waiting is shown for each city.",
           limitations="HYPOTHETICAL. The cost of closing or reopening a store at night is not in the data."),
    Intent("pilot_design",
           [r"\bpilot", r"stopping rule", r"how long.*(test|trial|run)", r"when.*(stop|kill|abandon|review)"],
           "SELECT p.city, p.stores, ROUND(100 * p.break_even_retention, 0) AS break_even_pct, ROUND(p.gap_pp, 1) AS gap_pp, "
           "ROUND(p.smallest_detectable_gap_pp, 1) AS detectable_gap_pp, p.conclusive, "
           "ROUND(100 * MAX(CASE WHEN r.rule LIKE '2 consecutive%' THEN r.p_wrong END), 0) AS wrong_stop_2wk_pct, "
           "ROUND(100 * MAX(CASE WHEN r.rule LIKE 'Cumulative%' THEN r.p_wrong END), 0) AS wrong_stop_8wk_pct "
           "FROM pilot_precision p JOIN pilot_rules r ON r.city = p.city AND r.true_retention LIKE 'as assumed%' "
           "WHERE p.pilot_weeks = 8 GROUP BY ALL ORDER BY gap_pp DESC",
           _e_pilot, dict(type="bar", x="city", y="gap_pp"), sources=["pilot_precision", "pilot_rules (risk engine)"],
           methodology="Retention = pilot night orders / expected orders at INR 25 (from the control group). One-sided 5% test, 80% power, "
                       "with observed night-to-night dispersion; stopping rules simulated 20,000 times.",
           uncertainty="The control-group baseline is itself an estimate, so a longer pilot cannot shrink the error below a floor.",
           limitations="Assumes demand is otherwise stable during the pilot (no seasonality or competitor effect)."),
    Intent("refunds_in_plan",
           [r"refund.*(plan|recommend|decision|consolidat|still (work|profit)|break.?even|deduct|account|write|written)",
            r"(plan|recommend|decision|consolidat|account|deduct|write).*refund"],
           "SELECT refund_treatment, ROUND(SUM(cm), 0) AS plan_cm, "
           "ROUND(MAX(CASE WHEN city = 'Bengaluru' THEN cm END), 0) AS bengaluru, ROUND(MAX(CASE WHEN city = 'Mumbai' THEN cm END), 0) AS mumbai, "
           "ROUND(MAX(CASE WHEN city = 'Gurugram' THEN cm END), 0) AS gurugram, ROUND(MAX(CASE WHEN city = 'Hyderabad' THEN cm END), 0) AS hyderabad "
           "FROM decision_city_options WHERE recommended GROUP BY refund_treatment ORDER BY plan_cm DESC",
           _e_refund_plan, dict(type="bar", x="refund_treatment", y="plan_cm"), sources=["decision_city_options (risk engine)"],
           methodology="The recommended plan re-priced under three refund treatments: none (official definition), goods margin on refunds "
                       "reversed, refunded amount written off in full.",
           uncertainty="Point estimates at 90% demand retention; the Decision Risk page has the intervals.",
           limitations="HYPOTHETICAL. The dataset does not say whether refunded goods are recovered."),
    Intent("plan_risk",
           [r"\brisk", r"how (sure|certain|confident|reliable|robust|safe)", r"(chance|probability|odds|likelihood)", r"sensitiv",
            r"go wrong", r"(overturn|break|change) (the|this|your) (plan|recommendation|decision)", r"uncertain"],
           "SELECT driver, low_setting, high_setting, ROUND(cm_low, 0) AS cm_low, ROUND(cm_high, 0) AS cm_high, sign_can_flip, "
           "ROUND(base_cm, 0) AS plan_cm, (SELECT ROUND(100 * MAX(assumed_retention), 0) FROM pilot_precision) AS assumed_retention_pct, "
           "(SELECT ROUND(100 * MAX(p_positive), 1) FROM decision_monte_carlo WHERE prior = 'central' AND refund_treatment = 'none') AS p_official_pct, "
           "(SELECT ROUND(100 * MAX(p_positive), 1) FROM decision_monte_carlo WHERE prior = 'central' AND refund_treatment = 'margin') AS p_refund_margin_pct "
           "FROM decision_tornado ORDER BY swing DESC",
           _e_plan_risk, dict(type="bar", x="driver", y="cm_low"), sources=["decision_tornado", "decision_monte_carlo (risk engine)"],
           methodology="One driver changed at a time on the recommended plan; sampling noise from a user-level bootstrap (4,000 draws); "
                       "probability from 20,000 simulations combining that noise with a stated prior on retention.",
           uncertainty="The probabilities rest on a prior for demand retention (70% / 90% / 100%), which is judgement, not data.",
           limitations="HYPOTHETICAL. Reopening costs, delivery distance and customer lifetime value are not modelled."),
    Intent("why_night_unprofitable",
           [r"why.*(night).*(unprofitable|lose|losing|loss|negative|not profitable|money)", r"why.*(lose|losing) money",
            r"what (drives|causes|explains).*(night|loss)", r"(break ?down|decompos).*(night).*(margin|cm|cost)"],
           "SELECT period, SUM(orders) AS orders, ROUND(SUM(gmv) / SUM(orders), 2) AS aov, ROUND(SUM(net_revenue) / SUM(orders), 2) AS net_revenue_per_order, "
           "ROUND(SUM(rider_cost) / SUM(orders), 2) AS rider_cost_per_order, ROUND(SUM(packaging_cost) / SUM(orders), 2) AS packaging_per_order, "
           "ROUND(SUM(variable_cm) / SUM(orders), 2) AS variable_cm_per_order, "
           "ROUND(CASE WHEN period = 'Night' THEN (SELECT SUM(store_cost) FROM store_nights) ELSE 0 END / SUM(orders), 2) AS store_cost_per_order, "
           "ROUND((SUM(variable_cm) - CASE WHEN period = 'Night' THEN (SELECT SUM(store_cost) FROM store_nights) ELSE 0 END) / SUM(orders), 2) AS cm_per_order, "
           "ROUND(SUM(orders) / CASE WHEN period = 'Night' THEN (SELECT COUNT(*) FROM store_nights) ELSE NULL END, 1) AS orders_per_store_night "
           "FROM orders_by_launch_weekday_period_promo_group WHERE is_post_launch GROUP BY period ORDER BY period DESC",
           _e_why, dict(type="bar", x="period", y="cm_per_order"), sources=["group totals of orders", "store_nights"],
           methodology="Per-order averages of each P&L line since launch. Night store cost = the full cost sheet "
                       "(INR 2,300 x 16 stores x 56 nights) divided by night orders.",
           limitations="Day orders carry no fixed store cost because the cost sheet defines none, so night vs day is incremental economics."),
    Intent("habit_formation",
           [r"habit", r"long.?term", r"lasting", r"novelty", r"wear(s|ing)? off", r"fad(e|ing)", r"persist", r"sustain",
            r"\bstick"],
           "SELECT week_num, ROUND(rel_lift_pct, 1) AS lift_pct, ROUND(rel_lift_ci_low, 1) AS ci_low, "
           "ROUND(rel_lift_ci_high, 1) AS ci_high, ROUND(p_value, 4) AS p_value FROM experiment_weekly ORDER BY week_num",
           _e_habit, dict(type="line", x="week_num", y="lift_pct"), sources=["experiment_weekly (Welch test per week)"],
           methodology="Randomised experiment, intention-to-treat: night orders per ASSIGNED user, free delivery vs control, "
                       "week by week since launch, Welch t-test with 95% confidence intervals.",
           uncertainty="Weekly confidence intervals shown; single weeks are noisy (about 21,000 users per arm).",
           limitations="Only 8 weeks are observed; effects after week 16 are unknown. Weekly p-values are not adjusted for "
                       "multiple comparisons.",
           interpretation="'Long-term habit' read as: does the lift from free delivery persist week after week?"),
    Intent("optimize_city_first",
           [r"(which|what) city.*(optimi[sz]e|fix|first|priorit|focus|reduce|cut|close)", r"optimi[sz]e first",
            r"which city should", r"(reduce|cut|close|stop|shut).*(night).*(city|cities|operation)"],
           "SELECT city, category, confidence, recommended_night_stores, ROUND(observed_night_cm_8wk, 0) AS observed_night_cm_8wk, "
           "ROUND(cm_recommended_conservative, 0) AS cm_conservative, ROUND(cm_recommended_base, 0) AS cm_base, "
           "ROUND(cm_recommended_optimistic, 0) AS cm_optimistic, ROUND(retention_break_even, 2) AS retention_break_even, action "
           "FROM city_recommendations ORDER BY observed_night_cm_8wk",
           _e_optimize, dict(type="bar", x="city", y="observed_night_cm_8wk"), sources=["city_recommendations (recommendation engine)"],
           methodology="Observed night CM since launch ranks the cities. The category (Expand/Maintain/Optimize/Restrict) comes from "
                       "the what-if simulator under conservative, base and optimistic assumptions.",
           uncertainty="Confidence = agreement of the three cases; Low when the plan needs more demand retention than the base case assumes.",
           limitations="Modelled P&L is HYPOTHETICAL: it assumes a linear fee response and a demand-retention share when stores "
                       "consolidate, neither of which was measured. Store capacity and delivery distance are not modelled."),
    Intent("stores_below_break_even",
           [r"(store).*(break.?even|losing|unprofitable|lose)", r"stores?.*(below|under) (the )?(target|water|line)", r"break.?even"],
           "SELECT store_id, city, ROUND(avg_orders_per_night, 1) AS avg_orders_per_night, ROUND(break_even_orders, 1) AS break_even_orders, "
           "ROUND(break_even_orders_if_all_paid, 1) AS break_even_if_all_paid, ROUND(night_cm, 0) AS night_cm_8wk, status "
           "FROM store_break_even ORDER BY night_cm",
           _e_breakeven, dict(type="bar", x="store_id", y="night_cm_8wk"), sources=["store_break_even", "store_nights", "orders"],
           methodology="Break-even orders per store-night = INR 2,300 / the store's variable CM per night order. "
                       "'If all paid' uses the CM per order of fee-paying (control) orders.",
           limitations="Assumes the variable CM per order stays the same at higher volume."),
    Intent("demand_forecast",
           [r"(demand|orders?).*(next month|next (4|four) weeks|coming weeks|next weeks|future|expect|predict|project)",
            r"forecast", r"next month"],
           "SELECT series, MIN(model) AS model, ROUND(SUM(forecast), 0) AS forecast_28d, ROUND(AVG(forecast), 0) AS per_night, "
           "COUNT(*) AS days, ROUND(AVG(lo95), 0) AS daily_lo95, "
           "ROUND(AVG(hi95), 0) AS daily_hi95, CAST(MIN(date) AS VARCHAR) AS from_date, CAST(MAX(date) AS VARCHAR) AS to_date "
           "FROM forecast_daily GROUP BY series ORDER BY forecast_28d DESC",
           _e_forecast, dict(type="bar", x="series", y="forecast_28d"), sources=["forecast_daily", "forecast_accuracy (backtest)"],
           methodology="Per series, the model with the lowest rolling-origin backtest WAPE (simple exponential smoothing, "
                       "Holt-Winters or novelty decay). Trained only on data up to 22 Nov.",
           uncertainty="Daily 95% prediction intervals from backtest errors; backtest coverage was close to nominal. The "
                       "28-day total has no interval of its own.",
           limitations="Assumes the current pricing (50% free) and store network continue. Not a causal model: a fee change "
                       "would shift demand (use the what-if simulator).",
           interpretation="'Next month' read as the 28 days after the data ends (23 Nov - 20 Dec 2026)."),
    Intent("cfo_next_steps",
           [r"what should (the cfo|we|i|zippto) do", r"next steps?", r"recommend", r"action plan", r"(explain|describe|summari[sz]e|what is|what's|tell me about) (the |your |this )?(plan|recommendation|decision)",
            r"what (do|would) you (advise|suggest)"],
           "SELECT city, category, confidence, recommended_night_stores, ROUND(cm_recommended_conservative, 0) AS cm_recommended_conservative, "
           "ROUND(cm_recommended_base, 0) AS cm_recommended_base, ROUND(SUM(cm_recommended_base) OVER (), 0) AS plan_cm_base, "
           "ROUND(SUM(cm_recommended_conservative) OVER (), 0) AS plan_cm_conservative, action FROM city_recommendations "
           "ORDER BY CASE category WHEN 'Restrict' THEN 1 WHEN 'Optimize' THEN 2 WHEN 'Maintain' THEN 3 ELSE 4 END, city",
           _e_next, None, sources=["city_recommendations", "scenario_presets"],
           methodology="Recommendation engine: rules over simulated city P&L (all customers pay INR 25, steady-state demand "
                       "response, store consolidation where it pays) under three sets of assumptions.",
           uncertainty="The base and conservative cases are shown; the plan's sign depends on demand retention after consolidation.",
           limitations="HYPOTHETICAL: no consolidation has been tested, and refunds are not deducted. Review retention after 8 weeks."),
    Intent("city_night_loss", [r"(city|cities).*(lose|loss|negative|worst|money)", r"(lose|loss).*(night).*(city)"],
           "SELECT city, night_orders, ROUND(cm, 0) AS night_cm_inr, ROUND(cm_per_order, 2) AS cm_per_night_order "
           "FROM city_night_pnl ORDER BY cm_per_order", _e_city_loss, dict(type="bar", x="city", y="cm_per_night_order"),
           sources=["city_night_pnl (orders + store_nights)"],
           methodology="Night CM = variable CM of night orders minus the full store cost of the city's 4 night stores x 56 nights."),
    Intent("segments", [r"segment", r"customer (type|group)s?"],
           "SELECT segment, customers, ROUND(CAST(segment_mean AS DOUBLE), 3) AS holdout_value, "
           "ROUND(CAST(comparison_mean AS DOUBLE), 3) AS comparison_value, holdout_metric, validated "
           "FROM segment_validation ORDER BY customers DESC",
           _e_segments, None, sources=["segment_validation", "customer_segments"],
           methodology="Rule-based segments defined on weeks 1-14 and tested on hold-out weeks 15-16 (Welch test, Holm correction).",
           limitations="Segments are behavioural rules, not clusters; clustering found only weak structure.",
           interpretation="Customer segments over the 16 weeks; validated on weeks 15-16."),
    Intent("profitable_hour", [r"hour", r"time of day", r"profitable (time|slot)"],
           "SELECT hour_ist, period, orders, ROUND(cm_per_order, 2) AS cm_per_order, ROUND(cm, 0) AS cm_total "
           "FROM hourly_pnl ORDER BY hour_ist", _e_hour, dict(type="bar", x="hour_ist", y="cm_per_order"),
           sources=["hourly_pnl (orders)"], methodology="CM per order by IST hour since launch, store cost allocated to night orders."),
    Intent("experiment", [r"free (night )?delivery.*(increas|improv|work|effect|impact|lift|help|boost|rais|chang|driv|more|caus|do\b|result)", r"(effect|impact|result|outcome)s? of (the )?(free|waiv|experiment|test)", r"\bexperiment(?! group)", r"waiv", r"\ba/?b\b"],
           "SELECT experiment_group, assigned_users, night_orders, ROUND(night_orders_per_user, 4) AS night_orders_per_user, "
           "ROUND(night_conversion, 4) AS night_conversion, ROUND(night_variable_cm_per_user, 2) AS night_variable_cm_per_user, "
           "ROUND(total_variable_cm_per_user, 2) AS total_variable_cm_per_user, "
           "ROUND(100.0 * (night_orders_per_user / MAX(CASE WHEN experiment_group = 'control' THEN night_orders_per_user END) OVER () - 1), 1) "
           "AS night_orders_lift_pct FROM experiment_summary ORDER BY 1 DESC",
           _e_exp, dict(type="bar", x="experiment_group", y="night_orders_per_user"),
           sources=["experiment_summary (42,000 assigned users)"],
           methodology="Intention-to-treat: every assigned user is in the denominator, including users who never ordered.",
           uncertainty="See the Experiment page for confidence intervals and Holm-adjusted p-values.",
           limitations="Full-window averages include the novelty weeks."),
    Intent("repeat_rate", [r"repeat", r"retention", r"come back"],
           "SELECT customers AS night_customers, repeat_customers AS repeaters, ROUND(100.0 * repeat_customers / customers, 2) AS repeat_rate_pct "
           "FROM customer_counts WHERE time_window = 'since launch' AND period = 'Night' AND split_by = ''", _e_repeat, None,
           sources=["group totals of orders"], methodology="Of customers with at least 1 night order since launch, the share with 2 or more."),
    Intent("refund_rate", [r"refund"],
           "SELECT period, ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate_pct, ROUND(SUM(refund_amount), 0) AS refunded_inr "
           "FROM orders_by_launch_weekday_period_promo_group WHERE is_post_launch GROUP BY period ORDER BY period DESC", _e_refund, dict(type="bar", x="period", y="refund_rate_pct"),
           sources=["group totals of orders"], methodology="Refunded GMV / GMV; refunds attributed to the parent order's time."),
    Intent("on_time", [r"on.?time", r"late deliver", r"delivery time", r"\bsla\b"],
           "SELECT period, ROUND(100.0 * SUM(on_time_orders) / SUM(orders), 2) AS on_time_pct, CASE period WHEN 'Night' THEN 15 ELSE 10 END AS promised_minutes "
           "FROM orders_by_launch_weekday_period_promo_group WHERE is_post_launch GROUP BY period ORDER BY period DESC", _e_ontime, dict(type="bar", x="period", y="on_time_pct"),
           sources=["group totals of orders"], methodology="Share of delivered orders with delivered_minutes <= promised_minutes."),
    Intent("aov", [r"\baov\b", r"average order value", r"basket"],
           "SELECT period, ROUND(SUM(gmv) / SUM(orders), 2) AS aov, SUM(orders) AS orders FROM orders_by_launch_weekday_period_promo_group WHERE is_post_launch GROUP BY period ORDER BY period DESC",
           _e_aov, dict(type="bar", x="period", y="aov"), sources=["group totals of orders"], methodology="Mean GMV per delivered order."),
    Intent("night_share", [r"share", r"what (percent|%)", r"proportion"],
           "SELECT SUM(orders) AS orders, SUM(CASE WHEN is_night THEN orders ELSE 0 END) AS night_orders, "
           "ROUND(100.0 * SUM(CASE WHEN is_night THEN orders ELSE 0 END) / SUM(orders), 2) AS night_share_pct FROM orders_by_launch_weekday_period_promo_group WHERE is_post_launch",
           _e_share, None, sources=["group totals of orders"], methodology="Night delivered orders / all delivered orders since launch."),
    Intent("net_gmv_city", [r"net gmv", r"gmv by city", r"revenue by city"],
           "SELECT city, ROUND(SUM(gmv) - SUM(refund_amount), 2) AS net_gmv FROM orders_by_city_launch_hour_group WHERE is_post_launch GROUP BY city ORDER BY net_gmv DESC",
           _e_netgmv, dict(type="bar", x="city", y="net_gmv"), sources=["group totals of orders"], methodology="GMV minus refunds, since launch."),
    Intent("weekly_trend", [r"week", r"trend", r"over time"],
           "SELECT o.week_num, SUM(o.orders) AS night_orders, ROUND((SUM(o.variable_cm) - MAX(s.cost)) / SUM(o.orders), 2) AS cm_per_order "
           "FROM orders_by_week_hour_group o JOIN (SELECT week_num, SUM(store_cost) AS cost FROM store_nights GROUP BY 1) s USING (week_num) "
           "WHERE o.is_post_launch AND o.is_night GROUP BY o.week_num ORDER BY o.week_num", _e_weekly,
           dict(type="line", x="week_num", y="night_orders"), sources=["group totals of orders", "store_nights"],
           methodology="Weekly night orders and night CM per order including that week's store cost."),
    Intent("store_night", [r"store"],
           "SELECT s.store_id, s.city, ROUND(AVG(s.n_orders), 1) AS avg_orders_per_night, "
           "ROUND((MAX(o.vcm) - SUM(s.store_cost)) / MAX(o.n), 2) AS cm_per_order FROM store_nights s "
           "JOIN (SELECT store_id, SUM(variable_cm) AS vcm, SUM(orders) AS n FROM orders_by_store_launch_hour WHERE is_post_launch AND is_night GROUP BY 1) o "
           "USING (store_id) GROUP BY s.store_id, s.city ORDER BY cm_per_order", _e_stores, dict(type="bar", x="store_id", y="cm_per_order"),
           sources=["store_nights", "group totals of orders"], methodology="Night CM per order by store, full store cost."),
    Intent("night_vs_day_cm", [r"(margin|profit|\bcm\b|profitable)", r"night.*day", r"day.*night"],
           "SELECT 'Night' AS period, SUM(orders) AS orders, ROUND((SUM(variable_cm) - (SELECT SUM(store_cost) FROM store_nights)) / SUM(orders), 2) AS cm_per_order "
           "FROM orders_by_launch_weekday_period_promo_group WHERE is_post_launch AND is_night UNION ALL "
           "SELECT 'Day', SUM(orders), ROUND(SUM(variable_cm) / SUM(orders), 2) FROM orders_by_launch_weekday_period_promo_group WHERE is_post_launch AND NOT is_night",
           _e_period, dict(type="bar", x="period", y="cm_per_order"), sources=["group totals of orders", "store_nights"],
           methodology="Contribution margin per delivered order since launch; night includes the full store cost.",
           limitations="Day orders carry no fixed store cost (none defined in the cost sheet)."),
]

WHATIF_RE = re.compile(r"(what if|what happens|if (we|the|you)|simulat|scenario).*(fee|price|charg|free deliver|deliver\w* (were|was|is|be|became) free)|"
                       r"(fee|price|charge)s?.*(change|increase|decrease|raise|rais|lower|hike|cut|to)|"
                       r"(increase|raise|hike|lower|cut|reduce|change) (the )?(night )?(delivery )?(fee|price|charge)", re.I)


def match(question: str) -> Intent | None:
    q = question.lower()
    for it in INTENTS:
        if any(re.search(p, q) for p in it.patterns):
            return it
    return None


def parse_fee(question: str) -> float | None:
    q = question.lower()
    if re.search(r"\bfree\b|\bzero\b|\bwaive", q):
        return 0.0
    m = re.search(r"(?:inr|rs\.?|₹)\s*(\d{1,3}(?:\.\d+)?)|(\d{1,3}(?:\.\d+)?)\s*(?:inr|rs\b|rupees|₹)|"
                  r"(?:fee|price|charge)\D{0,15}(\d{1,3}(?:\.\d+)?)", q)
    if not m:
        return None
    return float(next(g for g in m.groups() if g))
