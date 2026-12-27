"""Pages and panels added on top of the core dashboard. Each one reads validated tables only (src/decision, src/economics,
src/bonus, src/experiments, src/forecasting); nothing is computed here except presentation."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard.ui import (AXIS, CITIES, FLAT, GRID, INK, INK2, NEG, POS, S, callout, download, gap, grid, inr, kpi_card, layout,
                          legend_below, points, table)


# ============================================================================= demand and capacity
def demand_capacity():
    st.title("Demand & Capacity")
    st.caption("If night stores close, will customers follow, and can the remaining stores cope? · weeks 9–16 · sidebar filters do not apply")
    p, imp, cap, prom = table("port_summary.json"), table("port_implied_retention.csv"), table("fcval_capacity.csv"), table("port_promise.csv")
    rn, cl, sp, ld = p["routing_night"], p["as_if_closure"], p["speed"], p["load"]
    c = st.columns(4)
    kpi_card(c[0], "Next night order comes from the same store", f"{rn['same_store_pct']:.1f}%", f"OBSERVED · {rn['expected_if_random_pct']:.1f}% if stores were picked at random")
    kpi_card(c[1], "Night demand when a customer's usual stores are shut", f"{cl['ci_low_pct']:.0f}–{cl['ci_high_pct']:.0f}%",
             "OBSERVED · of the level when they are open (95% interval): no loss found")
    kpi_card(c[2], "Later orders lost per extra minute of delivery", f"{-sp['per_minute_pct']:.2f}%",
             f"OBSERVED · 95% interval {-sp['per_minute_ci_pct'][1]:.2f}% to {-sp['per_minute_ci_pct'][0]:.2f}%")
    kpi_card(c[3], "Most orders one store handled in an hour", f"{ld['max_store_hour']}", f"OBSERVED · busiest planned hour: up to {cap[cap.scenario.str.startswith('Plan, all')].peak_per_store_p95.max():.0f} on 95% of nights")
    gap()
    callout("<b>Customers belong to the city, not to a store.</b> The app already sends each order to a store more or less at random, and people whose earlier "
            "orders came from stores that are shut at night order just as much at night. That supports the plan's assumption that 90% of demand follows. It does not "
            "prove it: no night store has ever closed, and nobody has lived with permanently slower delivery.")
    a, b = st.columns(2)
    r = table("port_routing.csv").query("period == 'Night'")
    f = points(r.city, r.same_store_pct, r.expected_if_random_pct + r.ci_low_pp, r.expected_if_random_pct + r.ci_high_pp, 320, "Repeat night orders from the same store (dashed: random assignment)", "% of repeat orders")
    f.add_hline(y=rn["expected_if_random_pct"], line_dash="dash", line_color=NEG)
    f.update_yaxes(range=[20, 30])
    a.plotly_chart(f, width="stretch")
    e = table("port_as_if_closure.csv").set_index("exposure").loc[["All earlier orders from stores open at night", "Both kinds", "All earlier orders from stores shut at night"]].reset_index()
    f = points(["Only stores<br>open at night", "Both kinds", "Only stores<br>shut at night"], e.night_orders, e.night_orders - 1.96 * e.se, e.night_orders + 1.96 * e.se, 320,
               "Night orders per customer, by where they ordered before launch", "night orders in 8 weeks", hover="%{y:.3f} night orders")
    f.update_yaxes(range=[.5, .85])
    b.plotly_chart(f, width="stretch")
    st.caption(f"Right: after adjusting for city and earlier order count, customers of shut stores place {cl['effect_orders']:+.3f} night orders (p = {cl['p_value']:.2f}): no sign of lost demand. "
               f"{cl['customers']:,} customers. Store exposure looks random (left), which is what makes this comparison informative.")

    st.subheader("The real exposure: the 15-minute promise")
    q, k = st.columns([3, 2])
    fig = go.Figure()
    for (n, ts), col, nm in [((4, 0.0), INK2, "4 stores (today)"), ((3, 1.0), S[0], "3 stores, slower case"), ((2, .5), S[1], "2 stores, half of the time is travel"), ((2, 1.0), S[7], "2 stores, all of it is travel")]:
        d = prom[(prom.stores == n) & (prom.travel_share == ts)].iloc[0]
        fig.add_trace(go.Bar(name=nm, x=["15 min", "18 min", "20 min", "25 min"], y=[d[f"within_{m}_min_pct"] for m in (15, 18, 20, 25)], marker=dict(color=col, line=dict(color="#fff", width=2)),
                             hovertemplate="%{x}: %{y:.0f}% delivered in time<extra>" + nm + "</extra>"))
    q.plotly_chart(legend_below(layout(fig, 360, "Night orders delivered within a given promise", "% of orders"), rows=2), width="stretch")
    two = prom[(prom.stores == 2)]
    k.markdown(f"**Change the promise before closing stores.** With 2 stores per city, average delivery would rise from {prom.mean_minutes.iloc[0]:.1f} to "
               f"{two.mean_minutes.min():.1f}–{two.mean_minutes.max():.1f} minutes. Kept at 15 minutes, on-time would fall from {prom.within_15_min_pct.iloc[0]:.0f}% to "
               f"{two.within_15_min_pct.min():.0f}–{two.within_15_min_pct.max():.0f}%. At 25 minutes it would be {two.within_25_min_pct.min():.0f}–{two.within_25_min_pct.max():.0f}%.\n\n"
               "**Does slower mean fewer orders?** Not so far. Customers whose first night order took 19+ minutes ordered as often afterwards as those served in 8.")
    k.markdown('<span class="chip hypothetical">HYPOTHETICAL</span><span class="small">Uses the square-root law (travel time grows with 1/√stores). The data has no distances, so the travel share of delivery time is '
               'shown at two values.</span>', unsafe_allow_html=True)
    a, b = st.columns(2)
    d = table("port_speed.csv")
    a.plotly_chart(points(d.band, d.later_night_orders, d.later_night_orders - 1.96 * d.se, d.later_night_orders + 1.96 * d.se, 300, "Night orders in the next 28 days, by speed of the first one",
                          "orders per customer", "minutes to deliver the first night order", hover="%{x} min<br>%{y:.2f} later orders").update_yaxes(range=[1, 2]), width="stretch")
    d = table("port_load.csv")
    b.plotly_chart(points(d.band, d.on_time_pct, d.on_time_pct - 1.96 * d.se_pp, d.on_time_pct + 1.96 * d.se_pp, 300, "On time, by how busy the store was", "% on time", "orders in that store and hour",
                          hover="%{x} orders<br>%{y:.1f}% on time").update_yaxes(range=[70, 90]), width="stretch")

    st.subheader("Can the remaining stores and riders cope? Busiest hour, 00:00–01:00")
    d = cap[cap.scenario != "Plan, 90% follows (base case)"].assign(scenario=lambda x: x.scenario.replace({"Nothing changes": "Today", "Plan, all demand follows": "Plan, all demand follows"}))
    grid(pd.DataFrame({"City": d.city, "Set-up": d.scenario, "Stores": d.stores, "Orders per store": d.peak_per_store.round(1), "Busy night (95th pct.)": d.peak_per_store_p95.round(0),
                               "Record so far": d.most_handled_so_far, "Nights above the record": d.nights_above_record_pct.map(lambda v: f"{v:.1f}%"),
                               "Riders busy": d.riders_needed_average.round(0), "On a busy night": d.riders_needed_p95.round(0), "Riders on shift now": d.riders_active_per_night_now.round(0)}))
    st.caption("FORECAST volume for the next 28 nights, spread at random over open stores as today. Riders busy = orders × round trip ÷ 60, with the return leg assumed as long as the delivery and trips lengthened to the slower case. "
               "Existing night riders cover the plan, so it needs no hiring; the 8-week record of 36 orders in one store-hour is a load reached once, not a tested capacity.")
    with st.expander("What this adds up to, and what it cannot show"):
        grid(pd.DataFrame({"City": imp.city, "Stores in the plan": imp.stores, "Demand kept, implied by the evidence": imp.implied_kept_pct.map("{:.0f}%".format),
                                   "95% interval": [f"{a:.0f}–{b:.0f}%" for a, b in zip(imp.lo95_pct, imp.hi95_pct)], "Assumed in the plan": imp.base_case_pct.map("{:.0f}%".format),
                                   "Needed to beat closing": imp.needed_to_beat_closing_pct.map("{:.0f}%".format)}))
        st.markdown("The implied figures combine the two measured effects (usual stores shut, slower delivery). They are **not** used in the plan, which keeps the lower 90%. They cannot capture a lasting change in service, "
                    "a competitor reacting, or delivery times beyond the 26 minutes seen so far. Watch the trip-wires on the Risk Monitor page instead.")
    download(table("port_routing.csv"), "store_routing.csv", "Download store routing (CSV)")


# ============================================================================= margin drivers
def margin_drivers():
    st.title("Margin Drivers")
    st.caption("What makes one night order lose money, and which lever would fix the night P&L on its own · since launch · sidebar filters do not apply")
    be, ms = table("margin_break_even_basket.csv").set_index("fee_status"), table("margin_summary.json")
    fr, pay, n15, sc = be.loc["Free delivery"], be.loc["Pays INR 25"], ms["night15"], ms["same_customer"]
    c = st.columns(4)
    kpi_card(c[0], "Basket that pays for its own delivery", f"₹{fr.break_even_basket:.0f} → ₹{pay.break_even_basket:.0f}", "OBSERVED · free delivery → with the ₹25 fee, before store cost")
    kpi_card(c[1], "Night orders that lose money on their own", f"{fr.loss_making_pct:.1f}% → {pay.loss_making_pct:.1f}%", f"OBSERVED · free → paid; they cost {inr(-fr.loss_on_those_orders)} and {inr(-pay.loss_on_those_orders)}")
    kpi_card(c[2], "Night basket minus day basket, same customers", inr(sc["diff"]), f"OBSERVED · {sc['customers']:,} customers; their day basket matches everyone else's")
    kpi_card(c[3], "NIGHT15 orders that must be extra to pay", f"{n15['orders_that_must_be_extra_pct']:.0f}%", f"OBSERVED · {n15['share_pct']:.0f}% of night orders use it, basket no larger")
    gap()
    mo = table("margin_minimum_order.csv").query("fee_status == 'Pays INR 25'").margin_change.max()
    callout("<b>The ₹25 fee fixes the small-basket problem by itself.</b> Without it, an order needs a ₹295 basket to cover its rider and packaging, and more than one in five falls short. With it, ₹182 is enough. "
            f"A minimum order would add almost nothing on top: at most {inr(mo)} over 8 weeks from today's paying half. Small baskets come from the occasion, not from the kind of customer.")
    t = table("margin_order_size.csv")
    a, b = st.columns([3, 2])
    fig = go.Figure()
    for g, col in [("Free delivery", S[1]), ("Pays INR 25", S[0])]:
        d = t[t.fee_status == g]
        fig.add_trace(go.Bar(x=d.band, y=d.vcm_per_order, name=g.replace("INR ", "₹"), marker=dict(color=col, line=dict(color="#fff", width=2)), customdata=np.column_stack([d.orders, d.loss_making_pct, d.share_of_orders_pct]),
                             hovertemplate="basket ₹%{x}<br>₹%{y:.0f} per order before store cost<br>%{customdata[0]:,} orders (%{customdata[2]:.0f}%), %{customdata[1]:.0f}% lose money<extra></extra>"))
    fig.add_hline(y=0, line_color=INK2, line_width=1)
    a.plotly_chart(legend_below(layout(fig, 380, "Margin per night order before store cost, by basket size", "₹ per order", "basket before discount (₹)")), width="stretch")
    lv = table("margin_one_lever.csv")
    w = lv.pivot(index="lever", columns="basis", values="needed").loc[["Night orders", "Basket size", "Night fee on every order", "Rider cost per order", "Store cost per night", "Night stores (all demand kept)"]]
    fmt = {"Night orders": "+{:.0f}%", "Basket size": "+{:.0f}%", "Night fee on every order": "+₹{:.0f}", "Rider cost per order": "−{:.0f}%", "Store cost per night": "−{:.0f}%", "Night stores (all demand kept)": "close {:.0f} of 16"}
    b.markdown("**If only one lever moved, how far would it have to go?**")
    grid(pd.DataFrame({"Lever": w.index, "From today": [fmt[k].format(v) for k, v in w["Today (half of customers free)"].items()],
                              "Once everyone pays ₹25": [fmt[k].format(v) for k, v in w["Everyone pays INR 25"].items()]}), on=b)
    b.markdown('<span class="chip hypothetical">HYPOTHETICAL</span><span class="small">Change needed for the night margin to reach zero, all else equal. Charging everyone cuts what each other lever must do by two-fifths to a half, which is why the plan starts with the fee '
               'and then closes stores.</span>', unsafe_allow_html=True)

    st.subheader("Two bookkeeping questions decide the sign of the plan")
    acc, rs = table("decision_accounting.csv"), table("decision_risk_summary.json")
    piv = acc.pivot(index="refund_treatment", columns="zippto_bears_pct", values="plan_cm").loc[["none", "margin", "full"]]
    lim = float(np.abs(piv.values).max())
    fig = go.Figure(go.Heatmap(z=piv.values, x=[f"bears {v:.0f}% of discounts" for v in piv.columns], y=["Refunds not deducted", "Refunds reverse the 22% margin", "Refunds written off in full"],
                               colorscale=[[0, "#ec8a8a"], [.5, "#efefef"], [1, "#84b9f3"]], zmin=-lim, zmax=lim, zmid=0, showscale=False, xgap=3, ygap=3, text=[[inr(v) for v in r] for r in piv.values],
                               texttemplate="%{text}", textfont=dict(size=14, color=INK), hovertemplate="%{y}<br>Zippto %{x}<br>plan ₹%{z:,.0f}<extra></extra>"))
    fig = layout(fig, 270, None, legend=False)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    a, b = st.columns([3, 2])
    a.plotly_chart(fig, width="stretch")
    b.markdown(f"The official margin (top left) deducts no refunds and lets Zippto bear only 22% of each discount. The cost sheet does not say who funds the rest.\n\n"
               f"* The plan stays positive while Zippto bears less than **{rs['discount_break_even_pct']:.0f}%** of discounts.\n"
               f"* If it bears all of them, the plan makes **{inr(rs['plan_cm_discount_full'])}**.\n"
               f"* In all nine cells the plan beats 4 paid stores per city, by {inr(acc.gain_vs_4_stores.min())} to {inr(acc.gain_vs_4_stores.max())}, so **what to do first does not change**. Whether nights are worth keeping does.")
    st.markdown("**What each answer from finance would mean, city by city**")
    grid(accounting_actions())
    st.caption("HYPOTHETICAL: 8 weeks, everyone pays ₹25, 90% of demand kept where stores close. Shown per city: the best number of night stores among loads a store has already carried, and what it earns. "
               "Ask finance both questions before the board sees a number.")

    st.subheader("NIGHT15: what does the promo code buy?")
    a, b, c = st.columns(3)
    a.metric("Discount given in 8 weeks", inr(n15["discount_total"]), help="Value of NIGHT15 discounts on night orders since launch")
    b.metric("Basket with the code vs without", f"{inr(n15['basket_diff'], 2)}", f"95% interval {n15['basket_diff_ci'][0]:.0f} to {n15['basket_diff_ci'][1]:+.0f}", delta_color="off", delta_arrow="off")
    c.metric("Later night orders vs customers who started without it", f"{n15['later_orders_diff']:+.2f}", f"95% interval {n15['later_orders_diff_ci'][0]:.2f} to {n15['later_orders_diff_ci'][1]:.2f}", delta_color="off", delta_arrow="off")
    st.caption(f"The code was not randomised, so this is association, not proof. On the official margin the code pays only if more than {n15['orders_that_must_be_extra_pct']:.0f}% of its orders would not have happened without it; if Zippto funds the whole "
               "discount it can never pay. Test it the way the fee was tested: a random half of customers without the code for four weeks.")
    download(t, "margin_by_basket.csv", "Download margin by basket size (CSV)")


def accounting_actions():
    """One row per accounting answer: the best store count per city and the resulting night margin."""
    d = table("decision_accounting_city.csv")
    short = {"none": "not deducted", "margin": "reverse the margin", "full": "written off in full"}
    d = d.assign(cell=[f"{r.best_stores} stores, {inr(r.best_cm)}" if r.best_stores else "Close nights" for r in d.itertuples()], ref=d.refund_treatment.map(short), disc=d.zippto_bears_pct.map("{:.0f}%".format))
    t = d.pivot_table(index=["ref", "disc"], columns="city", values="cell", aggfunc="first", sort=False)[CITIES]
    t["All cities"] = [inr(v) for v in d.groupby(["ref", "disc"], sort=False).best_cm.sum()]
    return t.reset_index().rename(columns={"ref": "Refunds are", "disc": "Zippto bears of discounts"})


# ============================================================================= risk monitor
STATUS = {"Action": "🔴 Action", "Watch": "🟠 Watch", "OK": "🟢 OK"}


def risk_monitor():
    st.title("Risk Monitor")
    st.caption("What moved last week, is it more than noise, and when to stop a store closure · sidebar filters do not apply")
    s, w, tw = table("monitor_status.csv"), table("monitor_weekly.csv"), table("monitor_tripwires.csv")
    c = st.columns(4)
    kpi_card(c[0], "Latest week", f"Week {int(s.latest_week.max())}", "OBSERVED · 16–22 Nov 2026")
    kpi_card(c[1], "City measures past their action line", f"{(s.status == 'Action').sum()} of {len(s)}", "OBSERVED · all are margin or volume; none is service", "neg" if (s.status == "Action").any() else "pos")
    kpi_card(c[2], "Weekly values outside control limits", f"{(w.status == 'signal').sum()} of {len(w)}", "OBSERVED · Bengaluru orders in launch week")
    kpi_card(c[3], "Closures with a trip-wire", f"{tw.city.nunique()}", "HYPOTHETICAL · weekly stop lines below")
    gap()
    st.subheader("Status by city, week 16")
    lab = {"orders_per_store_night": "{:.1f}", "on_time_pct": "{:.1f}%", "refund_orders_pct": "{:.1f}%", "cm_per_order": "₹{:.0f}"}
    head = {"orders_per_store_night": "Orders per store-night", "on_time_pct": "On time", "refund_orders_pct": "Orders refunded", "cm_per_order": "Margin per order"}
    heat = pd.DataFrame({"City": CITIES} | {head[m]: [f"{STATUS[r.status].split()[0]} {lab[m].format(r.latest).replace('₹-', '-₹')}" for r in [s[(s.city == x) & (s.measure == m)].iloc[0] for x in CITIES]] for m in lab})
    grid(heat)
    need = s[s.measure == "orders_per_store_night"].action_line
    st.caption(f"🔴 past the action line · 🟠 outside control limits or a clear bad trend · 🟢 neither. Action lines: orders below the city's paid break-even ({need.min():.1f}–{need.max():.1f}), on time below 75%, more than 8% refunded, margin below zero. "
               "The first and last come from the cost sheet; 75% and 8% are our judgement.")
    a, b = st.columns([1, 1])
    with a:
        st.subheader("Control chart")
        x1, x2 = st.columns(2)
        cty = x1.selectbox("City", CITIES, index=2, key="mon_city")
        m = x2.selectbox("Measure", list(head), format_func=head.get, key="mon_measure")
        d, r = w[(w.city == cty) & (w.measure == m)], s[(s.city == cty) & (s.measure == m)].iloc[0]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=[*d.week_num, *d.week_num[::-1]], y=[*d.upper, *d.lower[::-1]], fill="toself", fillcolor="rgba(37,125,224,.10)", line=dict(width=0), mode="lines", name="Normal variation (3 sigma)", hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=d.week_num, y=d.value, name=head[m], mode="lines+markers", line=dict(color=INK2, width=2),
                                 marker=dict(size=10, color=[NEG if v == "signal" else S[0] for v in d.status], line=dict(color="#fff", width=2)), hovertemplate="week %{x}<br>%{y:.1f}<extra></extra>"))
        fig.add_hline(y=r.action_line, line_dash="dash", line_color=NEG, annotation_text="action line", annotation_font_color=INK2, annotation_position="top left")
        st.plotly_chart(legend_below(layout(fig, 340, None, r.label, "week")), width="stretch")
        st.caption(f"Trend since week 11: {r.trend_per_week:+.2f} a week (p = {r.trend_p:.2f}).")
    with b:
        st.subheader("Trip-wires after stores close")
        x1, x2, x3 = st.columns(3)
        cl = x1.selectbox("Closing stores in", list(dict.fromkeys(tw.city)), index=1, key="trip_city")
        t = tw[tw.city == cl]
        wk = x2.number_input("Weeks completed", 1, 8, 4, key="trip_week")
        now = t[t.week == wk].iloc[0]
        got = x3.number_input("Night orders so far", 0, 20000, int(round(now.orders_if_90_follow)), 25, key=f"trip_orders_{cl}_{wk}")
        fig = go.Figure()
        share = 100 * got / now.orders_if_all_follow
        fig.add_hline(y=90, line_color=S[0], line_width=2, annotation_text="plan: 90% follows", annotation_font_color=INK2, annotation_position="top left")
        fig.add_hline(y=now.break_even_share_pct, line_dash="dot", line_color=INK2, line_width=2, annotation_text="needed to beat closing", annotation_font_color=INK2, annotation_position="bottom left")
        fig.add_trace(go.Scatter(x=t.week, y=t.stop_below_share_pct, name="Stop below this line", mode="lines+markers", line=dict(color=NEG, width=2), customdata=t.stop_below, hovertemplate="week %{x}: stop below %{y:.0f}% (%{customdata:,.0f} orders)<extra></extra>"))
        fig.add_trace(go.Scatter(x=[wk], y=[share], name="You are here", mode="markers", marker=dict(size=14, color=INK, symbol="diamond", line=dict(color="#fff", width=2)), hovertemplate="%{y:.1f}% followed<extra></extra>"))
        fig = legend_below(layout(fig, 340, None, "% of night demand that followed", "weeks since the change"))
        fig.update_xaxes(range=[.7, 8.3], dtick=1)
        fig.update_yaxes(range=[min(t.stop_below_share_pct.min(), share) - 5, max(100, share + 3)])
        st.plotly_chart(fig, width="stretch")
        if wk == 1:
            st.info(f"{share:.0f}% of demand followed. One week is too noisy to act on: look again after week 2.")
        elif got < now.stop_below:
            st.error(f"Stop: {share:.0f}% of demand followed, below the line of {now.stop_below_share_pct:.0f}%. Closing nights in {cl} beats {int(now.stores)} stores.", icon=":material/block:")
        elif wk == 8:
            st.success(f"Keep {int(now.stores)} stores: {share:.0f}% followed, above the {now.break_even_share_pct:.0f}% needed.", icon=":material/check:")
        else:
            st.success(f"Carry on: {share:.0f}% followed; stop only below {now.stop_below_share_pct:.0f}% this week.", icon=":material/check:")
    st.caption("HYPOTHETICAL: weekly expectation = everyone pays ₹25 and all demand follows, from the experiment's paying group. Looks after weeks 2–7 leave room for noise; week 8 decides. If demand shifts for another reason (festival, competitor), "
               "compare with Bengaluru, where nothing closes.")
    download(tw, "tripwires.csv", "Download trip-wires (CSV)")


# ============================================================================= panels inside existing pages
def experiment_robustness():
    r, sp, pk, pr, pw = table("robust_summary.json"), table("robust_specifications.csv"), table("robust_peeking.csv"), table("robust_price_of_order.csv").set_index("window"), table("robust_power.csv").set_index("window")
    rt, need, st8 = r["randomisation"], r["lift_needed_to_pay_pct"], r["steady_state"]
    c = st.columns(4)
    kpi_card(c[0], "Shuffled labels as extreme as the result", f"{rt['as_extreme']} of {rt['shuffles']:,}", f"CAUSAL · {rt['z']:.1f} standard errors from zero")
    kpi_card(c[1], "Lift across full-period analyses", f"+{r['full_window_min']:.0f}% to +{r['full_window_max']:.0f}%", f"CAUSAL · {r['full_window_excluding_zero']} of {r['full_window_specs']} exclude zero; the exception is 'any night order'")
    kpi_card(c[2], "Lift needed for free delivery to pay", f"+{need:.0f}%", f"CAUSAL · no analysis reaches it; the highest upper limit is {r['highest_upper_bound_pct']:.0f}%", "neg")
    kpi_card(c[3], "Fee given up per extra order", inr(pr.loc["All 8 weeks", "fee_given_up_per_extra_order"]), f"CAUSAL · for ₹{pr.loc['All 8 weeks', 'margin_of_a_paid_order']:.0f} of margin; {inr(pr.loc['Last 4 weeks', 'fee_given_up_per_extra_order'])} in the last 4 weeks", "neg")
    gap()
    d = sp.iloc[::-1]
    f = points(d.spec, d.lift_pct, d.lo95, d.hi95, 560, "The lift under 17 different analysis choices (95% interval)", None, "% more night orders than the paying group", orient="h", hover="%{y}<br>%{x:.1f}%",
               colors=[INK if x else S[0] if z else FLAT for x, z in zip(d.reported, d.excludes_zero)])
    f.add_vline(x=0, line_color=INK2, line_width=1)
    f.add_vline(x=need, line_dash="dash", line_color=NEG, annotation_text=f"needed to pay: +{need:.0f}%", annotation_font_color=INK2, annotation_position="top left")
    f.update_xaxes(showgrid=True, gridcolor=GRID)
    st.plotly_chart(f, width="stretch")
    st.caption("Black = reported result, grey = cannot be told from zero. Free delivery makes customers who already order at night order more often; it does not bring clearly more people to the night. The time-window rows show the novelty wearing off.")
    a, b = st.columns(2)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[*pk.week, *pk.week[::-1]], y=[*pk.all_looks_hi, *pk.all_looks_lo[::-1]], fill="toself", fillcolor="rgba(37,125,224,.12)", line=dict(width=0), mode="lines", name="95% band for all 8 looks", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=pk.week, y=pk.cumulative_lift_pct, name="Result so far", mode="lines+markers", line=dict(color=S[0], width=2), marker=dict(size=8), hovertemplate="after week %{x}: +%{y:.0f}%<extra></extra>"))
    fig.add_trace(go.Scatter(x=pk.week, y=pk.weekly_lift_pct, name="That week alone", mode="lines+markers", line=dict(color=S[1], width=2, dash="dot"), marker=dict(size=7), hovertemplate="week %{x} alone: %{y:.0f}%<extra></extra>"))
    fig.add_hline(y=0, line_color=AXIS)
    a.plotly_chart(legend_below(layout(fig, 340, "What stopping early would have told you", "% lift", "weeks of data")), width="stretch")
    a.caption(f"Stop after one week and the report says +{pk.cumulative_lift_pct.iloc[0]:.0f}%, more than twice the final figure and ten times the last fortnight's.")
    ss = table("robust_steady_state.csv")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=ss.week, y=ss.observed_lift_pct, name="Observed", mode="markers", marker=dict(size=10, color=S[0]), error_y=dict(type="data", symmetric=False, array=ss.hi95 - ss.observed_lift_pct, arrayminus=ss.observed_lift_pct - ss.lo95, color=INK2, thickness=1.3)))
    fig.add_trace(go.Scatter(x=ss.week, y=ss.fitted_lift_pct, name="Fading effect, fitted", mode="lines", line=dict(color=INK, width=2)))
    fig.add_hline(y=0, line_color=AXIS)
    b.plotly_chart(legend_below(layout(fig, 340, "Where the lift is heading", "% lift", "week of the experiment")), width="stretch")
    b.caption(f"The effect halves every {st8['half_life_weeks']:.1f} weeks towards about {st8['plateau_pct']:.0f}%, and with 95% confidence settles below {st8['plateau_upper95']:.0f}%. A constant effect is ruled out (p < 0.001). "
              f"In any two weeks the test can only see lifts above {pw.loc['Last 2 weeks', 'smallest_detectable_lift_pct']:.0f}%, so a small lasting effect is possible, but far below what would pay.")
    with st.expander("How to read this without a statistics background"):
        st.markdown("* **What is proven:** offering free delivery instead of a ₹25 fee caused more night orders. Customers were assigned by chance, so nothing else explains the gap.\n"
                    "* **What is not proven by this test:** anything about store numbers, opening hours, baskets or promo codes. Those comparisons were not randomised and are labelled OBSERVED elsewhere.\n"
                    f"* **Why the answer is still no:** each extra order costs ₹{pr.loc['All 8 weeks', 'fee_given_up_per_extra_order']:.0f} in fees given up, because orders that would have come anyway are free too. It earns ₹62.")


def churn_panel():
    s, m, dr, mem, win = table("churn_summary.json"), table("churn_models.csv"), table("churn_drivers.csv"), table("churn_memoryless.csv"), table("churn_windows.csv")
    st.subheader("Churn: can we see it coming, and is it churn at all?")
    c = st.columns(4)
    k = s["memoryless"]
    kpi_card(c[0], "Customers silent for 4 weeks", f"{k['actual_silent_pct']:.1f}%", "OBSERVED · weeks 5–8, among those who ordered in weeks 1–4")
    kpi_card(c[1], "Expected from chance alone", f"{k['expected_silent_pct']:.1f}%", "OBSERVED · if nobody ever left and each simply orders at their own rate")
    kpi_card(c[2], "Prediction quality, all behaviours", f"{s['auc_full']:.3f}", f"OBSERVED · {s['auc_count_only']:.3f} with order count alone (0.5 = coin toss, 1 = perfect)")
    kpi_card(c[3], "Prediction from bad service alone", f"{s['auc_service']:.3f}", "OBSERVED · late, refunded or slow orders say nothing about who goes quiet")
    gap()
    callout("<b>Silence is not churn here.</b> Almost everyone who goes quiet for a month does so by chance, because they order rarely. A win-back campaign aimed at quiet customers would mostly pay people who were coming back anyway. "
            "The lever that matters is how often a customer orders.")
    a, b = st.columns(2)
    fig = go.Figure()
    fig.add_trace(go.Bar(x=mem.orders_in_4_weeks, y=mem.actual_silent_pct, name="Went silent", marker=dict(color=S[0], line=dict(color="#fff", width=2)), customdata=mem.customers, hovertemplate="%{x} orders: %{y:.1f}% silent (%{customdata:,} customers)<extra></extra>"))
    fig.add_trace(go.Scatter(x=mem.orders_in_4_weeks, y=mem.expected_silent_pct, name="Expected if nobody ever leaves", mode="markers", marker=dict(size=12, color=INK, symbol="line-ew-open", line=dict(width=3)), hovertemplate="expected %{y:.1f}%<extra></extra>"))
    a.plotly_chart(legend_below(layout(fig, 340, "Silent in the next 4 weeks, by orders in the last 4", "% of customers", "orders in the previous 4 weeks")), width="stretch")
    d = dr.iloc[::-1]
    f = points(d.label, d.odds_ratio, d.lo95, d.hi95, 340, "What goes with falling silent (below 1 = less likely)", None, "odds ratio per standard deviation", orient="h", hover="%{y}<br>%{x:.2f}",
               colors=[S[0] if p < .05 / len(dr) else FLAT for p in d.p_value])
    f.add_vline(x=1, line_color=INK2, line_width=1)
    b.plotly_chart(f, width="stretch")
    after = win.iloc[1]
    st.caption(f"Model trained on weeks 1–12 outcomes and judged on weeks 13–16 ({s['test_customers']:,} customers). 'Different stores used' is largely a second measure of order count, since stores are assigned at random. After the night launch the "
               f"excess over chance is {after.excess_pp:.1f} points (95% interval {after.excess_lo95:.1f} to {after.excess_hi95:.1f}): real but small, as the launch effect faded. Associations, not causes.")
    with st.expander("Model comparison"):
        grid(m.rename(columns={"model": "Model", "auc": "AUC", "auc_lo95": "low", "auc_hi95": "high", "brier": "Brier score", "log_loss": "Log loss", "predicted_silent_pct": "Predicted silent, %", "actual_silent_pct": "Actual, %"}).round(3))


def forecast_trust(ser: str):
    st.subheader("How far can this forecast be trusted?")
    v, t = table("fcval_vs_simple.csv"), table("fcval_totals.csv").set_index("series")
    r, x = t.loc[ser], v[v.series == ser].set_index("simple_rule")
    wk, avg = x.loc["Same night last week"], x.loc["Mean of the last 14 nights"]
    c = st.columns(4)
    kpi_card(c[0], "Next 28 nights in total", f"{r.forecast_28d:,.0f}", f"FORECAST · 95% interval {r.lo95:,.0f}–{r.hi95:,.0f}")
    kpi_card(c[1], "Typical error of a 4-week total", f"{r.error_pct:.1f}%", f"FORECAST · from {int(r.origins_used)} past start dates, 14+ nights ahead")
    kpi_card(c[2], "Against 'same as last week'", f"{wk.gain_pp:+.1f} pts", f"FORECAST · error {wk.wape_chosen_pct:.1f}% vs {wk.wape_simple_pct:.1f}%; {'clearly better' if wk.clearly_better else 'not clearly better'}", "pos" if wk.clearly_better else None)
    kpi_card(c[3], "Against a plain 14-night average", f"{avg.gain_pp:+.1f} pts", f"FORECAST · error {avg.wape_chosen_pct:.1f}% vs {avg.wape_simple_pct:.1f}%; {'clearly better' if avg.clearly_better and avg.gain_pp > .2 else 'no real difference'}")
    st.caption("29 start dates, each forecast made with earlier nights only. Intervals for the gain allow for overlapping windows. Plainly: demand has been flat since week 12, so a two-week average predicts as well as any model here. "
               "Neighbouring start dates share data, so the interval rests on fewer independent tests than 29.")
    st.subheader("The same 28 nights under the plan")
    s = table("fcval_scenarios.csv")
    a, b = st.columns([3, 2])
    fig = go.Figure(go.Bar(y=s.scenario[::-1], x=s.cm_28d[::-1], orientation="h", marker=dict(color=[INK2 if k == "FORECAST" else POS if v >= 0 else NEG for k, v in zip(s.kind[::-1], s.cm_28d[::-1])], line=dict(color="#fff", width=2)),
                           text=[inr(v) for v in s.cm_28d[::-1]], textposition="outside", cliponaxis=False, textfont=dict(color=INK), customdata=s.orders_28d[::-1], hovertemplate="%{y}<br>₹%{x:,.0f}<br>%{customdata:,.0f} orders<extra></extra>"))
    fig.add_vline(x=0, line_color=AXIS)
    fig = layout(fig, 300, "Night margin over the next 28 nights, all cities (₹)", legend=False)
    fig.update_xaxes(range=[s.cm_28d.min() * 1.25, s.cm_28d.max() * 1.6])
    a.plotly_chart(fig, width="stretch")
    grid(pd.DataFrame({"Scenario": s.scenario.str.replace("INR ", "₹").str.replace(", 4 stores per city", ""), "Orders": s.orders_28d.map("{:,.0f}".format), "Margin": s.cm_28d.map(inr)}), on=b)
    b.caption("Official margin. The fee effect uses the lift of the last two weeks. Demand kept after closures is an assumption (80–100%); see Demand & Capacity for the evidence.")


def break_even_panel(sc, base):
    from src.bonus.whatif import what_must_be_true
    st.subheader("What must be true for this scenario to break even?")
    t = what_must_be_true(sc, base)
    unit = {"share": lambda v: f"{100 * v:.0f}%", "% change": lambda v: f"{v:+.0f}%", "%": lambda v: f"{v:.0f}%", "INR": lambda v: f"₹{v:,.0f}"}
    rows = []
    for r in t.itertuples():
        f = unit[r.unit]
        hit = r.break_even is not None and not pd.isna(r.break_even)
        rows.append({"Lever": r.label, "Set to": f(r.setting), "Break-even at": f(r.break_even) if hit else "no effect here" if r.no_effect else "cannot get there alone",
                     "Reading": ("" if not hit else ("makes money above this" if r.profitable_when == "higher" else "makes money below this"))})
    grid(pd.DataFrame(rows))
    st.caption("One lever at a time, the others as set above. 'Demand that follows' matters only where stores close.")


def saved_scenarios(name_default: str, tot, assumptions: str):
    st.subheader("Compare scenarios side by side")
    keep = st.session_state.setdefault("saved_scenarios", [])
    a, b, c = st.columns([3, 1, 1])
    st.session_state.setdefault("sc_name", name_default)
    name = a.text_input("Name this scenario", max_chars=40, label_visibility="collapsed", key="sc_name")
    if b.button("Add to comparison", width="stretch", type="primary", key="sc_add"):
        keep[:] = [k for k in keep if k["Scenario"] != name][-5:] + [{"Scenario": name, "Night orders": tot.night_orders, "Margin (8 weeks)": tot.cm, "Margin per order": tot.cm_per_order,
                                                                     "Orders per store-night": tot.orders_per_store_night, "Break-even orders": tot.break_even_orders_per_store_night, "Assumptions": assumptions}]
    if c.button("Clear", width="stretch", key="sc_clear"):
        keep.clear()
    if not keep:
        st.caption("Set the levers, then add up to six scenarios here to compare them.")
        return
    d = pd.DataFrame(keep)
    x, y = st.columns([2, 3])
    fig = go.Figure(go.Bar(y=d.Scenario[::-1], x=d["Margin (8 weeks)"][::-1], orientation="h", marker=dict(color=[POS if v >= 0 else NEG for v in d["Margin (8 weeks)"][::-1]], line=dict(color="#fff", width=2)),
                           text=[inr(v) for v in d["Margin (8 weeks)"][::-1]], textposition="auto", hovertemplate="%{y}<br>₹%{x:,.0f}<extra></extra>"))
    fig.add_vline(x=0, line_color=AXIS)
    x.plotly_chart(layout(fig, 90 + 46 * len(d), "Night margin, 8 weeks (₹)", legend=False), width="stretch")
    grid(d.assign(**{"Night orders": d["Night orders"].map("{:,.0f}".format), "Margin (8 weeks)": d["Margin (8 weeks)"].map(inr), "Margin per order": d["Margin per order"].map(lambda v: inr(v, 2)),
                            "Orders per store-night": d["Orders per store-night"].round(1), "Break-even orders": d["Break-even orders"].round(1)}), on=y)
    with y:
        download(d, "saved_scenarios.csv", "Download comparison (CSV)")
