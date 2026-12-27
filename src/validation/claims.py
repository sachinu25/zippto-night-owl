"""Do the documents still say what the tables say?

Every figure in the memo, README, recommendations, script, Q&A, submission text and slides is checked against the generated tables, and so is
every figure typed by hand into the text of the dashboard, the copilot and the report (computed figures need no check):

  long figures (5+ digits)   must equal a published value at the precision they are written with
  short figures              are easy to match by accident, so each must match a NAMED value in `ledger()` with the right unit, and
                             the words around it must fit that value (its anchor)
  project counts             pages, tests, copilot questions ... must equal project_counts.json

Whole numbers below 100 without a unit ("4 stores") are not checked. tests/test_claims.py measures how often a wrong figure is caught.

    python -m src.validation.claims            # writes reports/claims_check.csv, exits non-zero on an unmatched figure
"""
from __future__ import annotations

import ast
import json
import math
import re
import sys
import zipfile

import pandas as pd

from src.config import DQ_DIR, REPORTS_DIR, ROOT, TABLES_DIR

DOCS = ["README.md", "docs/CFO_MEMO.md", "docs/BUSINESS_RECOMMENDATIONS.md", "docs/PRESENTATION.md", "docs/JUDGE_QA.md", "docs/SUBMISSION.md"]
COUNTED = ["docs/DASHBOARD.md", "docs/ARCHITECTURE.md", "docs/DATA_LINEAGE.md", "docs/DEPLOYMENT.md", "docs/RUBRIC_MAPPING.md", "docs/BI_PLATFORM_EVALUATION.md", "powerbi/README.md", "reports/TEST_REPORT.md", "docs/PUBLIC_RELEASE_AUDIT.md"]          # technical documents: only the project counts are checked
DECK = "reports/Zippto_Night_Owl_Deck.pptx"
CODE = ["dashboard/app.py", "dashboard/views.py", "dashboard/ask.py", "dashboard/ui.py", "ai_assistant/offline.py", "ai_assistant/decision_intents.py", "ai_assistant/related.py", "ai_assistant/policy.py",
        "src/reporting/build_report.py", "src/reporting/figures.py", "src/decision/recommendations.py"]
NEAR = 130                                    # characters on each side of a figure in which its anchor must appear
COUNTS = [(r"(\d+)[- ]pages?\b(?! \d)", "pages", {1, 2, 26}), (r"(\d+)/(\d+) questions|(\d+)[- ]question evaluation|\((\d+)/(\d+) eval\)", "ai_questions", set()), (r"(\d+)/(\d+) (?:SQL |hostile |)attacks?|(\d+) attacks\b", "ai_attacks", set()),
          (r"(\d+) (?:automated )?tests\b", "tests", set()), (r"(\d+) slides", "slides", set()), (r"all (\d+) checks|(\d+) checks (?:agree|match)|= Python \((\d+)/(\d+)\)", "sql_python_checks", set()),
          (r"(\d+) real (?:AI errors|cases)", "ai_errors", set()), (r"(\d+) characters including", "submission_characters", set()), (r"(\d+)/(\d+) (?:pipeline )?steps|\b(\d{2}) (?:pipeline )?steps\b", "pipeline_steps", set()), (r"(\d+) of (\d+) checks (?:pass|PASS)|(\d+) of (\d+) checks, including|measures\.py (\d+) checks|\((\d+)/(\d+)\)\.\n- `ai_ass|(\d+)/(\d+) (?:DAX|PASS)", "dax_checks", set()),
          (r"(\d+) evidence figures|(\d+) recounts", "evidence_checks", set())]
