"""Zippto Night Owl - interactive analytics dashboard (Streamlit + Plotly).

Run locally:  streamlit run dashboard/app.py
All KPIs come from src.metrics.core on published group totals in dashboard/data (at least 10 orders per group, no order or
customer rows). The totals are reconciled against the SQL answers (tests/test_dashboard_reconciliation.py).
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dashboard import views  # noqa: E402
from dashboard.ask import ask_page  # noqa: E402
from dashboard.ui import (AXIS, CITIES, CITY_COLOR, CSS, DATA, DIVERGING, GRID, GROUP_COLOR, INK, INK2, NEG, PERIOD_COLOR, POS, S,  # noqa: E402
                          MODEL, SEQUENTIAL, bar, callout, download, gap, grid, inr, kpi_card, layout, legend_below, signed_bar, table)
from src.metrics.core import FIRST_DAY, LAST_DAY, Filters, customers, kpis, pnl_by, view  # noqa: E402
from src.metrics.totals import NotPublished  # noqa: E402

st.set_page_config(page_title="Zippto Night Owl", page_icon="🦉", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)


# ----------------------------------------------------------------------------- data
@st.cache_data(show_spinner="Loading validated data ...")
def load():
    return pd.read_parquet(DATA / "store_nights.parquet"), pd.read_parquet(DATA / "store_night_pnl.parquet"), pd.read_csv(DATA / "experiment_groups.csv")


store_nights, sn_pnl, users = load()
_st = view(Filters(), "store_id")[["city", "store_id"]].drop_duplicates().sort_values("store_id")


def kpi_row(k):
    c = st.columns(5)
    kpi_card(c[0], "Orders", f"{k['orders']:,}", f"{k['customers']:,} customers" if k["customers"] is not None else "customers: not published for this filter")
    kpi_card(c[1], "GMV", inr(k["gmv"]), f"net of refunds {inr(k['net_gmv'])}")
    kpi_card(c[2], "Net revenue", inr(k["net_revenue"]), "22% × (GMV−disc) + fee")
    kpi_card(c[3], "AOV", inr(k["aov"], 2), "GMV per order")
    kpi_card(c[4], "Contribution margin", inr(k["cm"]), "after store cost", "neg" if k["cm"] < 0 else "pos")
    gap(12)
    c += st.columns(4)
    kpi_card(c[5], "Margin / order", inr(k["cm_per_order"], 2), "CM per order", "neg" if k["cm_per_order"] < 0 else "pos")
    kpi_card(c[6], "Night share", f"{100 * k['night_share']:.2f}%", f"{k['night_orders']:,} night orders")
    kpi_card(c[7], "Night repeat rate", "-" if pd.isna(k["repeat_rate"]) else f"{100 * k['repeat_rate']:.2f}%",
             f"of {k['night_customers']:,} night customers" if k["night_customers"] is not None else "not published for this filter")
    kpi_card(c[8], "On-time", f"{100 * k['on_time']:.2f}%", "delivered ≤ promised")


# ----------------------------------------------------------------------------- sidebar
# Pages grouped by the job they do. Deep links: ?page=<start of the page name>
NAV = {"Decide": ["CFO Control Tower", "What-if Simulator", "Decision Risk & Pilots", "Risk Monitor", "Executive Overview"],
       "Economics": ["Night vs Day", "City Profitability", "Margin Drivers", "Profitability Intelligence", "Hourly Unit Economics"],
       "Customers & demand": ["Experiment Analysis", "Demand & Capacity", "Demand Forecast", "Customer Intelligence",
                              "Customer Behaviour & Retention", "Delivery Performance"],
       "Data & AI": ["Ask the Data (AI)", "Data Quality", "Metric Definitions"]}
PAGES = [p for g in NAV.values() for p in g]
ICON = {"CFO Control Tower": "flag", "What-if Simulator": "tune", "Decision Risk & Pilots": "casino", "Risk Monitor": "monitoring", "Executive Overview": "dashboard",
        "Night vs Day": "dark_mode", "City Profitability": "location_city", "Margin Drivers": "receipt_long", "Profitability Intelligence": "query_stats",
        "Hourly Unit Economics": "schedule", "Experiment Analysis": "science", "Demand & Capacity": "conversion_path", "Demand Forecast": "trending_up",
        "Customer Intelligence": "groups", "Customer Behaviour & Retention": "repeat", "Delivery Performance": "two_wheeler", "Ask the Data (AI)": "forum",
        "Data Quality": "verified", "Metric Definitions": "menu_book"}
# pages that react to the sidebar filters; the others show validated pipeline outputs only
FILTERED = ("Executive Overview", "Night vs Day", "City Profitability", "Hourly Unit Economics", "Customer Behaviour & Retention", "Delivery Performance")


def _norm(t):
    return " ".join(t.lower().replace("-", " ").replace("&", " ").split())


def _go(p):
    st.session_state["page"] = p
    st.query_params["page"] = _norm(p)      # the address bar always links to the open page


with st.sidebar:
    st.markdown('<div class="brand"><span class="mark" aria-hidden="true">☾</span>'
                '<div><b>Zippto Night Owl</b><small>Delivery economics</small></div></div>', unsafe_allow_html=True)
    _qp = st.query_params.get("page")
    if "page" not in st.session_state:
        st.session_state["page"] = next((p for p in PAGES if _qp and _norm(p).startswith(_norm(_qp))), PAGES[0])
    page = st.session_state["page"]
    for _g, _ps in NAV.items():
        st.markdown(f'<div class="navhead">{_g}</div>', unsafe_allow_html=True)
        for _p in _ps:
            st.button(_p, key=f"nav_{_p}", on_click=_go, args=(_p,), width="stretch", icon=f":material/{ICON[_p]}:",
                      type="primary" if _p == page else "tertiary")
    st.divider()
    _uses = page in FILTERED
    with st.expander("Filters" if _uses else "Filters (not used on this page)", expanded=_uses):
        since = st.toggle("Since launch only (28 Sep 2026 →)", value=True,
                          help="Official definition: orders on/after 28-Sep-2026 00:00 IST. Turn off to include weeks 1-8.")
        f_city = st.multiselect("City", CITIES)
        dmin, dmax = FIRST_DAY.date(), LAST_DAY.date()
        dr = st.date_input("Date range (IST)", (dmin, dmax), min_value=dmin, max_value=dmax)
        f_week = st.multiselect("Week", list(range(1, 17)), help="Week 1 starts Mon 3-Aug-2026; launch = week 9")
        f_band = st.multiselect("Hour band", ["00-04 Night", "06-12 Morning", "12-17 Afternoon", "17-22 Evening", "22-24 Late"])
        f_period = st.multiselect("Night / Day", ["Night", "Day"])
        f_group = st.multiselect("Experiment group", ["free_delivery", "control"])
        store_opts = list(_st.store_id if not f_city else _st[_st.city.isin(f_city)].store_id)
        f_store = st.multiselect("Store", store_opts)
        f_cohort = st.multiselect("Customer cohort (tenure at launch)", ["<3m", "3-6m", "6-12m", "12m+"])
        st.caption("The data behind this page is group totals of at least 10 orders. A combination of filters that would show smaller groups is not available.")
    st.caption("Night = 00:00–03:59 IST. Amounts in INR. ₹1 L = 100,000; ₹1 Cr = 10,000,000.")
    st.divider()
    try:
        _bi, _vr = table("build_info.json"), table("validation_report.json")
        st.caption(f"**Data through {_bi['data_through']}** (from {_bi['data_from']}) · built {_bi['built_at_utc']} · "
                   f"validation {_vr['passed']}/{_vr['checks']} checks pass")
    except Exception:
        st.caption("Data freshness unavailable (build_info.json missing).")
    for _f, _lbl in [("Zippto_Night_Owl_CFO_Memo.pdf", "CFO memo (PDF)"), ("Zippto_Night_Owl_Final_Report.pdf", "Final report (PDF)")]:
        if (DATA / _f).exists():
            st.download_button(_lbl, (DATA / _f).read_bytes(), file_name=_f, mime="application/pdf", key=f"pdf_{_f}",
                               width="stretch")

d_from, d_to = (dr if isinstance(dr, (list, tuple)) and len(dr) == 2 else (dmin, dmax))
F = Filters(cities=f_city or None, date_from=pd.Timestamp(d_from), date_to=pd.Timestamp(d_to), weeks=f_week or None,
            hour_bands=f_band or None, periods=f_period or None, groups=f_group or None, stores=f_store or None,
            cohorts=f_cohort or None, post_launch_only=since)


def O(*by):
    """Totals behind this page: filtered, and split so that they can be grouped by the given columns."""
    d = view(F, *by)
    if d.empty:
        st.warning("No orders match the current filters. Widen the date range or clear a filter in the sidebar.")
        st.stop()
    return d


def active_filters():
    parts = [f"Dates: {d_from:%d %b} to {d_to:%d %b}"] if F.has_dates() else []
    parts += [f"{k}: {', '.join(map(str, v))}" for k, v in
             [("City", f_city), ("Week", f_week), ("Band", f_band), ("Period", f_period), ("Group", f_group),
              ("Store", f_store), ("Cohort", f_cohort)] if v]
    parts.append("since launch" if since else "all 16 weeks")
    return " · ".join(parts)


# ============================================================================= pages
def _render_page():
    st.markdown(f'<div class="crumb">{next(g for g, ps in NAV.items() if page in ps)}</div>', unsafe_allow_html=True)
    if page == "CFO Control Tower":
        st.title("CFO Control Tower")
        ans, rec, pr = table("answers.json"), table("city_recommendations.csv"), table("whatif_presets.csv")
        sbe, ex, fsum = table("intel_store_breakeven.csv"), table("experiment_summary.json"), table("forecast_summary.json")
        st.caption("28 Sep – 22 Nov 2026  ·  All four cities  ·  Validated results  ·  Sidebar filters do not apply")
        prs = pr.set_index("scenario")
        nov = ex["novelty_early_vs_late"]
        ft = fsum["Total"]
        below = int((sbe.avg_orders_per_night < sbe.break_even_orders).sum())
        below_paid = int((sbe.avg_orders_per_night < sbe.break_even_orders_if_all_paid).sum())
        rsum, st_left = table("decision_risk_summary.json"), int(rec.recommended_night_stores.sum())
        st.markdown(
            '<div class="hero"><div class="eyebrow">RECOMMENDATION</div>'
            f'<div class="ask">Charge ₹25 per night order and keep {st_left} of 16 night stores open.</div>'
            '<div class="why">Most stores receive too few orders to cover the ₹2,300 nightly cost. The extra orders from free delivery earn less than the fees waived. '
            'Keep 4 stores in Bengaluru, 3 in Mumbai and 2 each in Gurugram and Hyderabad. Before closing any, loosen the 15-minute night promise.</div>'
            f'<div class="nums"><div><div class="n neg">{inr(ans["q06_cm_total_night"])}</div><div class="t">Observed night margin · 8 weeks</div></div>'
            f'<div><div class="n pos">+{inr(prs.loc["Base case", "cm"])}</div><div class="t">Modelled plan · 90% of demand follows</div></div>'
            f'<div><div class="n">{inr(prs.loc["Conservative", "cm"])} to {inr(prs.loc["Optimistic", "cm"])}</div><div class="t">Conservative to optimistic case</div></div>'
            f'<div><div class="n neg">{inr(rsum["plan_cm_refund_margin_discount_full"])}</div><div class="t">Refund margin reversed, discounts fully funded</div></div></div></div>',
            unsafe_allow_html=True)
        _df = table("whatif_demand_follow.csv").set_index("demand_that_follows_pct").plan_cm
        st.markdown(
            '<div class="callout limit"><b>Will 90% of night demand follow?</b> No night store has ever closed in the study period. '
            'Customers switch stores frequently, but we cannot measure how they would respond to permanently slower delivery. '
            f'The model assumes 90% retention. At 80% the plan earns {inr(_df[80])}. At 70% it loses {inr(abs(_df[70]))}. '
            f'Break-even is {table("facts.csv").set_index("fact").value["retention_needed"]:.0f}%. '
            'Review each city weekly in Demand &amp; Capacity and Risk Monitor.</div>', unsafe_allow_html=True)
        tour = [("1 · The loss", "Night vs Day"), ("2 · Experiment", "Experiment Analysis"), ("3 · Demand", "Demand & Capacity"),
                ("4 · Risk", "Decision Risk & Pilots"), ("5 · Simulator", "What-if Simulator"), ("6 · Copilot", "Ask the Data (AI)")]
        st.markdown('<div class="small"><b>Five-minute tour</b></div>', unsafe_allow_html=True)
        for _c, (_lbl, _p) in zip(st.columns(6), tour):
            _c.button(_lbl, key=f"tour_{_p}", on_click=_go, args=(_p,), width="stretch")
        gap(4)
        c = st.columns(6)
        kpi_card(c[0], "Night CM · 8 weeks", inr(ans["q06_cm_total_night"]), f"OBSERVED · {inr(ans['q06_cm_per_order_night'], 2)} per order", "neg")
        kpi_card(c[1], "Day CM per order", inr(ans["q06_cm_per_order_day"], 2), "OBSERVED · no fixed cost by day", "pos")
        kpi_card(c[2], "Night stores below break-even", f"{below} / {len(sbe)}", f"OBSERVED · {below_paid} even if all paid ₹25", "neg")
        kpi_card(c[3], "Free-delivery lift", f"+{ans['q12_lift_pct']:.1f}%",
                 f"CAUSAL · wk 9–10 {nov['lift_weeks_9_10_pct']:.0f}% → wk 15–16 {nov['lift_weeks_15_16_pct']:.1f}%")
        kpi_card(c[4], "Night orders · next 28 nights", f"{ft['forecast_28d_total']:,.0f}",
                 f"FORECAST · backtest WAPE {100 * ft['scores'][ft['best_model']]['WAPE']:.1f}%")
        kpi_card(c[5], "Recommended plan · 8 weeks", inr(prs.loc["Base case", "cm"]),
                 f"HYPOTHETICAL · range {inr(prs.loc['Conservative', 'cm'])} to {inr(prs.loc['Optimistic', 'cm'])}",
                 "pos" if prs.loc["Base case", "cm"] > 0 else "neg")
        st.markdown("")
        st.subheader("City decisions")
        MARK = {"Expand": "▲ Expand", "Maintain": "● Maintain", "Optimize": "◆ Optimize", "Restrict": "▼ Restrict"}
        cc = st.columns(4)
        for col, r in zip(cc, rec.set_index("city").reindex(CITIES).reset_index().itertuples()):
            tone = {"Expand": "pos", "Maintain": "pos", "Restrict": "neg"}.get(r.category)
            kpi_card(col, r.city, MARK.get(r.category, r.category),
                     f"{r.confidence} confidence · {int(r.recommended_night_stores)} night stores · base {inr(r.cm_recommended_base)}", tone)
            with col.expander("Action, evidence, assumptions"):
                st.markdown(f"**Action.** {r.action}\n\n**Evidence.** {r.evidence}\n\n**Assumptions.** {r.assumptions}")
                if not pd.isna(r.retention_break_even):
                    st.caption(f"Demand that must follow the remaining stores: {100 * r.retention_to_beat_waiting:.0f}% to beat "
                               f"keeping 4 stores, {100 * r.retention_break_even:.0f}% to beat closing nights (base case assumes 90%).")
        st.caption("Rules: Expand = paid 4-store P&L profitable in base and conservative cases with utilisation ≥ 110% of paid break-even; "
                   "Maintain = profitable in base case with 4 stores; Optimize = the smallest consolidation that is profitable in the base "
                   "case; Restrict = nothing is. Confidence = agreement of the three cases, Low if the needed retention is within 5 pp of "
                   "the assumed 90%.")
        download(rec, "city_recommendations.csv", "Download recommendations (CSV)")

        c1, c2 = st.columns(2)
        sb = sbe.sort_values(["city", "store_id"])
        fig = go.Figure()
        for cty in CITIES:
            d = sb[sb.city == cty]
            fig.add_trace(go.Bar(x=d.store_id, y=d.avg_orders_per_night, name=cty, marker=dict(color=CITY_COLOR[cty], line=dict(color="#fff", width=2)),
                                 hovertemplate="%{x}<br>%{y:.1f} orders per night<extra>" + cty + "</extra>"))
        fig.add_trace(go.Scatter(x=sb.store_id, y=sb.break_even_orders, name="Break-even (today's mix)", mode="markers",
                                 marker=dict(symbol="line-ew-open", size=16, color=NEG, line=dict(width=2)),
                                 hovertemplate="%{x}<br>break-even %{y:.1f}<extra></extra>"))
        fig.add_trace(go.Scatter(x=sb.store_id, y=sb.break_even_orders_if_all_paid, name="Break-even if all paid ₹25", mode="markers",
                                 marker=dict(symbol="line-ew-open", size=16, color=INK, line=dict(width=2)),
                                 hovertemplate="%{x}<br>paid break-even %{y:.1f}<extra></extra>"))
        fig = layout(fig, 380, "OBSERVED: orders per store-night vs break-even", "orders per night")
        legend_below(fig, rows=2)
        c1.plotly_chart(fig, width="stretch")
        fig = go.Figure(go.Bar(x=pr.scenario.replace("Observed (historical, 8 weeks)", "Today"), y=pr.cm, marker=dict(color=[INK2 if k == "OBSERVED" else (POS if v >= 0 else NEG)
                                                                        for k, v in zip(pr.kind, pr.cm)], line=dict(color="#fff", width=2)),
                               text=[inr(v) for v in pr.cm], textposition="outside", cliponaxis=False, textfont=dict(color=INK),
                               customdata=pr.assumptions, hovertemplate="%{x}<br>₹%{y:,.0f}<br>%{customdata}<extra></extra>"))
        fig.add_hline(y=0, line_color=AXIS)
        c2.plotly_chart(layout(fig, 380, "HYPOTHETICAL: recommended plan, 8-week night CM by scenario", "₹", legend=False), width="stretch")

        c3, c4 = st.columns(2)
        w = pd.DataFrame(ex["weekly"])
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=list(w.week_num) + list(w.week_num[::-1]), y=list(w.rel_lift_ci_high) + list(w.rel_lift_ci_low[::-1]),
                                 fill="toself", fillcolor="rgba(37,125,224,0.15)", line=dict(width=0), mode="lines", name="95% CI", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=w.week_num, y=w.rel_lift_pct, mode="lines+markers", name="Weekly lift", line=dict(color=S[0], width=2),
                                 marker=dict(size=8, line=dict(color="#fff", width=2)), hovertemplate="Week %{x}<br>%{y:.1f}%<extra></extra>"))
        fig.add_hline(y=0, line_color=AXIS)
        c3.plotly_chart(layout(fig, 300, "CAUSAL: lift in night orders from free delivery, by week", "% vs control", "week"), width="stretch")
        fc, hist = table("forecast_28d.csv"), table("forecast_history.csv")
        f, h = fc[fc.series == "Total"], hist[hist.series == "Total"].tail(28)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=list(f.date) + list(f.date[::-1]), y=list(f.hi95) + list(f.lo95[::-1]), fill="toself",
                                 fillcolor="rgba(37,125,224,0.12)", line=dict(width=0), mode="lines", name="95% interval", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=h.date, y=h.actual, name="Actual", mode="lines", line=dict(color=INK2, width=2)))
        fig.add_trace(go.Scatter(x=f.date, y=f.forecast, name="Forecast", mode="lines", line=dict(color=S[0], width=2, dash="dash")))
        c4.plotly_chart(layout(fig, 300, "FORECAST: night orders per night", "orders", "date"), width="stretch")

        st.subheader("Evidence and confidence")
        ev = pd.DataFrame([
            dict(finding="Night orders lose money; day orders make money", evidence="OBSERVED: full cleaned data, SQL = pandas",
                 confidence="High", caveat="Day carries no fixed store cost in the cost sheet: incremental economics"),
            dict(finding="Free delivery raises night orders but lowers margin per assigned user", evidence="CAUSAL: randomised, ITT, Welch + Holm",
                 confidence="High", caveat="8 weeks only"),
            dict(finding="The lift is a novelty effect, not a habit", evidence="CAUSAL by week + trend test",
                 confidence="High", caveat="Persistence after week 16 unobserved"),
            dict(finding="Customers are not tied to a store, so demand should follow", evidence="OBSERVED: routing is random; as-if closure test",
                 confidence="Medium", caveat="No night store has ever closed; the plan still assumes only 90%"),
            dict(finding=f"{below} of {len(sbe)} night stores are below break-even", evidence="OBSERVED", confidence="High",
                 caveat="Assumes constant variable margin per order"),
            dict(finding="Next 28 nights ≈ " + f"{ft['forecast_28d_total']:,.0f} orders", evidence="FORECAST: backtested, intervals checked",
                 confidence="Medium", caveat="Assumes pricing and network unchanged"),
            dict(finding="Recommended plan turns nights positive", evidence="HYPOTHETICAL: simulator, 3 cases",
                 confidence="Low–Medium", caveat="Negative in the conservative case or if refunds are written off; demand retention untested"),
        ])
        grid(ev)

        st.subheader("Risks and next actions")
        r1, r2 = st.columns(2)
        rb = rec.set_index("city").retention_break_even
        pt = table("decision_plan_total.csv").set_index("refund_treatment")
        wait = table("decision_cost_of_waiting.csv").query("refund_treatment == 'none'")
        opt3 = rsum["next_test_bengaluru_3"]
        two15 = table("port_promise.csv").query("stores == 2").within_15_min_pct
        r1.markdown("**Risks**\n"
                    f"* **Refund accounting can flip the answer.** The official margin ignores refunds. The plan makes {inr(pt.loc['none', 'cm'])} "
                    f"on that basis, {inr(pt.loc['margin', 'cm'])} if refunds reverse the goods margin, and {inr(pt.loc['full', 'cm'])} if they are "
                    "written off in full.\n"
                    f"* **Consolidation may lose demand.** To beat closing nights, Gurugram needs ≥{100 * rb['Gurugram']:.0f}% and Hyderabad "
                    f"≥{100 * rb['Hyderabad']:.0f}% of night demand to follow; the base case assumes 90%, which was never measured.\n"
                    "* **Fees above ₹25 were never tested.** The simulator extrapolates linearly beyond ₹25.\n"
                    f"* **Discounts are a second open question.** If Zippto funds them in full, the plan makes {inr(rsum['plan_cm_discount_full'])}.\n"
                    f"* **The 15-minute promise will not survive 2 stores.** On time is {ans['q05_on_time_night_pct']:.0f}% today and could drop to "
                    f"{two15.min():.0f}–{two15.max():.0f}%. Promise 20–25 minutes first.\n"
                    "* **Store cost may not be fully avoidable.** The plan assumes a closed store-night saves the whole ₹2,300.")
        r2.markdown("**Next 30 / 60 / 90 days**\n"
                    "* **30 days:** end the free-delivery waiver and charge ₹25 everywhere. Move Gurugram and Hyderabad to 2 night stores and Mumbai "
                    f"to 3. Each week of delay costs about {inr(wait.cost_of_waiting_per_week.sum())}. Ask finance how refunds and store cost are booked.\n"
                    "* **60 days:** review 8-week cumulative retention, on-time % and orders per store-night against the paid break-even (≈37). "
                    f"Close nights where retention is below break-even ({100 * rb['Gurugram']:.0f}% Gurugram, {100 * rb['Hyderabad']:.0f}% Hyderabad, "
                    f"{100 * rb['Mumbai']:.0f}% Mumbai).\n"
                    f"* **90 days:** test 3 night stores in Bengaluru (modelled {inr(opt3['gain'])} better than 4, but at {opt3['orders_per_store_night']:.0f} "
                    "orders per store-night, a load not yet seen on average); test a ₹35 fee in one city; re-forecast.")
        q = st.columns(4)
        vr = table("validation_report.json")
        kpi_card(q[0], "Data validation", f"{vr['passed']}/{vr['checks']}", "checks pass")
        kpi_card(q[1], "SQL vs pandas", "reconciled", "12 answers, 2 implementations")
        try:
            pv = pd.DataFrame(table("powerbi_validation_results.json"))
            kpi_card(q[2], "Power BI measures", f"{(pv.status == 'PASS').sum()}/{len(pv)}", "DAX logic emulated vs SQL/Python")
        except Exception:
            kpi_card(q[2], "Power BI measures", "-", "validation not found")
        try:
            ae = table("ai_eval_results.json")
            kpi_card(q[3], "AI copilot evaluation", f"{ae['n_passed']}/{ae['n_cases']}", f"{ae['n_attacks_blocked']}/{ae['n_attacks']} SQL attacks blocked")
        except Exception:
            kpi_card(q[3], "AI copilot evaluation", "-", "results not found")

    elif page == "Decision Risk & Pilots":
        st.title("Decision Risk & Pilots")
        st.caption("How sure is the plan, what would overturn it, and what should be measured · HYPOTHETICAL: 8 weeks of night contribution "
                   "margin with everyone paying ₹25 · sidebar filters do not apply")
        RL = {"none": "Official: refunds not deducted", "margin": "Refunds reverse the goods margin", "full": "Refunds written off in full"}
        a, b = st.columns([3, 2])
        ref = a.radio("How are refunds booked?", list(RL), format_func=RL.get, horizontal=True, key="risk_ref",
                      help="The official margin definition does not deduct refunds and the dataset does not say whether refunded goods are recovered.")
        keep = b.slider("Night demand that follows the remaining stores (%)", 50, 100, 90, 1, key="risk_keep",
                        help="Never measured. The base case assumes 90%. Applies only where stores close.") / 100
        op = table("decision_city_options.csv").query("refund_treatment == @ref").copy()
        fx, scale = op.stores * 56 * 2300, np.where(op.stores.between(1, 3), keep / 0.9, 1.0)   # CM is linear in retention
        for col in ("cm", "cm_lo95", "cm_hi95"):
            op[col] = (op[col] + fx) * scale - fx
        op["orders_per_store_night"] *= scale
        plan = op[op.recommended].set_index("city")
        okd = op[op.load_observed]
        best = okd.loc[okd.groupby("city").cm.idxmax()].set_index("city")
        pt = table("decision_plan_total.csv").set_index("refund_treatment").loc[ref]
        mc = table("decision_monte_carlo.csv")
        m1 = mc.query("refund_treatment == @ref").set_index("prior")
        wait4 = op[op.stores == 4].set_index("city").cm
        c = st.columns(4)
        kpi_card(c[0], f"Plan · {keep:.0%} follows", inr(plan.cm.sum()),
                 f"at 90%: {inr(pt.cm)}, 95% sampling interval {inr(pt.cm_lo95)} to {inr(pt.cm_hi95)}", "pos" if plan.cm.sum() > 0 else "neg")
        kpi_card(c[1], "Same fee, still 4 stores each", inr(wait4.sum()), f"plan is {inr((plan.cm.sum() - wait4.sum()) / 8)} a week better"
                 if plan.cm.sum() > wait4.sum() else "better than the plan at this retention", "pos" if wait4.sum() > 0 else "neg")
        _p = lambda x: "&gt;99%" if x > .995 else "&lt;1%" if x < .005 else f"{100 * x:.0f}%"
        kpi_card(c[2], "Chance the plan makes money", _p(m1.loc["central", "p_positive"]),
                 f"JUDGEMENT, not the slider · retention 70/90/100% · {_p(m1.loc['pessimistic', 'p_positive'])} with 60/80/100%")
        diff = [x for x in CITIES if best.loc[x, "stores"] != plan.loc[x, "stores"]]
        kpi_card(c[3], "Cities where the plan is not best", f"{len(diff)} of 4", ", ".join(f"{x}: {best.loc[x, 'option'].lower()}" for x in diff) or
                 "the plan is the best option everywhere", "neg" if diff else "pos")
        st.markdown("")
        st.markdown('<div class="callout"><b>Read this first.</b> Gurugram and Hyderabad should leave 4 stores now, because 4 is the worst option at '
                    'almost any retention. What is still open is whether 2 stores beats closing. Mumbai at 3 stores has room to spare: it needs 76% of demand to follow on the official margin. If finance writes '
                    'refunds off in full, no city makes money with today\'s loads and nights should close.</div>', unsafe_allow_html=True)

        st.subheader("Options by city")
        from plotly.subplots import make_subplots
        fig = make_subplots(rows=1, cols=4, shared_yaxes=True, subplot_titles=CITIES, horizontal_spacing=0.03)
        for i, cty in enumerate(CITIES, 1):
            d = op[op.city == cty].sort_values("stores", ascending=False)
            star = d[d.recommended].iloc[0]
            fig.add_annotation(x=max(star.cm_hi95, 0), y=star.option, text="<b>★ plan</b>", showarrow=False, xanchor="left", xshift=6,
                               font=dict(color=INK, size=12), row=1, col=i)
            fig.add_trace(go.Bar(x=d.cm, y=d.option, orientation="h", showlegend=False, width=0.6,
                                 marker=dict(color=[(POS if v >= 0 else NEG) if ok else "#d9d9d9" for v, ok in zip(d.cm, d.load_observed)]),
                                 error_x=dict(type="data", symmetric=False, array=d.cm_hi95 - d.cm, arrayminus=d.cm - d.cm_lo95, color=INK2, thickness=1.2, width=3),
                                 customdata=np.column_stack([d.cm_lo95, d.cm_hi95, d.orders_per_store_night]),
                                 hovertemplate="%{y}<br>CM ₹%{x:,.0f}<br>95% sampling interval ₹%{customdata[0]:,.0f} to ₹%{customdata[1]:,.0f}"
                                               "<br>%{customdata[2]:.0f} orders per store-night<extra>" + cty + "</extra>"), 1, i)
        fig = layout(fig, 300, legend=False)
        fig.update_layout(margin=dict(t=34))
        fig.update_xaxes(range=[min(-3.2e5, op.cm_lo95.min() * 1.05), max(3.2e5, op.cm_hi95.max() * 1.05)], showgrid=True, gridcolor=GRID,
                         zeroline=True, zerolinecolor=AXIS, nticks=5)
        fig.update_yaxes(categoryorder="array", categoryarray=["Close nights", "2 stores", "3 stores", "4 stores"])
        st.plotly_chart(fig, width="stretch")
        st.caption("Blue makes money, red loses money. Grey = would push a store above the busiest city's average load "
                   f"({op.busiest_city_average_load.iloc[0]:.0f} orders per store-night), which nobody has shown it can sustain, so it is never "
                   "called best. Whiskers: 95% sampling interval.")

        c1, c2 = st.columns(2)
        rm = table("decision_retention_map.csv").query("refund_treatment == @ref")
        fig = go.Figure()
        for cty in [x for x in CITIES if x in set(rm.city)]:
            d = rm[rm.city == cty]
            fig.add_trace(go.Scatter(x=100 * d.retention, y=d.cm, name=f"{cty} ({int(d.stores.iloc[0])} stores)", mode="lines",
                                     line=dict(color=CITY_COLOR[cty], width=2), customdata=100 * d.p_positive,
                                     hovertemplate="%{x:.0f}% follows<br>CM ₹%{y:,.0f}<br>positive in %{customdata:.0f}% of samples<extra>" + cty + "</extra>"))
        fig.add_hline(y=0, line_color=INK2, line_width=1, annotation_text="closing nights = 0", annotation_position="bottom right", annotation_font_color=INK2)
        fig.add_vline(x=100 * keep, line_dash="dot", line_color=INK2)
        fig = layout(fig, 360, "How much demand has to follow?", "8-week night CM (₹)", "% of night demand retained")
        legend_below(fig)
        c1.plotly_chart(fig, width="stretch")
        tor = table("decision_tornado.csv").sort_values("swing")
        base = tor.base_cm.iloc[0]
        fig = go.Figure()
        for side, col, nm in [("cm_low", NEG, "Unfavourable"), ("cm_high", POS, "Favourable")]:
            fig.add_trace(go.Bar(y=tor.driver, x=tor[side] - base, base=base, orientation="h", name=nm, marker=dict(color=col, line=dict(color="#fff", width=2)),
                                 customdata=np.column_stack([tor[side], tor["low_setting" if side == "cm_low" else "high_setting"]]),
                                 hovertemplate="%{y}: %{customdata[1]}<br>plan ₹%{customdata[0]:,.0f}<extra></extra>"))
        fig.add_vline(x=0, line_color=INK2, line_width=1)
        fig = layout(fig, 360, "What moves the plan most?", None, "plan total, 8 weeks (₹)")
        legend_below(fig).update_layout(barmode="overlay")
        c2.plotly_chart(fig, width="stretch")
        c2.caption(f"One change at a time from the official plan ({inr(base)}, 90% retained). Ranges: retention 80–100%, rider ±10%, others ±5% "
                   "(illustrative); sampling noise is measured; refund treatment is an accounting choice.")

        st.subheader("What to measure, and when to stop")
        pp, pr_ = table("pilot_precision.csv").query("pilot_weeks == 8").set_index("city"), table("pilot_rules.csv")
        cw = table("decision_cost_of_waiting.csv").query("refund_treatment == @ref").set_index("city")
        wr = pr_[pr_.true_retention.str.startswith("as assumed")].set_index(["city", "rule"]).p_wrong.unstack()
        two, cum = [next(x for x in wr.columns if x.startswith(k)) for k in ("2 consecutive", "Cumulative")]
        thr = lambda v: "always" if v <= 0 else "never" if v > 1 else f"{100 * v:.0f}% follows"
        grid(pd.DataFrame([{
            "City": x, "Move to": f"{int(r.stores)} stores", "Waiting costs / week": inr(r.cost_of_waiting_per_week),
            "Beats 4 stores if": thr(r.retention_to_beat_waiting), "Beats closing if": thr(r.retention_to_beat_closing),
            "8 weeks can detect": f"{pp.loc[x, 'smallest_detectable_gap_pp']:.1f} pts",
            "Settles it?": "Yes" if pp.loc[x, "conclusive"] else "No, too close",
            "Wrong stop, 2 bad weeks": f"{100 * wr.loc[x, two]:.0f}%", "Wrong stop, 8-week total": f"{100 * wr.loc[x, cum]:.0f}%"}
            for x, r in cw.iterrows()]))
        st.caption("Waiting costs assume 90% of demand follows. Detectable gap and wrong-stop rates are for the official margin, one-sided 5% test at 80% power, true retention 90%. \"Wrong stop\" = "
                   "closing a city that should stay open. Use cumulative retention over 8 weeks, not two bad weeks in a row. A longer pilot does "
                   "not help much: the baseline from the control group is itself uncertain.")
        with st.expander("Method, assumptions and what is not modelled"):
            st.markdown(
                "* **Sampling interval:** 4,000 bootstrap resamples of assigned users, so one customer's orders stay together.\n"
                "* **Chance of making money:** 20,000 simulations combining that noise with a prior on retention (min / most likely / max). The "
                "prior is an opinion; replace it if you have a better one.\n"
                "* **Free-delivery lift is irrelevant here.** Everyone pays ₹25 in every option, and the control group already shows demand at ₹25.\n"
                "* **Not modelled:** cost of closing or reopening a store, delivery distance, customer lifetime value, competitor response. "
                "The plan assumes a closed store-night saves the full ₹2,300.\n"
                "* **Code:** `src/decision/risk.py`; tables `decision_*.csv` and `pilot_*.csv`.")
            grid(mc.assign(refund_treatment=mc.refund_treatment.map(RL)).round({"mean": 0, "p05": 0, "p50": 0, "p95": 0, "p_positive": 3}))
        download(table("decision_city_options.csv"), "decision_city_options.csv", "Download all options (CSV)")

    elif page == "Risk Monitor":
        views.risk_monitor()

    elif page == "Demand & Capacity":
        views.demand_capacity()

    elif page == "Margin Drivers":
        views.margin_drivers()

    elif page == "Executive Overview":
        st.title("Executive Overview")
        st.caption(f"Cleaned delivered orders · {active_filters()}")
        k = kpis(O("period"), store_nights, F)
        kpi_row(k)
        _rec = table("city_recommendations.csv").set_index("city")
        _plan = " · ".join(f"{c} {int(_rec.loc[c, 'recommended_night_stores'])}" for c in CITIES)
        callout("<b>Network decision · all cities since launch</b><br>"
                "Night margin was <b>−₹21.52 per order</b> over 8 weeks. Day orders earned <b>+₹97.17</b> each before fixed costs. "
                f"Charge ₹25 per night order and keep 11 stores open ({_plan}). "
                f"At 90% assumed demand retention, the hypothetical plan earns <b>{inr(_rec.cm_recommended_base.sum())}</b> "
                f"over 8 weeks. The conservative case is {inr(_rec.cm_recommended_conservative.sum())}. "
                "Filters change the charts and cards only.")
        c1, c2 = st.columns([1, 1])
        pp = pnl_by(O("period"), ["period"])
        pp["cm_full"] = pp["cm"]  # allocated store cost already in cm; zero-order nights: none
        c1.plotly_chart(signed_bar(pp, "period", "cm_per_order", title="Contribution margin per order (₹)", ytitle="₹ per order"),
                        width="stretch")
        _c = O("city", "period")
        cn = pnl_by(_c[_c.is_night], ["city"]).sort_values("cm_per_order")
        if not cn.empty:
            c2.plotly_chart(signed_bar(cn, "city", "cm_per_order", title="Night CM per order by city (₹)", ytitle="₹ per night order"),
                            width="stretch")
        wk = pnl_by(O("week_num", "period"), ["week_num", "period"]).sort_values("week_num")
        c3, c4 = st.columns(2)
        fig = go.Figure()
        for p in ["Day", "Night"]:
            d = wk[wk.period == p]
            fig.add_trace(go.Scatter(x=d.week_num, y=d.gmv, name=p, mode="lines+markers", line=dict(color=PERIOD_COLOR[p], width=2),
                                     marker=dict(size=8, line=dict(color="#fff", width=2)), hovertemplate="Week %{x}<br>GMV ₹%{y:,.0f}<extra>" + p + "</extra>"))
        c3.plotly_chart(layout(fig, 320, "Weekly GMV (₹)", "₹", "Week"), width="stretch")
        fig = go.Figure()
        for p in ["Day", "Night"]:
            d = wk[wk.period == p]
            fig.add_trace(go.Scatter(x=d.week_num, y=d.cm, name=p, mode="lines+markers", line=dict(color=PERIOD_COLOR[p], width=2),
                                     marker=dict(size=8, line=dict(color="#fff", width=2)), hovertemplate="Week %{x}<br>CM ₹%{y:,.0f}<extra>" + p + "</extra>"))
        fig.add_hline(y=0, line_color=AXIS)
        c4.plotly_chart(layout(fig, 320, "Weekly contribution margin (₹)", "₹", "Week"), width="stretch")
        st.markdown("**Three facts behind the decision**")
        a, b, c = st.columns(3)
        a.info("**Fixed store cost is the problem.** Night variable margin is +₹48.71/order, but each night order carries ₹70.23 "
               "of store cost. Break-even needs ~47 orders per store-night; the average is 32.7 (only 12% of store-nights clear it).")
        b.info("**Free delivery buys orders at a loss.** +14.9% night orders per assigned user (95% CI +10.0% to +19.7%), but night "
               "variable margin per user −31% and total margin per user −₹7.47. The lift fades: +32% in weeks 9–10 → +3.7% in weeks 15–16.")
        c.info("**City volume decides it.** If everyone paid ₹25 with today's 4 night stores per city (modelled), Bengaluru would make "
               f"{inr(_rec.loc['Bengaluru', 'cm_all_pay_4_stores_base'])} per 8 weeks, but Mumbai "
               f"{inr(_rec.loc['Mumbai', 'cm_all_pay_4_stores_base'])}, Gurugram {inr(_rec.loc['Gurugram', 'cm_all_pay_4_stores_base'])} "
               f"and Hyderabad {inr(_rec.loc['Hyderabad', 'cm_all_pay_4_stores_base'])}. Only fewer stores fix the last three "
               "(Hyderabad and Gurugram run at ≈23 orders per store-night vs a paid break-even of ≈37).")

    elif page == "Night vs Day":
        st.title("Night vs Day Performance")
        st.caption(active_filters())
        rows, _pd = [], O("period")
        for p in ["Night", "Day"]:
            d = _pd[_pd.period == p]
            if d.empty:
                continue
            k = kpis(d)
            rows.append(dict(period=p, orders=k["orders"], aov=k["aov"], net_revenue_per_order=k["net_revenue"] / k["orders"],
                             rider_cost_per_order=k["rider_cost"] / k["orders"], store_cost_per_order=k["store_cost"] / k["orders"],
                             cm_per_order=k["cm_per_order"], on_time_pct=100 * k["on_time"], refund_rate_pct=100 * k["refund_rate"],
                             discount_pct_gmv=100 * k["discount"] / k["gmv"]))
        cmp_ = pd.DataFrame(rows)
        grid(cmp_.style.format({c: "{:,.2f}" for c in cmp_.columns if c not in ("period", "orders")} | {"orders": "{:,}"}))
        c = st.columns(4)
        for i, (m, t) in enumerate([("aov", "AOV (₹)"), ("cm_per_order", "CM per order (₹)"), ("on_time_pct", "On-time %"),
                                    ("refund_rate_pct", "Refunds, % of GMV")]):
            c[i].plotly_chart(bar(cmp_, "period", m, color="period", cmap=PERIOD_COLOR, h=300, title=t,
                                  text_fmt=lambda v: f"{v:,.2f}"), width="stretch")
        st.subheader("Cost decomposition per order (₹)")
        wf = table("econ_waterfall.csv")
        pick = st.segmented_control("Period", ["Night", "Day"], default="Night") or "Night"
        w = wf[wf.period == pick]
        steps = w[~w.step.isin(["GMV", "- Discount", "= Net goods value"])]
        ms = ["absolute"] + ["relative" if not s.startswith("=") else "total" for s in steps.step[1:]]
        fig = go.Figure(go.Waterfall(x=steps.step, y=steps.per_order_inr, measure=ms, text=[f"{v:,.2f}" for v in steps.per_order_inr],
                                     textposition="outside", connector=dict(line=dict(color=AXIS)),
                                     increasing=dict(marker=dict(color=POS)), decreasing=dict(marker=dict(color=NEG)),
                                     totals=dict(marker=dict(color="#666666"))))
        st.plotly_chart(layout(fig, 380, f"{pick}: goods margin → contribution margin, per order (unfiltered since-launch)", "₹ per order", legend=False),
                        width="stretch")
        st.caption("Night promise is 15 minutes vs 10 by day, so night on-time % is not like-for-like. Refunds are not part of the "
                   "official CM; refund-adjusted CM: night −₹24.36 (refund reverses 22% take) / −₹34.44 (full write-off).")
        grid(table("econ_refund_sensitivity.csv").round(2))

    elif page == "City Profitability":
        st.title("City Profitability")
        st.caption(active_filters())
        cp = pnl_by(O("city", "period"), ["city", "period"])
        c1, c2 = st.columns(2)
        n = cp[cp.period == "Night"].sort_values("cm_per_order")
        if not n.empty:
            c1.plotly_chart(signed_bar(n, "city", "cm_per_order", title="Night CM per order (₹), most negative first",
                                       ytitle="₹ per night order"), width="stretch")
        c2.plotly_chart(bar(cp, "city", "cm", color="period", cmap=PERIOD_COLOR, title="Total contribution margin (₹)", ytitle="₹"),
                        width="stretch")
        st.subheader("City P&L (drill-down)")
        show = cp[["city", "period", "orders", "gmv", "net_revenue", "rider_cost", "packaging_cost", "store_cost", "cm", "aov",
                   "cm_per_order"]]
        grid(show.style.format({c: "{:,.2f}" for c in show.columns if c not in ("city", "period", "orders")} | {"orders": "{:,}"}))
        download(show, "city_pnl.csv")
        st.subheader("Night stores: P&L and break-even")
        _s = O("store_id", "period", "is_post_launch")
        sp = pnl_by(_s[_s.is_night & _s.is_post_launch], ["store_id", "city"])
        if not sp.empty:
            nights = store_nights.groupby("store_id").agg(nights=("night_date", "size"), avg_orders=("n_orders", "mean"))
            sp = sp.join(nights, on="store_id")
            sp["break_even_orders_per_night"] = 2300 / sp["variable_cm_per_order"]
            lossn = sn_pnl.groupby("store_id").night_cm.apply(lambda x: (x < 0).mean())
            sp["share_of_nights_losing"] = sp.store_id.map(lossn)
            sp = sp.sort_values("cm_per_order")
            fig = go.Figure()
            for cty in CITIES:
                d = sp[sp.city == cty]
                fig.add_trace(go.Bar(x=d.store_id, y=d.avg_orders, name=cty, marker=dict(color=CITY_COLOR[cty], line=dict(color="#fff", width=2)),
                                     hovertemplate="%{x}<br>%{y:.1f} orders/night<extra>" + cty + "</extra>"))
            fig.add_hline(y=float(sp.break_even_orders_per_night.median()), line_dash="dash", line_color=NEG,
                          annotation_text=f"break-even ≈ {sp.break_even_orders_per_night.median():.0f} orders/night",
                          annotation_font_color=INK)
            st.plotly_chart(layout(fig, 340, "Average delivered orders per store-night vs break-even", "orders per night"),
                            width="stretch")
            tbl = sp[["store_id", "city", "orders", "avg_orders", "variable_cm_per_order", "cm_per_order", "cm",
                      "break_even_orders_per_night", "share_of_nights_losing"]]
            grid(tbl.style.format({"avg_orders": "{:.1f}", "variable_cm_per_order": "{:.2f}", "cm_per_order": "{:.2f}",
                                           "cm": "{:,.0f}", "break_even_orders_per_night": "{:.1f}", "share_of_nights_losing": "{:.0%}"}))
            download(tbl, "store_night_pnl.csv")
            st.subheader("Store × night heatmap: orders per store-night")
            hm = store_nights.copy()
            if f_city:
                hm = hm[hm.city.isin(f_city)]
            piv = hm.pivot_table(index="store_id", columns="night_date", values="n_orders")
            fig = go.Figure(go.Heatmap(z=piv.values, x=[d.strftime("%d %b") for d in piv.columns], y=piv.index,
                                       colorscale=SEQUENTIAL, colorbar=dict(title="orders"),
                                       hovertemplate="%{y} · %{x}<br>%{z} orders<extra></extra>", xgap=1, ygap=1))
            st.plotly_chart(layout(fig, 460, None, None, None, legend=False), width="stretch")

    elif page == "Profitability Intelligence":
        st.title("Profitability Intelligence")
        st.caption("Validated pipeline outputs since launch (sidebar filters do not apply). Store cost: ₹2,300 per night-enabled "
                   "store-night, spread over that night's orders.")
        intel = table("intel_summary.json")
        c = st.columns(5)
        kpi_card(c[0], "Break-even / store-night", f"{intel['break_even_orders_blended']:.1f}", f"{intel['break_even_orders_paid']:.1f} if all paid ₹25")
        kpi_card(c[1], "Marginal CM of 1 more night order", inr(intel["marginal_cm_per_extra_night_order"], 2), "store cost already sunk", "pos")
        kpi_card(c[2], "Fixed share of night cost", f"{100 * intel['night_fixed_share_of_cost']:.1f}%", "store cost / total cost")
        kpi_card(c[3], "Rider-cost cut to break even", f"{intel['rider_cost_change_needed_for_break_even_pct']:.1f}%", "alone, nothing else changed")
        kpi_card(c[4], "Night fees waived · 8 wk", inr(intel["waived_fee_8wk"]), "free-delivery arm", "neg")
        st.markdown("")
        t1, t2, t3, t4, t5, t6 = st.tabs(["City × hour", "Store × hour", "CM decomposition", "Cost structure & sensitivity",
                                          "Discount & refund leakage", "Customer value"])
        with t1:
            ch = table("intel_city_hour.csv")
            met = st.segmented_control("Metric", ["cm_po", "vcm_po", "orders_per_day"], default="cm_po", key="ch_m",
                                       format_func=lambda m: {"cm_po": "CM per order", "vcm_po": "Variable CM per order",
                                                              "orders_per_day": "Orders per day"}[m]) or "cm_po"
            piv = ch.pivot_table(index="city", columns="hour_ist", values=met).reindex(CITIES)
            div = met != "orders_per_day"
            lim = float(np.nanmax(np.abs(piv.values)))
            fig = go.Figure(go.Heatmap(z=piv.values, x=[f"{h:02d}" for h in piv.columns], y=piv.index,
                                       colorscale=DIVERGING if div else SEQUENTIAL,
                                       zmin=-lim if div else 0, zmax=lim, zmid=0 if div else None,
                                       text=np.round(piv.values, 0), texttemplate="%{text}", textfont=dict(size=10),
                                       hovertemplate="%{y} · %{x}:00<br>%{z:,.2f}<extra></extra>", xgap=2, ygap=2))
            st.plotly_chart(layout(fig, 300, None, None, "IST hour (no orders 04:00–05:59)", legend=False).update_xaxes(type="category"), width="stretch")
            _hrs = lambda key: ", ".join("%02d:00" % h["hour_ist"] for h in intel[key])
            st.caption(f"Most profitable hours by total CM: {_hrs('most_profitable_hours_by_total_cm')}; "
                       f"by CM per order: {_hrs('most_profitable_hours_by_cm_per_order')}. "
                       f"Worst hour: {intel['worst_hour']['hour_ist']:02d}:00 ({inr(intel['worst_hour']['cm_po'], 2)} per order).")
            download(ch, "city_hour.csv")
        with t2:
            sh = table("intel_store_hour.csv")
            piv = sh.pivot_table(index="store_id", columns="hour_ist", values="cm_po")
            lim = float(np.nanmax(np.abs(piv.values)))
            fig = go.Figure(go.Heatmap(z=piv.values, x=[f"{h:02d}:00" for h in piv.columns], y=piv.index, colorscale=DIVERGING,
                                       zmin=-lim, zmax=lim, zmid=0, text=np.round(piv.values, 0), texttemplate="%{text}",
                                       textfont=dict(size=10), hovertemplate="%{y} · %{x}<br>CM ₹%{z:.2f}/order<extra></extra>", xgap=2, ygap=2))
            st.plotly_chart(layout(fig, 520, "Night CM per order by store and hour (₹)", None, None, legend=False), width="stretch")
            grid(table("intel_store_breakeven.csv").round(2))
        with t3:
            dc = table("intel_decomposition.csv")
            grid(dc.round(2))
            n = dc[dc.period == "Night"]
            fig = go.Figure()
            for comp, col, nm in [("net_revenue_po", S[0], "Net revenue"), ("rider_cost_po", S[1], "Rider"),
                                  ("packaging_po", S[3], "Packaging"), ("store_cost_po", S[7], "Store")]:
                fig.add_trace(go.Bar(x=n.city, y=n[comp] if comp == "net_revenue_po" else -n[comp], name=nm,
                                     marker=dict(color=col, line=dict(color="#fff", width=2))))
            fig.add_trace(go.Scatter(x=n.city, y=n.cm_po, name="CM per order", mode="markers", marker=dict(size=12, color=INK, symbol="diamond")))
            fig.update_layout(barmode="relative")
            st.plotly_chart(layout(fig, 360, "Night: revenue and costs per order (₹), costs shown negative", "₹ per order"), width="stretch")
            grid(table("intel_marginal.csv").round(2))
        with t4:
            grid(table("intel_cost_structure.csv").round(3))
            rs = table("intel_rider_sensitivity.csv")
            fig = go.Figure(go.Scatter(x=rs.rider_cost_change_pct, y=rs.night_cm_8wk, mode="lines+markers", line=dict(color=S[0], width=2),
                                       marker=dict(size=8), hovertemplate="rider cost %{x:+d}%<br>night CM ₹%{y:,.0f}<extra></extra>"))
            fig.add_hline(y=0, line_color=AXIS)
            st.plotly_chart(layout(fig, 320, "Delivery (rider) cost sensitivity: 8-week night CM", "₹", "rider cost change (%)", legend=False),
                            width="stretch")
            st.caption("Each point changes only the rider cost; volume and fees as observed (observed data, cost lever hypothetical).")
        with t5:
            lk = table("intel_leakage.csv")
            grid(lk.round(2))
            st.caption("Leakage = discounts, refunds and waived fees as a share of GMV. Refunds are reported but not part of the official CM.")
        with t6:
            cv = table("intel_customer_value.csv")
            st.plotly_chart(bar(cv, "decile", "share_of_total_cm_pct", title="Share of total CM by customer decile (D10 = most valuable)",
                                ytitle="% of CM", text_fmt=lambda v: f"{v:.1f}%"), width="stretch")
            cvs = intel["customer_value"]
            st.caption(f"Top 10% of customers earn {cvs['top10_share_pct']:.1f}% of CM; {cvs['negative_cm_customers']:,} customers have "
                       f"negative CM; {cvs['night_customers_negative_night_cm_pct']:.1f}% of night customers lose money at night.")
            grid(cv.round(2))

    elif page == "Hourly Unit Economics":
        st.title("Hourly Unit Economics")
        st.caption(active_filters())
        h = pnl_by(O("hour_ist"), ["hour_ist"]).sort_values("hour_ist")
        c1, c2 = st.columns(2)
        c1.plotly_chart(signed_bar(h, "hour_ist", "cm_per_order", title="CM per order by IST hour (₹)", ytitle="₹ per order"),
                        width="stretch")
        c2.plotly_chart(bar(h, "hour_ist", "orders", title="Orders by IST hour", ytitle="orders", xtitle="hour"), width="stretch")
        st.subheader("Hourly contribution-margin heatmap (₹ per order)")
        hc = pnl_by(O("city", "hour_ist"), ["city", "hour_ist"])
        piv = hc.pivot_table(index="city", columns="hour_ist", values="cm_per_order").reindex([c for c in CITIES if c in hc.city.unique()])
        lim = float(np.nanmax(np.abs(piv.values))) if piv.size else 1
        fig = go.Figure(go.Heatmap(z=piv.values, x=[f"{c:02d}" for c in piv.columns], y=piv.index, colorscale=DIVERGING,
                                   zmin=-lim, zmax=lim, zmid=0, text=np.round(piv.values, 0), texttemplate="%{text}",
                                   textfont=dict(size=10), colorbar=dict(title="₹/order"),
                                   hovertemplate="%{y} · %{x}:00<br>CM ₹%{z:.2f}/order<extra></extra>", xgap=2, ygap=2))
        st.plotly_chart(layout(fig, 300, None, None, "IST hour", legend=False).update_xaxes(type="category"), width="stretch")
        st.subheader("Cost stack per order by hour (₹)")
        hh = h.copy()
        for c in ["net_revenue", "rider_cost", "packaging_cost", "store_cost"]:
            hh[c + "_po"] = hh[c] / hh.orders
        fig = go.Figure()
        for c, col, nm in [("rider_cost_po", S[1], "Rider"), ("packaging_cost_po", S[3], "Packaging"), ("store_cost_po", S[7], "Night store")]:
            fig.add_trace(go.Bar(x=hh.hour_ist, y=hh[c], name=nm, marker=dict(color=col, line=dict(color="#fff", width=2))))
        fig.add_trace(go.Scatter(x=hh.hour_ist, y=hh.net_revenue_po, name="Net revenue per order", mode="lines+markers",
                                 line=dict(color=INK, width=2), marker=dict(size=8)))
        fig.update_layout(barmode="stack")
        st.plotly_chart(layout(fig, 360, "Costs per order (stacked) vs net revenue per order", "₹ per order", "IST hour"),
                        width="stretch")
        st.caption("Night hours: rider ₹58 (vs ₹34 by day) plus ~₹70 of store cost against ~₹114 of net revenue. The store cost is a fixed "
                   "₹2,300 block per store-night spread over its orders, so 03:00 orders are not 'cheaper' to cut on their own: "
                   "closing an hour saves store cost only if staffing for that hour is actually removed.")
        download(h, "hourly_pnl.csv")

    elif page == "Customer Behaviour & Retention":
        st.title("Customer Behaviour & Retention")
        st.caption(active_filters())
        # night exists only since launch, so the counts are the same with the toggle off
        nc = customers(replace(F, post_launch_only=True), "Night")
        note = "not published for this filter"
        c = st.columns(4)
        kpi_card(c[0], "Night customers", f"{nc[0]:,}" if nc else "-", "≥1 night order" if nc else note)
        kpi_card(c[1], "Night repeat rate", f"{100 * nc[1] / nc[0]:.2f}%" if nc and nc[0] else "-", "≥2 night orders" if nc else note)
        kpi_card(c[2], "Night orders / night customer", f"{nc[2] / nc[0]:.2f}" if nc and nc[0] else "-", "" if nc else note)
        kpi_card(c[3], "Night adopters among all users", f"{100 * users.night_buyers.sum() / users.assigned_users.sum():.1f}%", "of 42,000 assigned users")
        st.markdown("")
        pick_city = f_city[0] if len(f_city) == 1 else "All"
        co, dist = (d[d.city == pick_city] for d in (table("night_cohorts.csv"), table("night_order_counts.csv")))
        if len(co):
            st.caption(f"The next two charts cover {'all cities' if pick_city == 'All' else pick_city}, since launch. Of the sidebar filters they follow only a single city, "
                       "because they are counts of customers prepared by the pipeline.")
            size = co.drop_duplicates("cohort").set_index("cohort").cohort_size.sort_index()
            ret = co.pivot(index="cohort", columns="week_num", values="active").div(size, axis=0)
            fig = go.Figure(go.Heatmap(z=100 * ret.values, x=[f"W{w}" for w in ret.columns], y=[f"W{c} (n={size[c]:,})" for c in ret.index],
                                       colorscale=SEQUENTIAL, zmin=0, zmax=100,
                                       text=[["" if np.isnan(x) else f"{x:.0f}" for x in row] for row in 100 * ret.values], texttemplate="%{text}", textfont=dict(size=10),
                                       colorbar=dict(title="% active"), xgap=2, ygap=2,
                                       hovertemplate="first night %{y}<br>%{x}: %{z:.1f}% ordered at night<extra></extra>"))
            st.plotly_chart(layout(fig, 360, "Night cohort retention: % of each first-night-week cohort ordering at night each week",
                                   "first night week", "week", legend=False), width="stretch")
            c1, c2 = st.columns(2)
            dist = dist.assign(label=dist.night_orders.astype(str) + np.where(dist.or_more, "+", ""))
            c1.plotly_chart(bar(dist, "label", "customers", title="Night orders per night customer",
                                xtitle="night orders since launch", ytitle="customers"), width="stretch")
            prof = table("segments_profile.csv")
            c2.markdown("**RFM segments (built on weeks 9–14, validated on weeks 15–16)**")
            grid(prof[["segment", "customers", "avg_night_orders", "avg_recency_days", "total_night_cm", "holdout_active_rate",
                               "holdout_lift_vs_base"]].round(3), on=c2)
            _pt = table("cust_summary.json").get("poisson_repeat_test", {})
            c2.caption("Holdout activity is ~53% in every segment (lift ≈ 1.0): past night frequency does not predict future night "
                       "ordering. Among adopters, night ordering behaves like a memoryless process: a zero-truncated Poisson with "
                       f"λ = {_pt.get('lambda_8wk', float('nan')):.2f} per 8 weeks implies a {100 * _pt.get('implied_repeat_rate', float('nan')):.2f}% "
                       f"repeat rate vs {100 * _pt.get('observed_repeat_rate', float('nan')):.2f}% observed, and the χ² goodness-of-fit test finds "
                       f"no misfit (p = {_pt.get('p_value', float('nan')):.2f}). So the repeat rate is what frequency alone produces - it is "
                       "not evidence of habit formation.")
        st.subheader("Do night users order more during the day? (bonus: spillover)")
        sp = table("spillover_summary.json")
        a, b = st.columns(2)
        cd = sp["causal_day_orders"]
        a.markdown(f"**Causal (experiment):** day orders per assigned user, free delivery vs control: "
                   f"{cd['treatment_mean']:.3f} vs {cd['control_mean']:.3f} "
                   f"({cd['rel_lift_pct']:+.2f}%, 95% CI {cd['rel_lift_ci_low']:+.2f}% to {cd['rel_lift_ci_high']:+.2f}%, p={cd['p_value']:.2f}). "
                   "Cheaper nights did **not** move daytime ordering.")
        b.markdown(f"**Observational (adopters vs matched non-adopters, diff-in-diff):** change in day orders per user "
                   f"{sp['did_day_orders_per_user']:+.3f} (95% CI {sp['did_day_orders_ci'][0]:+.3f} to {sp['did_day_orders_ci'][1]:+.3f}). "
                   "No daytime lift among night adopters either - correlational, not causal.")
        sw = table("spillover_weekly.csv")
        fig = go.Figure()
        for col, nm, cc in [("adopter_day_orders_per_user", "Night adopters", S[0]), ("non_adopter_day_orders_per_user", "Non-adopters", S[1])]:
            fig.add_trace(go.Scatter(x=sw.week_num, y=sw[col], name=nm, mode="lines+markers", line=dict(color=cc, width=2), marker=dict(size=8)))
        fig.add_vline(x=8.5, line_dash="dot", line_color=AXIS, annotation_text="night launch", annotation_font_color=INK2)
        st.plotly_chart(layout(fig, 300, "Day orders per user per week", "day orders / user", "week"), width="stretch")

    elif page == "Customer Intelligence":
        st.title("Customer Intelligence")
        st.caption("Segments are rules defined on weeks 1–14 and tested on hold-out weeks 15–16. Only segments that pass the hold-out "
                   "test are treated as real. Validated pipeline outputs; sidebar filters do not apply.")
        cs, sv, sg = table("cust_summary.json"), table("cust_segment_validation.csv"), table("cust_segments.csv")
        c = st.columns(4)
        kpi_card(c[0], "Customers", f"{cs['customers']:,}")
        kpi_card(c[1], "Validated segments", f"{len(cs['validated_segments'])}", f"{len(cs['not_validated'])} not validated")
        kpi_card(c[2], "Segment stability", f"{100 * cs['segment_stability']:.1f}%", "same segment when rebuilt on weeks 1–16")
        kpi_card(c[3], "Best k-means silhouette", f"{cs['best_silhouette']:.2f}", "weak structure → rules, not clusters")
        st.markdown("")
        m = sg.merge(sv[["segment", "validated"]], on="segment", how="left")
        m["status"] = np.where(m.validated.astype(str) == "True", "✔ validated", np.where(m.validated.astype(str) == "False",
                                                                                          "✖ not validated", "reference group"))
        grid(m[["segment", "recommended_action", "status", "customers", "share_of_customers", "share_of_cm", "avg_orders", "avg_night_orders", "avg_cm"]].style.format(
            {"customers": "{:,.0f}", "share_of_customers": "{:.1%}", "share_of_cm": "{:.1%}", "avg_orders": "{:.1f}", "avg_night_orders": "{:.1f}", "avg_cm": "₹{:,.0f}"}))
        st.plotly_chart(bar(m.sort_values("share_of_cm"), "segment", "share_of_cm", title="Share of total CM by segment", orient="h",
                            text_fmt=lambda v: f"{100 * v:.1f}%").update_xaxes(tickformat=".0%"), width="stretch")
        st.subheader("Hold-out validation")
        measured = {"night_orders_h": "Night orders", "orders_h": "All orders", "cm_h": "Margin (₹)", "discount_share_h": "Share discounted"}
        grid(pd.DataFrame({"Segment": sv.segment, "Holds": sv.validated.map({True: "✓", False: "✗"}), "Measured in weeks 15-16": sv.holdout_metric.map(measured),
                           "Segment average": sv.segment_mean.round(2), "Comparison average": sv.comparison_mean.round(2), "Compared with": sv.comparison.str.capitalize(),
                           "p-value (Holm)": sv.p_holm.map(lambda p: "< 0.001" if p < .001 else f"{p:.2f}"), "Customers": sv.customers, "Rule (weeks 1-14)": sv.rule}))
        c1, c2 = st.columns(2)
        cr = table("cust_cohort_retention.csv")
        piv = cr.pivot_table(index="cohort_week", columns="weeks_since_first", values="retention")
        fig = go.Figure(go.Heatmap(z=100 * piv.values, x=[f"+{w}" for w in piv.columns], y=[f"W{w}" for w in piv.index],
                                   colorscale=SEQUENTIAL, zmin=0, zmax=100,
                                   text=[["" if np.isnan(x) else f"{x:.0f}" for x in row] for row in 100 * piv.values], texttemplate="%{text}", textfont=dict(size=10),
                                   hovertemplate="cohort %{y}, %{x} weeks<br>%{z:.1f}% active<extra></extra>", xgap=2, ygap=2))
        c1.plotly_chart(layout(fig, 340, "Night cohort retention (% ordering at night)", "first night week", "weeks since first", legend=False),
                        width="stretch")
        cl = table("cust_clustering.csv")
        c2.markdown("**Is there natural cluster structure?** (k-means on standardised RFM features, 2,500-customer sample)")
        grid(cl.drop(columns="interpretation").round(3), on=c2)
        c2.caption(cl.interpretation.iloc[0].capitalize() + ".")
        pt = cs.get("poisson_repeat_test")
        if pt:
            c2.markdown(f"**Repeat rate vs frequency:** zero-truncated Poisson, λ = {pt['lambda_8wk']:.2f} per 8 weeks, implies "
                        f"{100 * pt['implied_repeat_rate']:.2f}% repeat vs {100 * pt['observed_repeat_rate']:.2f}% observed; "
                        f"χ² = {pt['chi2']:.1f} on {pt['dof']} df, p = {pt['p_value']:.2f}. {pt['verdict'].capitalize()}.")
        download(m, "customer_segments.csv")
        views.churn_panel()

    elif page == "Delivery Performance":
        st.title("Delivery Performance")
        st.caption(active_filters())
        d = pnl_by(O("hour_ist"), ["hour_ist"]).sort_values("hour_ist")
        d["on_time_pct"] = 100 * d["on_time"]
        c1, c2 = st.columns(2)
        c1.plotly_chart(bar(d, "hour_ist", "on_time_pct", title="On-time % by IST hour", ytitle="%", xtitle="hour"),
                        width="stretch")
        dc = pnl_by(O("city", "period"), ["city", "period"])[["city", "period", "on_time", "minutes"]]
        dc["on_time_pct"] = 100 * dc.on_time
        c2.plotly_chart(bar(dc, "city", "on_time_pct", color="period", cmap=PERIOD_COLOR, title="On-time % by city", ytitle="%",
                            text_fmt=lambda v: f"{v:.1f}"), width="stretch")
        dm = table("delivery_minutes.csv")
        dm = dm[(dm.city.isin(f_city) if f_city else True) & (dm.is_post_launch if since else True) & (dm.period.isin(f_period) if f_period else True)]
        dm = dm.groupby(["period", "minutes"], as_index=False).orders.sum()
        fig = go.Figure()
        for p in ["Day", "Night"]:
            x = dm[dm.period == p]
            if len(x):
                fig.add_trace(go.Bar(x=x.minutes, y=100 * x.orders / x.orders.sum(), name=p, width=1, marker=dict(color=PERIOD_COLOR[p]), opacity=0.75,
                                     hovertemplate="%{x} minutes<br>%{y:.1f}% of orders<extra>" + p + "</extra>"))
        for p, m in [("Day", 10), ("Night", 15)]:
            fig.add_vline(x=m + 0.5, line_dash="dash", line_color=PERIOD_COLOR[p], annotation_text=f"{p} promise {m} min",
                          annotation_font_color=INK)
        fig.update_layout(barmode="overlay")
        st.plotly_chart(layout(fig, 340, "Delivery time distribution (minutes)", "% of orders", "delivered minutes"), width="stretch")
        st.caption("Night delivery is not faster: the promise is looser (15 vs 10 min). Measured against a 10-minute promise, night "
                   "on-time would be " + (f"{100 * _n[_n.minutes <= 10].orders.sum() / _n.orders.sum():.1f}%" if len(_n := dm[dm.period == "Night"]) else "not available")
                   + ". The distribution follows the city, night / day and since-launch filters.")
        download(dc, "delivery_by_city.csv")

    elif page == "Experiment Analysis":
        st.title("Free Night Delivery Experiment")
        ex = table("experiment_summary.json")
        st.caption("Randomised at customer level on 28-Sep-2026 · ITT population = all 42,000 assigned users (zero-order users included) · "
                   "treatment = ₹0 night fee vs ₹25 control · day fee ₹15 for both · window = weeks 9–16.")
        srm = ex["srm"]
        c = st.columns(5)
        kpi_card(c[0], "Assigned", f"{srm['n_treatment']:,} / {srm['n_control']:,}", "free / control")
        kpi_card(c[1], "SRM test", f"p = {srm['p_value']:.2f}", srm["verdict"])
        prim = ex["outcomes"][0]
        kpi_card(c[2], "Night orders / user", f"{prim['treatment_mean']:.4f} vs {prim['control_mean']:.4f}", "free vs control")
        kpi_card(c[3], "ITT lift", f"+{prim['rel_lift_pct']:.2f}%", f"95% CI {prim['rel_lift_ci_low']:.1f}% to {prim['rel_lift_ci_high']:.1f}%", "pos")
        nv = ex["novelty_early_vs_late"]
        kpi_card(c[4], "Lift wk 9–10 → 15–16", f"{nv['lift_weeks_9_10_pct']:.0f}% → {nv['lift_weeks_15_16_pct']:.1f}%", "novelty fades", "neg")
        st.markdown("")
        out = pd.DataFrame(ex["outcomes"])
        t1, t8, t2, t3, t4, t5, t6, t7 = st.tabs(["Outcomes & CIs", "Could it be wrong?", "Novelty over weeks", "Randomisation checks", "Financial verdict",
                                              "Heterogeneity (HTE)", "Decomposition & evidence", "Integrity & contamination"])
        with t1:
            o2 = out[~out.metric.str.contains("conditional")].iloc[::-1]
            fig = go.Figure(go.Scatter(x=o2.rel_lift_pct, y=o2.metric, mode="markers",
                                       marker=dict(size=10, color=[POS if lo > 0 else NEG if hi < 0 else "#9c9c9c" for lo, hi in zip(o2.rel_lift_ci_low, o2.rel_lift_ci_high)], line=dict(color="#fff", width=2)),
                                       error_x=dict(type="data", symmetric=False, array=o2.rel_lift_ci_high - o2.rel_lift_pct,
                                                    arrayminus=o2.rel_lift_pct - o2.rel_lift_ci_low, color=INK2, thickness=1.5),
                                       hovertemplate="%{y}<br>lift %{x:.2f}%<extra></extra>"))
            fig.add_vline(x=0, line_color=AXIS)
            st.plotly_chart(layout(fig, 460, "Relative effect of free delivery with 95% CI (%)", None, "% vs control", legend=False),
                            width="stretch")
            show = out[["metric", "treatment_mean", "control_mean", "abs_diff", "ci_low", "ci_high", "rel_lift_pct", "p_value", "p_holm"]]
            grid(show.style.format({c: "{:.4f}" for c in show.columns if c != "metric"} | {"p_value": "{:.2g}", "p_holm": "{:.2g}"}))
            st.caption("Welch t-tests on user-level outcomes; ratio metrics (AOV, CM per order) by delta method; Holm-Bonferroni across "
                       f"secondary metrics. Robustness: bootstrap lift CI {ex['bootstrap_lift_ci_pct'][0]:.1f}% to "
                       f"{ex['bootstrap_lift_ci_pct'][1]:.1f}%; covariate-adjusted lift {ex['regression_adjusted_ate']['lift_pct']:.1f}%; "
                       f"Poisson rate ratio {ex['poisson_rate_ratio']['rate_ratio']:.3f}; incl. cancelled orders "
                       f"{ex['sensitivity_incl_cancelled']['rel_lift_pct']:.1f}%.")
            download(show, "experiment_outcomes.csv")
        with t8:
            views.experiment_robustness()
        with t2:
            w = pd.DataFrame(ex["weekly"])
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=list(w.week_num) + list(w.week_num[::-1]), y=list(w.rel_lift_ci_high) + list(w.rel_lift_ci_low[::-1]),
                                     fill="toself", fillcolor="rgba(37,125,224,0.15)", line=dict(width=0), mode="lines", name="95% CI", hoverinfo="skip"))
            fig.add_trace(go.Scatter(x=w.week_num, y=w.rel_lift_pct, mode="lines+markers", name="Weekly lift", line=dict(color=S[0], width=2),
                                     marker=dict(size=9, line=dict(color="#fff", width=2)), hovertemplate="Week %{x}<br>lift %{y:.1f}%<extra></extra>"))
            fig.add_hline(y=0, line_color=AXIS)
            st.plotly_chart(layout(fig, 360, "Night orders per assigned user: weekly lift of free delivery vs control (%)", "% lift", "week"),
                            width="stretch")
            ni = ex["novelty_interaction"]
            st.markdown(f"Treatment × week slope: **{ni['treat_x_week_slope']:.4f} night orders/user per week** "
                        f"(95% CI {ni['slope_ci'][0]:.4f} to {ni['slope_ci'][1]:.4f}, p = {ni['slope_p']:.1g}; user-clustered SE). "
                        f"Week-9 effect {ni['treat_effect_week9']:.4f} → ≈0 by week 16. Early-vs-late lift gap "
                        f"{nv['diff_pp']:.1f} pp (95% CI {nv['diff_ci_pp'][0]:.1f}–{nv['diff_ci_pp'][1]:.1f}). "
                        "**This is a novelty effect, not a habit:** the waiver pulls orders forward and the gap closes.")
            gp = table("experiment_weekly.csv")[["week_num", "treatment_mean", "control_mean"]].rename(
                columns={"treatment_mean": "free_delivery", "control_mean": "control"}).melt(
                "week_num", var_name="experiment_group", value_name="night_orders")
            fig = go.Figure()
            for g in ["free_delivery", "control"]:
                d = gp[gp.experiment_group == g]
                fig.add_trace(go.Scatter(x=d.week_num, y=d.night_orders, name=g, mode="lines+markers", line=dict(color=GROUP_COLOR[g], width=2),
                                         marker=dict(size=8)))
            st.plotly_chart(layout(fig, 300, "Night orders per assigned user per week", "orders / user", "week"), width="stretch")
        with t3:
            bal = pd.DataFrame(ex["balance"])
            grid(bal.style.format({"treatment_mean": "{:.4f}", "control_mean": "{:.4f}", "std_mean_diff": "{:.3f}", "p_value": "{:.3f}"}))
            st.markdown(f"City balance χ² p = {ex['city_balance_p']:.2f}; signup-cohort χ² p = {ex['cohort_balance_p']:.3f}. "
                        "Two pre-period covariates differ significantly (pre-period activity +1.1 pp, tenure −3 days) but no standardized "
                        f"difference is larger than {bal.std_mean_diff.abs().max():.3f} (practically negligible, threshold 0.1). Adjusting for city, cohort, pre-orders and "
                        f"pre-activity leaves the lift unchanged ({ex['regression_adjusted_ate']['lift_pct']:.1f}%). "
                        "No unassigned or invalid groups; fee compliance 100% (every night order charged per its arm).")
        with t4:
            fin = ex["financials"]
            a, b = st.columns(2)
            sc = pd.DataFrame([dict(scenario="All users free delivery", **{k: v for k, v in fin["all_users_free_delivery"].items()}),
                               dict(scenario="All users pay ₹25", **{k: v for k, v in fin["all_users_paid_fee_25"].items()})])
            grid(sc[["scenario", "night_orders_8wk", "variable_cm_per_order", "night_cm", "night_cm_per_order"]].round(2))
            b.markdown(f"* Free delivery for everyone would cost **{inr(-fin['free_minus_paid_night_cm_8wk'])} more** night margin per 8 weeks "
                       f"than charging ₹25 (full-window lift; worse with the steady-state lift).\n"
                       f"* To break even, the fee waiver would need a **+{fin['break_even_lift_pct']:.0f}%** lift in night orders; observed +14.9% "
                       "(fading to ~+4%).\n* No causal spillover to day orders (+0.95%, n.s.) and no retention gain (weeks 13–16 activity +1.5%, n.s.).\n"
                       "* **Verdict:** free delivery increases orders, not profitable orders. Stop the blanket waiver.")
            st.caption("Could the result be wrong? Threats checked: SRM (none), covariate imbalance (negligible, adjusted), outcome "
                       "definition (delivered vs incl. cancelled: same), heavy-tailed users (bootstrap, Mann-Whitney), multiple testing "
                       "(Holm). Remaining: 8 weeks only; no post-experiment period to test persistence once the waiver ends; "
                       "cross-group interference via shared stores/riders is possible but unmeasured.")
        adv = table("experiment_advanced.json")
        with t5:
            hte = table("experiment_hte.csv")
            prim_m = "night orders per assigned user"
            dim = st.segmented_control("Split by", sorted(hte.dimension.unique()), default="city", key="hte_dim") or "city"
            hd = hte[(hte.dimension == dim) & (hte.metric == prim_m)].copy()
            if hd.empty:
                st.info("No subgroup results for this split.")
            else:
                hd = hd.iloc[::-1]
                fig = go.Figure(go.Scatter(x=hd.rel_lift_pct, y=hd.subgroup.astype(str), mode="markers",
                                           marker=dict(size=10, color=[POS if p < 0.05 else "#9c9c9c" for p in hd.p_holm_within_metric],
                                                       line=dict(color="#fff", width=2)),
                                           error_x=dict(type="data", symmetric=False, array=hd.rel_lift_ci_high - hd.rel_lift_pct,
                                                        arrayminus=hd.rel_lift_pct - hd.rel_lift_ci_low, color=INK2, thickness=1.5),
                                           hovertemplate="%{y}<br>lift %{x:.1f}%<extra></extra>"))
                fig.add_vline(x=prim["rel_lift_pct"], line_dash="dash", line_color=AXIS, annotation_text="overall",
                              annotation_font_color=INK2)
                st.plotly_chart(layout(fig, 300, f"Lift in night orders per assigned user by {dim} (95% CI; blue = significant after Holm)",
                                       None, "% vs control", legend=False), width="stretch")
                grid(hd.iloc[::-1][["subgroup", "users", "treatment_mean", "control_mean", "rel_lift_pct", "rel_lift_ci_low",
                                            "rel_lift_ci_high", "p_value", "p_holm_within_metric"]].round(4), on=a)
            het = pd.DataFrame([{"test": k, **v} for k, v in adv.get("heterogeneity_tests", {}).items()])
            if not het.empty:
                st.markdown("**Is the effect really different across subgroups?** (Cochran's Q on the subgroup lifts, Holm across splits)")
                grid(het.round(4))
            st.caption("Subgroup effects are exploratory: randomisation holds within each subgroup, but the splits were not pre-registered. "
                       "Act on a subgroup only where the heterogeneity test is significant after correction.")
        with t6:
            dec = table("experiment_decomposition.csv")
            st.markdown("**Where did the extra night orders come from?** Each row is labelled with the strength of evidence behind it.")
            grid(dec[["metric", "treatment_mean", "control_mean", "rel_lift_pct", "rel_lift_ci_low", "rel_lift_ci_high", "p_value",
                              "evidence"]].round(4))
            st.markdown("**Evidence ledger: correlation vs significance vs causation**")
            grid(table("experiment_evidence.csv"))
        with t7:
            integ = adv.get("integrity_checks", {})
            if integ:
                grid(pd.DataFrame([{"check": k, "result": str(v)} for k, v in integ.items()]))
            ct = table("experiment_contamination.csv")
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=100 * ct.misclassified_share, y=ct.simulated_lift_pct, name="Observed lift if labels were flipped",
                                     mode="lines+markers", line=dict(color=S[0], width=2), marker=dict(size=8)))
            fig.add_trace(go.Scatter(x=100 * ct.misclassified_share, y=ct.implied_true_lift_pct, name="Implied true lift",
                                     mode="lines+markers", line=dict(color=S[1], width=2), marker=dict(size=8)))
            st.plotly_chart(layout(fig, 320, "Sensitivity to contaminated assignment (share of users in the wrong arm)", "% lift",
                                   "% of users misclassified"), width="stretch")
            st.caption("No contamination was found (0 duplicates, 0 missing groups, 0 fee mismatches). If some users had received the "
                       "wrong treatment, the observed lift would understate the true effect: misclassification biases toward zero.")

    elif page == "What-if Simulator":
        st.title("What-if Simulator")
        st.markdown('<div class="callout limit"><b>HYPOTHETICAL.</b> Observed inputs (per-city demand at ₹0 and ₹25, AOV, discount rate, '
                    'hour mix, cost sheet) are combined with the explicit assumptions below. Outputs are 8-week night P&L estimates, not facts.</div>',
                    unsafe_allow_html=True)
        from src.bonus.whatif import Scenario, load_baseline, simulate

        base = load_baseline()
        from src.bonus.whatif import PRESET_PLAN, PRESETS
        OBS = dict(fee=25, share=50, basis="full", rider=0, demand=0, cost=2300, keep=90, pack=7, obs_disc=True, cret=100, refund="none", refchg=0, bears=22)
        PLAN = OBS | dict(share=0, basis="steady")
        LOAD = {"Today, as recorded": (OBS, {}), "Recommended plan": (PLAN, PRESET_PLAN["stores"])}
        for _k in ("Conservative", "Optimistic"):
            _v = PRESETS[_k]
            LOAD[f"Plan, {_k.lower()} case"] = (PLAN | dict(keep=round(100 * _v["demand_retention"]), rider=int(_v["rider_cost_change_pct"]), demand=int(_v["demand_change_pct"]),
                                                       cret=int(_v.get("customer_retention_pct", 100))), PRESET_PLAN["stores"])

        def _load(name):
            vals, stores_ = LOAD[name]
            for k_, v_ in vals.items():
                st.session_state[f"wi_{k_}"] = v_
            for c_ in CITIES:
                st.session_state[f"on_{c_}"], st.session_state[f"st_{c_}"], st.session_state[f"h_{c_}"] = True, stores_.get(c_, 4), [0, 1, 2, 3]
            st.session_state["sc_name"] = name

        if "wi_fee" not in st.session_state:
            _load("Recommended plan")
        st.markdown('<div class="small"><b>Start from</b></div>', unsafe_allow_html=True)
        for _c, _n in zip(st.columns(4), LOAD):
            _c.button(_n, key=f"load_{_n}", on_click=_load, args=(_n,), width="stretch")
        c1, c2, c3 = st.columns(3)
        fee = c1.slider("Night delivery fee (₹)", 0, 50, step=5, key="wi_fee")
        share = c1.slider("Customers given free night delivery (%)", 0, 100, step=10, key="wi_share", help="50% = as in the experiment") / 100
        basis = c1.radio("How demand reacts to the fee", ["full", "steady", "city"], key="wi_basis",
                         format_func=lambda x: {"steady": "Last two weeks (+3.7%)", "full": "Whole experiment (+14.9%)", "city": "City by city (noisy)"}[x])
        rider = c2.slider("Rider cost change (%)", -30, 30, step=5, key="wi_rider")
        demand = c2.slider("Change in night orders for other reasons (%)", -50, 50, step=5, key="wi_demand")
        retention = c2.slider("Demand that follows when stores close (%)", 50, 100, step=5, key="wi_keep", help="Never measured. See Demand & Capacity for the evidence.") / 100
        cret = c2.slider("Customers still ordering (%)", 50, 100, step=5, key="wi_cret", help="100% = nobody leaves")
        with c1.expander("Refunds and discounts: who pays?", expanded=True):
            refund = st.selectbox("Refunds", ["none", "margin", "full"], key="wi_refund",
                                  format_func={"none": "Not deducted (official)", "margin": "Reverse the 22% margin", "full": "Written off in full"}.get)
            refchg = st.slider("Change in the refund rate (%)", -50, 100, step=10, key="wi_refchg", disabled=refund == "none", help="Matters only if refunds are deducted")
            bears = st.slider("Share of each discount Zippto bears (%)", 0, 100, step=1, key="wi_bears", help="22% = official formula")
        with c2.expander("More costs: store, packaging, discount level"):
            cost = st.number_input("Store cost per store-night (₹)", 0, 10000, step=100, key="wi_cost")
            pack = st.slider("Packaging cost per order (₹)", 0, 20, step=1, key="wi_pack")
            obs_disc = st.checkbox("Discounts as observed (about 2.3% of GMV)", key="wi_obs_disc")
            disc = None if obs_disc else st.slider("Discount as % of GMV", 0.0, 10.0, 2.5, 0.5)
        stores_cfg, hours_cfg, open_c = {}, {}, []
        for cty in CITIES:
            with c3.container(border=True):
                x1, x2 = st.columns([1, 1])
                on = x1.checkbox(cty, key=f"on_{cty}")
                if on:
                    open_c.append(cty)
                stores_cfg[cty] = x2.slider(f"Night stores in {cty}", 1, 4, key=f"st_{cty}", label_visibility="collapsed", disabled=not on)
        c3.caption("Tick = nights open. Slider = night stores in that city.")
        with c3.expander("Opening hours"):
            for cty in CITIES:
                hrs = st.multiselect(cty, [0, 1, 2, 3], key=f"h_{cty}", format_func=lambda h: f"{h:02d}:00")
                hours_cfg[cty] = hrs or [0]
        sc = Scenario(fee=fee, share_free=None if share == 0.5 else share, lift_basis=basis, rider_cost_change_pct=rider, demand_change_pct=demand,
                      store_cost_per_night=cost, stores=stores_cfg, demand_retention=retention, hours_open=hours_cfg, cities_open=open_c,
                      packaging_cost=float(pack), discount_pct_of_gmv=disc, customer_retention_pct=float(cret), refund_treatment=refund,
                      refund_change_pct=float(refchg), discount_borne_pct=float(bears))
        res = simulate(sc, base)
        obs = simulate(Scenario(), base)
        tot, ot = res.set_index("city").loc["TOTAL"], obs.set_index("city").loc["TOTAL"]
        k = st.columns(4)
        kpi_card(k[0], "Night orders (8 wk)", f"{tot.night_orders:,.0f}", f"observed {ot.night_orders:,.0f}")
        kpi_card(k[1], "Night CM (8 wk)", inr(tot.cm), f"observed {inr(ot.cm)}", "neg" if tot.cm < 0 else "pos")
        kpi_card(k[2], "CM per night order", inr(tot.cm_per_order, 2), f"observed {inr(ot.cm_per_order, 2)}", "neg" if tot.cm_per_order < 0 else "pos")
        kpi_card(k[3], "Δ vs observed (8 wk)", inr(tot.cm - ot.cm), "annualised ≈ " + inr((tot.cm - ot.cm) * 52 / 8),
                 "pos" if tot.cm >= ot.cm else "neg")
        st.markdown('<div style="height:10px"></div>', unsafe_allow_html=True)
        k = st.columns(4)
        kpi_card(k[0], "Net revenue (8 wk)", inr(tot.net_revenue), f"observed {inr(ot.net_revenue)}")
        kpi_card(k[1], "Total operating cost", inr(tot.total_operating_cost), f"observed {inr(ot.total_operating_cost)}")
        be = tot.break_even_orders_per_store_night
        kpi_card(k[2], "Break-even orders / store-night", "-" if pd.isna(be) else f"{be:.1f}", f"observed {ot.break_even_orders_per_store_night:.1f}")
        kpi_card(k[3], "Orders / store-night", f"{tot.orders_per_store_night:.1f}", f"observed {ot.orders_per_store_night:.1f}",
                 "pos" if not pd.isna(be) and tot.orders_per_store_night >= be else "neg")
        st.markdown("")
        r = res[res.city != "TOTAL"]
        st.plotly_chart(signed_bar(r, "city", "cm", title="Simulated 8-week night CM by city (₹)", ytitle="₹"), width="stretch")
        if fee > 25:
            st.warning("Fees above ₹25 are outside the tested range: demand response is an extrapolation.")
        if any(stores_cfg[x] < 3 for x in open_c):
            st.info("With 2 or fewer stores in a city, the 15-minute promise would probably be missed on most orders. See Demand & Capacity.")
        views.break_even_panel(sc, base)
        views.saved_scenarios("Recommended plan", tot, f"₹{fee} fee, {100 * share:.0f}% free, stores {'/'.join(str(stores_cfg[x]) if x in open_c else '0' for x in CITIES)}, "
                              f"{100 * retention:.0f}% follows, rider {rider:+d}%, demand {demand:+d}%, refunds {refund}, bears {bears}% of discounts")
        with st.expander("Full simulated P&L by city"):
            grid(res.round(2))
        st.subheader("The recommended plan: conservative, base and optimistic")
        pr = table("whatif_presets.csv")
        st.caption("Plan: everyone pays ₹25, " + ", ".join(f"{c} {n} stores" for c, n in PRESET_PLAN["stores"].items()) +
                   ", Bengaluru 4 stores. OBSERVED = the recorded 8 weeks; HYPOTHETICAL = modelled under the stated assumptions.")
        fig = go.Figure(go.Bar(x=pr.scenario.replace("Observed (historical, 8 weeks)", "Today"), y=pr.cm, marker=dict(color=[INK2 if k == "OBSERVED" else (POS if v >= 0 else NEG)
                                                                        for k, v in zip(pr.kind, pr.cm)], line=dict(color="#fff", width=2)),
                               text=[inr(v) for v in pr.cm], textposition="outside", cliponaxis=False, textfont=dict(color=INK),
                               customdata=pr.assumptions, hovertemplate="%{x}<br>%{y:,.0f}<br>%{customdata}<extra></extra>"))
        st.plotly_chart(layout(fig, 320, "8-week night CM (₹)", "₹", legend=False), width="stretch")
        grid(pr[["scenario", "kind", "assumptions", "night_orders", "net_revenue", "total_operating_cost", "cm",
                         "break_even_orders_per_store_night", "cm_vs_observed"]].round(1))
        download(pr, "scenario_presets.csv")
        st.subheader("Pre-built scenarios")
        from src.bonus.whatif import recommended_scenarios
        grid(recommended_scenarios(base).round(0))

    elif page == "Demand Forecast":
        st.title("Four-week Night Demand Forecast")
        fc, hist, met = table("forecast_28d.csv"), table("forecast_history.csv"), table("forecast_metrics.csv")
        summ = table("forecast_summary.json")
        ser = st.segmented_control("Series", ["Total"] + CITIES, default="Total") or "Total"
        h = hist[hist.series == ser]; f = fc[fc.series == ser]
        col = S[0] if ser == "Total" else CITY_COLOR[ser]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=list(f.date) + list(f.date[::-1]), y=list(f.hi95) + list(f.lo95[::-1]), fill="toself",
                                 fillcolor="rgba(37,125,224,0.10)", line=dict(width=0), name="95% interval", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=list(f.date) + list(f.date[::-1]), y=list(f.hi80) + list(f.lo80[::-1]), fill="toself",
                                 fillcolor="rgba(37,125,224,0.22)", line=dict(width=0), name="80% interval", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=h.date, y=h.actual, name="Actual night orders", mode="lines", line=dict(color=INK2, width=2)))
        fig.add_trace(go.Scatter(x=f.date, y=f.forecast, name="Forecast", mode="lines", line=dict(color=col, width=2, dash="dash")))
        st.plotly_chart(layout(fig, 400, f"Daily night orders: {ser}", "orders per night", "date"), width="stretch")
        s = summ[ser]
        c = st.columns(4)
        kpi_card(c[0], "Forecast, next 28 nights", f"{s['forecast_28d_total']:,.0f}", "23 Nov – 20 Dec 2026")
        kpi_card(c[1], "Last 28 nights (actual)", f"{s['history_last_28d_total']:,.0f}")
        kpi_card(c[2], "Chosen model", MODEL.get(s["best_model"], s["best_model"]), f"WAPE {100 * s['scores'][s['best_model']]['WAPE']:.2f}%")
        kpi_card(c[3], "vs seasonal-naive baseline", f"{s['improvement_vs_baseline_wape_pp']:+.2f} pp", "WAPE improvement")
        st.markdown("")
        st.markdown("**Rolling-origin backtest (origins at nights 28/35/42/49, up to 28 nights ahead)**")
        m = met[met.series == ser][["model", "MAE", "RMSE", "WAPE", "n"]].sort_values("WAPE").replace({"model": MODEL})
        grid(m.style.format({"MAE": "{:.1f}", "RMSE": "{:.1f}", "WAPE": "{:.2%}"}))
        st.caption("Each model sees only data before its origin (tested for leakage). Assumptions: experiment mix, stores and fees "
                   "unchanged; no festival effects (cannot be estimated from 8 weeks). The launch spike decays to a plateau of "
                   "~505 orders/night, so flat models beat trend extrapolation. Intervals = ±z·RMSE of backtest errors (≥ Poisson noise).")
        download(f, f"forecast_{ser}.csv")
        views.forecast_trust(ser)
        st.subheader("FORECAST by night hour (all cities)")
        hf, hm = table("forecast_hourly_28d.csv"), table("forecast_hourly_metrics.csv")
        hp = hf.groupby("hour").agg(forecast=("forecast", "mean"), lo95=("lo95", "mean"), hi95=("hi95", "mean")).reset_index()
        fig = go.Figure(go.Bar(x=[f"{h:02d}:00" for h in hp.hour], y=hp.forecast, marker=dict(color=S[0], line=dict(color="#fff", width=2)),
                               error_y=dict(type="data", symmetric=False, array=hp.hi95 - hp.forecast, arrayminus=hp.forecast - hp.lo95,
                                            color=INK2, thickness=1.5),
                               text=[f"{v:,.0f}" for v in hp.forecast], textposition="inside", insidetextanchor="middle", textfont=dict(color="#fff"),
                               hovertemplate="%{x}<br>%{y:,.0f} orders per night<extra></extra>"))
        st.plotly_chart(layout(fig, 300, "Average forecast orders per night by hour, next 28 nights (95% interval)", "orders", "IST hour",
                               legend=False), width="stretch")
        grid(hm.replace({"model": {"top_down(ses)": "Daily forecast split by hour", "seasonal_naive": MODEL["seasonal_naive"]}}).style.format({"MAE": "{:.1f}", "RMSE": "{:.1f}", "WAPE": "{:.2%}", "bias_pct": "{:+.2f}%"}))
        st.caption("Top-down: the daily total forecast is split by the hour mix of the 28 nights before the forecast origin, so the "
                   "hourly forecasts add up to the daily forecast. Backtested against an hourly seasonal-naive baseline.")
        download(hf, "forecast_hourly.csv")

    elif page == "Data Quality":
        st.title("Data Quality Audit")
        cs = table("cleaning_summary.json")
        c = st.columns(6)
        kpi_card(c[0], "Raw rows", f"{cs['raw_rows']:,}")
        kpi_card(c[1], "UTC rows fixed", f"{cs['raw_utc_rows']:,}", "legacy_pos +05:30")
        kpi_card(c[2], "Duplicates removed", f"{cs['duplicate_rows_removed_total']:,}", f"{cs['duplicates_byte_identical']:,} byte-identical")
        kpi_card(c[3], "Refund rows linked", f"{cs['refunds_clean_rows']:,}", "after dedupe")
        kpi_card(c[4], "Test orders removed", f"{cs['test_rows_removed']:,}")
        kpi_card(c[5], "Clean delivered orders", f"{cs['delivered_orders']:,}", f"+ {cs['cancelled_orders']:,} cancelled kept")
        st.markdown("")
        st.subheader("Impact of each cleaning decision on the headline night numbers")
        grid(table("cleaning_impact.csv").round(2))
        st.caption("Without the UTC→IST fix, 3,490 fake 'night' orders appear before night delivery even existed and night CM per order "
                   "is overstated as −₹33.33. Exact-row dedupe alone misses 2,569 UTC/IST duplicate twins.")
        st.subheader("Issue-by-issue audit log")
        al = table("audit_log.csv")
        flt = st.text_input("Search issues")
        if flt:
            al = al[al.apply(lambda r: flt.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
        grid(al, height=520)
        download(al, "audit_log.csv")

    elif page == "Metric Definitions":
        st.title("Metric Definitions")
        from src.metrics.definitions import METRICS
        md = pd.DataFrame(METRICS)
        st.caption("One definition per metric, shared by the SQL answers, the pandas pipeline, this dashboard, the AI copilot and the "
                   "Power BI measures (column 'dax'). Night = 00:00–03:59 IST; since launch = from 28-Sep-2026 00:00 IST.")
        qf = st.text_input("Search metrics")
        if qf:
            md = md[md.apply(lambda r: qf.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
        if md.empty:
            st.info("No metric matches the search.")
        else:
            grid(md, height=560)
        download(pd.DataFrame(METRICS), "metric_definitions.csv")

    elif page == "Ask the Data (AI)":
        ask_page()


try:
    _render_page()
except NotPublished as _err:
    st.info(str(_err))
except Exception as _err:  # one broken page must not take the app down; Streamlit control flow is re-raised
    if type(_err).__name__ in ("StopException", "RerunException"):
        raise
    st.error(f"This page could not be rendered ({type(_err).__name__}). The other pages are unaffected. "
             "If you changed a filter, try widening it; otherwise re-run `python run_all.py` to rebuild the data bundle.")
    with st.expander("Technical details"):
        st.exception(_err)