# inputs, settings and deliberate roundings: (figure as written, words that must be near, where it comes from)
INPUTS = [
    ("60%", r"follow", "a what-if setting"), ("70%", r"follow", "a what-if setting"), ("80%", r"follow", "a what-if setting"), ("100%", r"follow", "a what-if setting"),
    ("22%", r"discount|goods margin|official", "goods margin in the cost sheet"), ("100%", r"discount|orders|retention|fee policy|70", "whole, or upper end of the retention prior"), ("0.22", r"GMV", "goods margin in the cost sheet"),
    ("₹2,300", r"store|night", "cost sheet"), ("2,300", r"16 × 56", "cost sheet"), ("896", r"store-night", "16 stores x 56 nights"), ("₹25", r".", "fee tested"), ("₹35", r".", "proposed test fee"), ("₹50", r"fee", "extrapolated fee"), ("₹15", r"day", "day fee"),
    ("₹0", r".", "zero"), ("₹1", r"fee|CM", "unit"), ("50%", r"free", "share of customers with free delivery"), ("95%", r"interval|CI|level", "interval level"), ("80%", r"interval|demand follows|demand retained", "interval level, or the conservative retention case"),
    ("90%", r"demand|retention|follow|within 25|25 minutes|70 ?/", "retention assumption, or the service guardrail"), ("70%", r"guardrail|on-time|prior|90", "the withdrawn guardrail, or the retention prior"), ("70", r"prior", "retention prior"), ("60%", r"prior|pessimistic", "retention prior"),
    ("10%", r"rider|holdout|CI", "rider-cost case, or the dropped hold-out"), ("5%", r"demand|rider|customers", "case settings"), ("340,000", r"row", "raw rows, rounded"), ("340k", r"order", "raw rows, rounded"), ("200,000", r"shuffl", "number of shuffles"),
    ("2,000", r"bootstrap", "bootstrap draws"), ("21,000", r"per arm", "customers per arm, rounded"), ("₹300", r"minimum", "minimum order tested"), ("₹34", r"rider", "cost sheet"), ("₹42", r"rider", "cost sheet"), ("₹58", r"rider", "cost sheet"),
    ("₹7", r"packag", "cost sheet"), ("0.1", r"rule of thumb", "balance rule"), ("1.96", r"standard error|eight looks", "normal limit"), ("110%", r"utilisation", "rule for Expand"), ("0.2", r"agree to within", "bootstrap against delta method"),
    ("₹1,00,000", r"lakh|L", "definition"), ("₹1", r"L =|Cr =", "definition"), ("100,000", r"L =", "definition"), ("10,000,000", r"Cr =", "definition"), ("90%", r"assumes|assumed|retained|plan", "retention assumption"), ("90%", r"at 90%|lower 90%", "retention assumption"),
    ("80%", r"80–100%|power|retention|pessimistic", "retention case or test power"), ("100%", r"80–100%|nobody leaves|pessimistic", "retention case"), ("10%", r"Top 10%|±10%", "share or sensitivity step"), ("5%", r"±5%|One-sided", "sensitivity step or test level"),
    ("22%", r"margin|GMV", "goods margin in the cost sheet"), ("4,000", r"bootstrap|resample", "bootstrap draws"), ("2,300", r"store|night", "cost sheet"), ("₹7", r"rider cost", "cost sheet"), ("₹15", r"Day delivery", "day fee"), ("25%", r"INR 25", "fee tested"),
    ("50%", r"experiment", "share of customers with free delivery"), ("0.5", r"coin toss", "AUC of a guess"), ("0.1", r"threshold", "balance rule"), ("0.001", r"constant effect", "upper bound of the slope p-value"), ("95%", r"of nights|sampling|margin of error|confidence|range|looks|noise", "interval level"),
    ("75%", r"on time|on-time|judgement", "action line, our judgement"), ("8%", r"refund|judgement", "action line, our judgement"), ("2,500", r"sample", "k-means sample"), ("0.1%", r"sum to the total|differs from the forecast", "rounding of the city forecasts"), ("1.0", r"lift ≈", "rounding"),
    ("70%", r"central", "retention prior"), ("3.7%", r"steady-state", "last-fortnight lift"), ("5,200", r"night", "29,343 minus 24,154 night orders, rounded"), ("₹21", r"UTC fix|Every night hour", "margin per night order, rounded"), ("128", r"weekly values", "4 cities x 4 measures x 8 weeks"), ("700", r"words", "length of the script"), ("3.11", r"Python", "Python version"), ("₹67,000", r"week", "cost of waiting (Rs 66,767), rounded"), ("₹28,500", r"week|each", "cost of waiting in Gurugram or Hyderabad, rounded"), ("600", r"limit|characters", "form limit"), ("14.86%", r"double-rounded", "the wrong value of error 1 in AI_JUDGMENT"),
]


def _j(name):
    return json.loads((TABLES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _t(name):
    return pd.read_csv(TABLES_DIR / f"{name}.csv")


def ledger() -> list[tuple[str, float, str, str]]:
    """(name, value, unit, anchor). Units: % for percentages and points, R for rupees (also in lakh), n for the rest."""
    f = _t("facts").set_index("fact")
    A, X, E, RB, PT, FV, CH, RK, MG = (_j(n) for n in ("answers", "experiment_summary", "econ_summary", "robust_summary", "port_summary", "fcval_summary", "churn_summary", "decision_risk_summary", "margin_summary"))
    AD, CU, FC, SP = _j("experiment_advanced"), _j("cust_summary"), _j("forecast_summary")["Total"], _j("spillover_summary")
    c, nov, by = E["conditions"], X["novelty_early_vs_late"], A["q07_night_cm_per_order_by_city"]
    rec = _t("city_recommendations").set_index("city")
    wait = _t("decision_cost_of_waiting").query("refund_treatment == 'none'").set_index("city")
    ref = RK["break_even_retention"]["margin"]
    prec = _t("pilot_precision").query("pilot_weeks == 8").set_index("city")
    rules = _t("pilot_rules"); rules = rules[rules.true_retention.str.startswith("as assumed")]
    acc, accc = _t("decision_accounting").set_index(["refund_treatment", "zippto_bears_pct"]), _t("decision_accounting_city").set_index(["refund_treatment", "zippto_bears_pct", "city"])
    mc = _t("decision_monte_carlo").set_index(["prior", "refund_treatment"]).p_positive
    trip, expected = (_t("monitor_tripwires").query("week == 2").set_index("city")[x] for x in ("stop_below", "orders_if_90_follow"))
    pr, vs = _t("port_promise"), _t("fcval_vs_simple").query("series == 'Total'").set_index("simple_rule")
    wif = _t("whatif_scenarios").assign(k=lambda d: d.scenario.str[0]).set_index("k").night_cm_8wk
    clean, audit = _t("cleaning_impact"), pd.read_csv(DQ_DIR / "audit_log.csv").set_index("issue").rows_affected
    dq = json.loads((DQ_DIR / "cleaning_summary.json").read_text(encoding="utf-8"))
    wf = _t("econ_waterfall").query("period == 'Night'").set_index("step").per_order_inr
    two = pr[pr.stores == 2]
    city = E["overall"]["Night"]["cm"]
    cp = _t("econ_city_period").query("period == 'Night'").set_index("city").cm
    by_hour = _t("econ_hourly").query("hour_ist < 4").variable_cm_po
    m14, lw = vs.loc["Mean of the last 14 nights"], vs.loc["Same night last week"]
    rule = lambda ct, start: 100 * float(rules[(rules.city == ct) & rules.rule.str.startswith(start)].p_wrong.iloc[0])  # noqa: E731
    v_orders, L = f.loc["orders_28d", "value"], []

    def add(name, value, unit, anchor):
        L.append((name, float(value), unit, anchor))

    # ---- night economics
    add("night margin, 8 weeks", city, "R", r"los|night CM|instead of|today|observed|turns|from|expected|minus|−")
    add("night margin per order", A["q06_cm_per_order_night"], "R", r"night|per order")
    add("day margin per order", A["q06_cm_per_order_day"], "R", r"day")
    add("margin before store cost", c["night_variable_cm_per_order"], "R", r"before store cost|variable CM|one more|before the store|variable margin")
    add("store cost per order", c["avg_store_cost_per_night_order"], "R", r"store")
    add("goods margin per night order", wf["Goods margin 22%"], "R", r"goods margin")
    add("fee per night order", wf["+ Delivery fee"], "R", r"fee")
    add("orders per store-night", c["actual_avg_orders_per_store_night"], "n", r"average|store|vs")
    add("break-even orders", c["break_even_orders_per_store_night"], "n", r"break|need")
    add("break-even orders, all paid", c["break_even_orders_control"], "n", r"pay|paid")
    add("on time at night", A["q05_on_time_night_pct"], "%", r"on.?time|arrive|15|promise")
    add("on time by day", A["q05_on_time_day_pct"], "%", r"day")
    add("refund rate at night", A["q09_refund_rate_night_pct"], "%", r"refund")
    add("refund rate by day", A["q09_refund_rate_day_pct"], "%", r"refund")
    add("night share", A["q03_night_share_pct"], "%", r"share")
    add("night basket", A["q04_aov_night"], "R", r"AOV|basket")
    add("day basket", A["q04_aov_day"], "R", r"AOV|basket")
    add("repeat rate", A["q08_night_repeat_rate_pct"], "%", r"repeat")
    add("repeat customers", A["q08_repeat_customers"], "n", r"repeat")
    add("night customers", A["q08_night_customers"], "n", r"repeat|night customers")
    add("duplicates", A["q10_duplicate_rows_removed"], "n", r"dup")
    for k, x in by.items():
        add(f"{k} margin per order", x, "R", k)
    add("share of loss in two cities", 100 * (cp["Hyderabad"] + cp["Gurugram"]) / city, "%", r"of the loss|of the night loss")
    add("margin before store cost, best night hour", by_hour.max(), "R", r"hour"), add("margin before store cost, worst night hour", by_hour.min(), "R", r"hour")
    rs = _t("econ_refund_sensitivity").set_index("period").loc["Night"]
    add("night margin, refunds reversed", rs.refund_reverses_margin_cm_po, "R", r"refund|revers")
    add("night margin, refunds written off", rs.refund_full_writeoff_cm_po, "R", r"write-off|written")
    naive = clean[clean.scenario.str.startswith("Naive")].iloc[0]
    add("margin without cleaning", naive.night_cm_per_order, "R", r"instead of|naive|convert|UTC fix|overstated")
    add("fake night orders", naive.pre_launch_night_orders, "n", r"night orders|before")
    # ---- experiment
    nz = RB["steady_state"]
    add("lift", A["q12_lift_pct"], "%", r"lift|night orders|average of|free delivery|forever|randomised|control|true|Whole experiment")
    o = next(x for x in X["outcomes"] if "PRIMARY" in x["metric"])
    add("lift, low", o["rel_lift_ci_low"], "%", r"CI|interval of the average"), add("lift, high", o["rel_lift_ci_high"], "%", r"CI|interval of the average")
    add("bootstrap low", X["bootstrap_lift_ci_pct"][0], "%", r"ootstrap"), add("bootstrap high", X["bootstrap_lift_ci_pct"][1], "%", r"ootstrap")
    add("lift weeks 9-10", nov["lift_weeks_9_10_pct"], "%", r"week|fell|start|fortnight|fad")
    add("lift weeks 15-16", nov["lift_weeks_15_16_pct"], "%", r"week|fell|end|last|fade|plan with|planning|steady-state")
    add("lift difference", nov["diff_pp"], "%", r"difference")
    add("lift difference, low", nov["diff_ci_pp"][0], "%", r"difference"), add("lift difference, high", nov["diff_ci_pp"][1], "%", r"difference")
    add("lift needed", RB["lift_needed_to_pay_pct"], "%", r"lift|pay")
    add("plateau", nz["plateau_pct"], "%", r"level"), add("plateau, upper", nz["plateau_upper95"], "%", r"compatible|allow|lasting|at most")
    add("limit for eight looks", RB["all_looks_critical_z"], "n", r"standard error|looks")
    add("lift, adjusted", X["regression_adjusted_ate"]["lift_pct"], "%", r"djust")
    add("lift, with cancelled orders", X["sensitivity_incl_cancelled"]["rel_lift_pct"], "%", r"cancelled")
    add("Poisson rate ratio", X["poisson_rate_ratio"]["rate_ratio"], "n", r"Poisson")
    vcm = next(x for x in X["outcomes"] if x["metric"].startswith("night variable CM per user"))
    add("night margin per user", vcm["rel_lift_pct"], "%", r"margin")
    add("orders per user, free", o["treatment_mean"], "n", r"free"), add("orders per user, control", o["control_mean"], "n", r"control")
    add("SRM p", X["srm"]["p_value"], "n", r"SRM|ratio")
    add("activity p", X["balance"][3]["p_value"], "n", r"activity"), add("tenure p", X["balance"][4]["p_value"], "n", r"tenure")
    add("largest standardised difference", max(abs(b["std_mean_diff"]) for b in X["balance"]), "n", r"standardised|SMD")
    add("day orders lift", SP["causal_day_orders"]["rel_lift_pct"], "%", r"day"), add("day orders p", SP["causal_day_orders"]["p_value"], "n", r"day")
    add("novelty slope", X["novelty_interaction"]["treat_x_week_slope"], "n", r"slope")
    add("control trend p", X["novelty_interaction"]["control_slope_p"], "n", r"trend")
    ht = AD["heterogeneity_tests"]["night orders per assigned user | customer_type"]
    add("customer type p", ht["p_value"], "n", r"Cochran"), add("customer type p, Holm", ht["p_holm_across_dimensions"], "n", r"Holm")
    add("CUPED theta", X["cuped_theta"], "n", r"θ")
    add("Poisson repeat p", CU["poisson_repeat_test"]["p_value"], "n", r"Poisson"), add("Poisson mean", CU["poisson_repeat_test"]["lambda_8wk"], "n", r"Poisson")
    seg = _j("segments_summary")
    add("hold-out activity", 100 * pd.DataFrame(seg["profile"]).pipe(lambda d: (d.holdout_active_rate * d.customers).sum() / d.customers.sum()), "%", r"hold-?out")
    add("fees per extra order", f.loc["price_per_extra_order_8wk", "value"], "R", r"extra order|fees"), add("margin of a paid order", f.loc["margin_paid_order", "value"], "R", r"makes|win|paid|earns|brought in")
    # ---- demand, promise, capacity
    rn, cl, sp = PT["routing_night"], PT["as_if_closure"], PT["speed"]
    add("same store", rn["same_store_pct"], "%", r"same store"), add("same store by chance", rn["expected_if_random_pct"], "%", r"random|chance")
    add("demand of customers of shut stores", cl["demand_kept_pct"], "%", r"night"), add("..., low", cl["ci_low_pct"], "%", r"interval"), add("..., high", cl["ci_high_pct"], "%", r"interval"), add("..., p", cl["p_value"], "n", r"interval|shut")
    add("later orders per minute", sp["per_minute_pct"], "%", r"minute"), add("..., low", sp["per_minute_ci_pct"][0], "%", r"minute"), add("..., high", sp["per_minute_ci_pct"][1], "%", r"minute")
    add("within 15, 2 stores, low", two.within_15_min_pct.min(), "%", r"15|promise"), add("within 15, 2 stores, high", two.within_15_min_pct.max(), "%", r"15|promise")
    add("within 25, 2 stores, low", two.within_25_min_pct.min(), "%", r"25"), add("within 25, 2 stores, high", two.within_25_min_pct.max(), "%", r"25")
    # ---- plan
    pre = _t("whatif_presets").set_index("scenario").cm
    add("plan", pre["Base case"], "R", r"plan|modelled|recommend|instead|into|base|all pay|from|official|instead of|to"), add("plan, conservative", pre["Conservative"], "R", r"conservative|range|to \+|to plus|₹1\.70|beats"), add("plan, optimistic", pre["Optimistic"], "R", r"optimistic|range|2\.08")
    add("plan, low", RK["plan_cm_ci95"][0], "R", r"interval"), add("plan, high", RK["plan_cm_ci95"][1], "R", r"interval")
    add("conservative case against today", pre["Conservative"] - city, "R", r"beats today")
    for (r0, s0), lab in {("none", 61): r"61%", ("none", 100): r"discount|100%|full", ("margin", 22): r"refund|goods margin|22%", ("margin", 61): r"61%", ("margin", 100): r"100%|both", ("full", 22): r"refund|written|write"}.items():
        add(f"plan, refunds {r0}, {s0}% of discounts", acc.loc[(r0, s0), "plan_cm"], "R", lab)
    add("share of discounts at break-even", RK["discount_break_even_pct"], "%", r"discount|bears"), add("61% of discounts", 61, "%", r"\|"), add("plan against 4 paid stores", acc.gain_vs_4_stores.min(), "R", r"paid stores")
    add("Bengaluru, discounts in full", accc.loc[("none", 100, "Bengaluru"), "best_cm"], "R", r"Bengaluru"), add("Mumbai, discounts in full", accc.loc[("none", 100, "Mumbai"), "best_cm"], "R", r"Mumbai")
    for r in _t("whatif_demand_follow").itertuples():
        add(f"plan if {r.demand_that_follows_pct}% follows", r.plan_cm, "R", rf"{r.demand_that_follows_pct}%")
    add("retention needed", f.loc["retention_needed", "value"], "%", r"break|need|zero|follow|down to")
    add("everyone pays, 16 stores", wif["B"], "R", r"pay"), add("everyone free", wif["C"], "R", r"free"), add("close Hyderabad and Gurugram", wif["F"], "R", r"close"), add("Mumbai, 4 paid stores", rec.loc["Mumbai", "cm_all_pay_4_stores_base"], "R", r"Mumbai|₹25|simulat")
    add("Gurugram plan", rec.loc["Gurugram", "cm_recommended_base"], "R", r"Gurugram")
    for k in ("Mumbai", "Gurugram", "Hyderabad"):
        add(f"{k} beats closing", 100 * wait.loc[k, "retention_to_beat_closing"], "%", k + (r"|3 stores" if k == "Mumbai" else r"|Beating closure")), add(f"{k} beats 4 stores", 100 * wait.loc[k, "retention_to_beat_waiting"], "%", k), add(f"{k} waiting", wait.loc[k, "cost_of_waiting_per_week"], "R", k)
        add(f"{k} beats closing, refunds reversed", 100 * ref[k], "%", k + r"|bars rise"), add(f"{k} pilot gap", prec.loc[k, "gap_pp"], "%", k + r"|gap"), add(f"{k} two bad weeks", rule(k, "2 consecutive"), "%", r"two bad weeks|wrongly"), add(f"{k} 8-week rule", rule(k, "Cumulative"), "%", r"8-week rule")
        add(f"{k} trip-wire", trip[k], "n", k + r"|two weeks|2 weeks"), add(f"{k} orders expected in 2 weeks", expected[k], "n", k)
    add("demand that may disappear", 100 - 100 * wait.loc["Hyderabad", "retention_to_beat_waiting"], "%", r"disappear")
    add("arm margin, Bengaluru", _t("econ_city_group").query("city == 'Bengaluru' and experiment_group == 'control'").cm_po.iloc[0], "R", r"paid arm"), add("arm margin, Mumbai", _t("econ_city_group").query("city == 'Mumbai' and experiment_group == 'control'").cm_po.iloc[0], "R", r"paid arm")
    n3 = RK["next_test_bengaluru_3"]
    add("Bengaluru on 3 stores needs", 100 * n3["retention_needed"], "%", r"Bengaluru on 3")
    add("chance, refunds reversed", 100 * mc[("central", "margin")], "%", r"chance"), add("chance, official (above)", 99, "%", r"chance"), add("chance, written off (below)", 1, "%", r"chance|below")
    add("weekly trend, low", 1, "%", r"a week"), add("weekly trend, high", 2, "%", r"a week")
    add("cost of waiting", f.loc["cost_of_waiting", "value"], "R", r"week"), add("cost of waiting, per city", wait.cost_of_waiting_per_week[["Gurugram", "Hyderabad"]].mean(), "R", r"week")
    # ---- orders, churn, forecast
    q, mo = MG["night15"], _t("margin_minimum_order").query("minimum_basket == 300").set_index("fee_status").margin_change
    add("NIGHT15 discounts", q["discount_total"], "R", r"NIGHT15|gave"), add("NIGHT15 orders that must be extra", q["orders_that_must_be_extra_pct"], "%", r"extra"), add("minimum, free", mo["Free delivery"], "R", r"minimum"), add("minimum, paid", mo["Pays INR 25"], "R", r"minimum")
    add("silent", CH["memoryless"]["actual_silent_pct"], "%", r"silent"), add("silent by chance", CH["memoryless"]["expected_silent_pct"], "%", r"chance|anyway|silent"), add("churn AUC", CH["auc_full"], "n", r"AUC|same")
    sc = FC["scores"]
    add("forecast error", 100 * sc["ses"]["WAPE"], "%", r"WAPE"), add("baseline error", 100 * sc["seasonal_naive"]["WAPE"], "%", r"naive")
    add("95% coverage", 100 * sc["ses"]["interval_coverage"]["coverage95"], "%", r"covered|cover"), add("80% coverage", 100 * sc["ses"]["interval_coverage"]["coverage80"], "%", r"covered|cover")
    add("gain over last week", lw.gain_pp, "%", r"last week|lower error"), add("gain over 14-night average", m14.gain_pp, "%", r"14-night|average"), add("..., low", m14.gain_lo95, "%", r"interval"), add("..., high", m14.gain_hi95, "%", r"interval")
    # ---- typed into the dashboard and the report
    out = {o["metric"]: o for o in X["outcomes"]}
    pick = lambda start: next(o for m, o in out.items() if m.startswith(start))  # noqa: E731
    add("night conversion lift", pick("night conversion")["rel_lift_pct"], "%", r"conversion|changes it"), add("any-order conversion lift", pick("any-order")["rel_lift_pct"], "%", r"any-order"), add("late activity lift", pick("night-active")["rel_lift_pct"], "%", r"activity")
    add("total margin per user", pick("total variable CM")["abs_diff"], "R", r"total margin per user"), add("store-nights above break-even", 100 * c["share_store_nights_above_break_even"], "%", r"clear it")
    act = next(b for b in X["balance"] if b["metric"] == "pre_active")
    add("activity gap", 100 * (act["treatment_mean"] - act["control_mean"]), "n", r"activity"), add("net revenue per night order", wf["= Net revenue"], "R", r"net revenue")
    add("discount share of night sales", -100 * wf["- Discount"] / wf["GMV"], "%", r"of GMV"), add("night orders per night, forecast", v_orders / 28, "n", r"per night|orders/night|orders per night")
    add("basket needed, free", f.loc["break_even_basket_free", "value"], "R", r"basket"), add("basket needed, paid", f.loc["break_even_basket_paid", "value"], "R", r"basket")
    add("night orders if all pay", 100 * (_t("whatif_scenarios").night_orders[1] / _t("whatif_scenarios").night_orders[0] - 1), "%", r"instead of")
    day = _t("econ_hourly").query("hour_ist >= 4").cm_po
    add("worst day hour", day.min(), "R", r"day hours"), add("best day hour", day.max(), "R", r"day hours"), add("customers who ordered at night", 100 * A["q08_night_customers"] / 42000, "%", r"ordered at night")
    add("byte-identical duplicates", dq["duplicates_byte_identical"], "n", r"identical"), add("excluded rows", dq["duplicate_rows_removed_total"] + dq["test_rows_removed"], "n", r"excluded"), add("duplicate orders", dq["duplicate_order_rows_removed"], "n", r"duplicate"), add("duplicate refunds", dq["duplicate_refund_rows_removed"], "n", r"duplicate")
    rows = pd.read_csv(DQ_DIR / "audit_log.csv").set_index("issue")
    add("outlier limit", float(re.search(r"gmv > ([\d.]+)", rows.detection_logic["GMV outliers (> Q3 + 3*IQR)"])[1]), "R", r"IQR")
    # ---- cleaning
    add("test orders", dq["test_rows_removed"], "n", r"test"), add("margin of the best night store", _t("econ_store_night").night_cm.max(), "R", r"one store above zero")
    out = _t("econ_outlier_sensitivity").iloc[-1]
    add("margin without outliers", out.night_cm_per_order, "R", r"outlier|Excluding"), add("largest basket", out.largest_basket, "R", r"tail|basket")
    add("rows that switch night and day", audit["Midnight-window misclassification if UTC is not converted"], "n", r"switch|flip"), add("duplicates that are not identical copies", dq["duplicate_rows_removed_total"] - dq["duplicates_byte_identical"], "n", r"duplicate|UTC")
    bad = [x[0] for x in L if x[1] != x[1]]
    if bad:
        raise RuntimeError(f"ledger values missing: {bad}")
    return L


NUM = re.compile(r"(?P<sign>[−\-+±])?(?P<cur>₹)?(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?P<suf>\s?(?:lakh|lakhs|L\b|k\b|%))?")


def _walk(x, name):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _walk(v, f"{name}.{k}")
    elif isinstance(x, list):
        for v in x:
            yield from _walk(v, name)
    elif isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x):
        yield float(x), name


def pool() -> list[tuple[float, str]]:
    """Every published value; used for long figures only."""
    out = [(float(v), f"facts.{r.fact}") for r in _t("facts").itertuples() for v in (r.value, r.low, r.high) if v == v]
    for f in sorted(TABLES_DIR.glob("*.json")) + [DQ_DIR / "cleaning_summary.json"]:
        out += _walk(json.loads(f.read_text(encoding="utf-8")), f.stem)
    for f in sorted(TABLES_DIR.glob("*.csv")):
        d = pd.read_csv(f)
        if f.stem != "facts" and len(d) <= 400:                     # long daily or hourly series would match anything
            out += [(float(v), f"{f.stem}.{c}") for c in d.select_dtypes("number") for v in d[c].dropna().unique()]
    for r in _t("answers_table").itertuples():
        out += [(float(x.replace(",", "")), f"answers.{r.no}") for x in re.findall(r"\d[\d,]*\.?\d*", str(r.answer)) if x.strip(",.")]
    return out


def figures(text: str):
    text = text.replace("```", "")                                  # the submission text sits in a code fence and must be checked too
    text = re.sub(r"`[^`\n]*`|\]\([^)]*\)|https?://\S+|\[[^\]]*(?:/|\.py|\.md|page)[^\]]*\]", " ", text)                  # code, links and file references
    text = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\s?a\.m\.|\s?p\.m\.)?|\b\d{1,2}(?:[–-]\d{1,2})? (?:Sep|Oct|Nov|Dec|Aug|Jan)\w*(?: \d{4})?|\b202\d\b|10⁻\S+|\d×10\S+", " ", text)   # times, dates, powers of ten
    for m in NUM.finditer(text):
        if re.match(r"[\w.]", text[max(0, m.start() - 1):m.start()]) or re.match(r"[A-Za-z_]", text[m.end():m.end() + 1] or " "):
            continue
        suf = (m["suf"] or "").strip()
        if not suf and not re.search(r"\d[–-]$", text[:m.start()]):                                                 # "28–50%" and "3.2 to 5.1%" share the unit of the second number
            n = re.match(r"\s?(?:–|to|and|or)\s?(?:plus |minus )?[−+-]?₹?\d[\d,.]*\s?(lakh|L\b|%)", text[m.end():])
            suf = n[1] if n else ""
        yield dict(num=m["num"], cur=bool(m["cur"]), suf=suf, near=text[max(0, m.start() - NEAR):m.end() + NEAR].replace("\n", " "), context=text[max(0, m.start() - 45):m.end() + 35].replace("\n", " ").strip())


def _close(num: str, unit: float, v: float) -> bool:
    dec = len(num.split(".")[1]) if "." in num else 0
    return abs(abs(v) - float(num.replace(",", "")) * unit) <= .5000001 * 10 ** -dec * unit


def source(g: dict, values, named) -> tuple[str, str]:
    """(status, where it comes from) for one figure."""
    num, suf = g["num"], g["suf"]
    shown = ("₹" if g["cur"] else "") + num + (suf if suf in ("%", "k") else "")
    for text, anchor, why in INPUTS:
        if text == shown and re.search(anchor, g["near"]):
            return "input", why
    lakh = suf.lower().startswith("l")
    kinds = "%" if suf == "%" else "R" if g["cur"] or lakh else "n%R"
    for name, v, unit, anchor in named:
        if unit not in kinds or not re.search(anchor, g["near"], re.I):
            continue
        scale = [1e5] if lakh else [1.0, 1e5] if unit == "R" and not g["cur"] else [1.0]
        if any(_close(num, s, v) for s in scale):
            return "named", name
    if len(re.sub(r"\D", "", num).lstrip("0")) >= 5 and not lakh:
        hit = next((s for v, s in values if _close(num, 1.0, v)), "")
        if hit:
            return "matched", hit
    return "UNMATCHED", ""


def _deck_text() -> tuple[str, int]:
    p = ROOT / DECK
    if not p.exists():
        return "", 0
    with zipfile.ZipFile(p) as z:
        names = sorted(n for n in z.namelist() if re.fullmatch(r"ppt/(slides/slide|notesSlides/notesSlide)\d+\.xml", n))
        text = []
        for n in names:
            paras = re.findall(r"<a:p>.*?</a:p>|<a:p .*?</a:p>", z.read(n).decode("utf-8"), re.S)
            text.append("\n".join("".join(re.findall(r"<a:t>([^<]*)</a:t>", q)).replace("&amp;", "&") for q in paras))
        return "\n\n".join(text), sum(n.startswith("ppt/slides/") for n in names)


def checked(g: dict) -> bool:
    """Bare whole numbers below 100 ("4 stores") are left alone: they match anything."""
    return bool(g["cur"] or g["suf"] or "." in g["num"] or float(g["num"].replace(",", "")) >= 100)


def words(text: str) -> str:
    """The text without the project counts, which have their own check."""
    for pat, *_ in COUNTS:
        text = re.sub(pat, " ", text)
    return text


def typed_text(path: str) -> list[str]:
    """Prose written into a Python file: string literals of 20+ characters that are not SQL, CSS or docstrings. Computed parts of f-strings become {}."""
    tree, inside, out = ast.parse((ROOT / path).read_text(encoding="utf-8")), set(), []
    docstrings = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr)}
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            inside |= {id(m) for m in ast.walk(n)}
            out.append("".join(v.value if isinstance(v, ast.Constant) else " {} " for v in n.values))
    out += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in inside | docstrings]
    return [re.sub(r"<[^>]*>|%\{[^}]*\}(?::00)?", " ", s) for s in out if len(s) >= 20 and " " in s and not re.search(r"\bSELECT\b|FROM |\{[^}]*:[^}]*;|</?div", s)]


def run(verbose=True, write=True) -> pd.DataFrame:
    values, named, rows = pool(), ledger(), []
    counts = json.loads((REPORTS_DIR / "project_counts.json").read_text(encoding="utf-8"))
    deck, n_slides = _deck_text()
    if n_slides != counts["slides"]:
        raise RuntimeError(f"the deck has {n_slides} slides, the script {counts['slides']}; run python -m src.reporting.build_deck")
    errors = (ROOT / "docs" / "AI_JUDGMENT.md").read_text(encoding="utf-8").split("## Real AI errors")[1].split("\n## ")[0]
    counts["submission_characters"] = len(re.search(r"```\n(.*?)\n```", (ROOT / "docs" / "SUBMISSION.md").read_text(encoding="utf-8"), re.S)[1])
    counts["ai_errors"] = len(re.findall(r"^\d+\. \*\*", errors, re.M))
    for doc, text in [(d, t) for d in DOCS + [DECK] + CODE + COUNTED for t in (typed_text(d) if d in CODE else [deck if d == DECK else (ROOT / d).read_text(encoding="utf-8")])]:
        for g in filter(checked, figures(words(text)) if doc not in COUNTED else []):
            status, src = source(g, values, named)
            rows.append(dict(document=doc, figure=("₹" if g["cur"] else "") + g["num"] + (g["suf"] if g["suf"] == "%" else f" {g['suf']}" if g["suf"] else ""), status=status, source=src, context=g["context"]))
        for pat, key, other in COUNTS:
            for m in re.finditer(pat, text):
                got = {int(x) for x in m.groups() if x} - other
                if got:
                    rows.append(dict(document=doc, figure=m[0], status="count" if got == {counts[key]} else "UNMATCHED", source=f"project_counts.{key} = {counts[key]}", context=text[max(0, m.start() - 40):m.end() + 40].replace("\n", " ").strip()))
    t = pd.DataFrame(rows)
    if write:
        t.to_csv(REPORTS_DIR / "claims_check.csv", index=False)
    if verbose:
        print(t.groupby(["document", "status"]).size().unstack(fill_value=0).to_string())
        bad = t[t.status == "UNMATCHED"]
        for r in bad.itertuples():
            print(f"  {r.document}: {r.figure}  <- {r.context}  {r.source}")
        print(f"{len(t)} figures checked, {len(bad)} unmatched")
    return t


def gate() -> None:
    bad = run(verbose=False).query("status == 'UNMATCHED'")
    if len(bad):
        raise RuntimeError(f"{len(bad)} figures in the documents do not match a published value: " + "; ".join(f"{r.document}: {r.figure}" for r in bad.head(8).itertuples()))


if __name__ == "__main__":
    sys.exit(int((run().status == "UNMATCHED").any()))
