"""Static figures for the PDF report (matplotlib). All values read from generated tables."""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.config import FIGURES_DIR, TABLES_DIR  # noqa: E402

S = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
POS, NEG, INK, INK2, GRID, AXIS = "#257de0", "#dc3c3d", "#191919", "#666666", "#e7e7e7", "#c2c2c2"
CITY = {"Bengaluru": S[0], "Mumbai": S[1], "Gurugram": S[2], "Hyderabad": S[3]}

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
                     "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlecolor": INK, "axes.titlelocation": "left",
                     "legend.frameon": False, "figure.dpi": 150})


def _save(fig, name):
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / name, dpi=200, bbox_inches="tight")
    plt.close(fig)


def _labels(ax, bars, fmt="{:,.2f}", pad=1.5):
    for b in bars:
        v = b.get_height()
        ax.annotate(fmt.format(v), (b.get_x() + b.get_width() / 2, v), xytext=(0, pad if v >= 0 else -pad),
                    textcoords="offset points", ha="center", va="bottom" if v >= 0 else "top", fontsize=8, color=INK)


def waterfall():
    wf = pd.read_csv(TABLES_DIR / "econ_waterfall.csv")
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4), sharey=True)
    for ax, p in zip(axes, ["Night", "Day"]):
        steps = ["Goods margin 22%", "+ Delivery fee", "- Rider cost", "- Packaging", "- Night store cost", "= Contribution margin"]
        if p == "Day":
            steps.remove("- Night store cost")
        w = wf[(wf.period == p) & wf.step.isin(steps)]
        cum, labels = 0.0, []
        for i, r in enumerate(w.itertuples()):
            v = r.per_order_inr
            if r.step.startswith("="):
                ax.bar(i, v, color=POS if v >= 0 else NEG, width=0.6, edgecolor="white")
                ax.text(i, v + (3 if v >= 0 else -3), f"{v:,.2f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=8, color=INK)
            else:
                ax.bar(i, v, bottom=cum, color="#84b9f3" if v >= 0 else "#ec8a8a", width=0.6, edgecolor="white")
                ax.text(i, cum + v + (3 if v >= 0 else -3), f"{v:+,.2f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=8, color=INK)
                cum += v
            labels.append(r.step.replace("- ", "").replace("+ ", "").replace("= ", ""))
        ax.axhline(0, color=AXIS, lw=0.8)
        ax.set_xticks(range(len(labels)), labels, rotation=25, ha="right")
        ax.set_title(f"{p}: per-order margin build-up (INR)")
        ax.set_ylim(-35, 160)
    axes[0].set_ylabel("INR per order")
    _save(fig, "fig_waterfall.png")


def hourly():
    h = pd.read_csv(TABLES_DIR / "econ_hourly.csv")
    fig, ax = plt.subplots(figsize=(10, 2.9))
    bars = ax.bar(h.hour_ist, h.cm_po, color=[POS if v >= 0 else NEG for v in h.cm_po], width=0.7, edgecolor="white")
    for b, v in zip(bars, h.cm_po):
        ax.text(b.get_x() + b.get_width() / 2, v + (2 if v >= 0 else -2), f"{v:.0f}", ha="center",
                va="bottom" if v >= 0 else "top", fontsize=7, color=INK)
    ax.axhline(0, color=AXIS, lw=0.8)
    ax.set_xticks(range(24)); ax.set_xlabel("IST hour"); ax.set_ylabel("INR per order")
    ax.set_title("Contribution margin per order by IST hour, since launch (hours 04-05 have no orders)")
    _save(fig, "fig_hourly_cm.png")


def city_group():
    cg = pd.read_csv(TABLES_DIR / "econ_city_group.csv")
    cp = pd.read_csv(TABLES_DIR / "econ_city_period.csv")
    order = cp[cp.period == "Night"].sort_values("cm_per_order").city.tolist()
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.2))
    n = cp[cp.period == "Night"].set_index("city").loc[order]
    b = axes[0].bar(order, n.cm_per_order, color=[POS if v >= 0 else NEG for v in n.cm_per_order], width=0.6, edgecolor="white")
    _labels(axes[0], b); axes[0].axhline(0, color=AXIS, lw=0.8)
    axes[0].set_title("Night CM per order by city (all night orders)"); axes[0].set_ylabel("INR per night order")
    x = np.arange(len(order)); w = 0.38
    for i, (g, col) in enumerate([("control", S[1]), ("free_delivery", S[0])]):
        d = cg[cg.experiment_group == g].set_index("city").loc[order]
        bb = axes[1].bar(x + (i - 0.5) * w, d.cm_po, width=w, color=col, edgecolor="white", label=g + (" (pays INR 25)" if g == "control" else " (INR 0)"))
        _labels(axes[1], bb, "{:.0f}")
    axes[1].axhline(0, color=AXIS, lw=0.8); axes[1].set_xticks(x, order)
    axes[1].set_title("Night CM per order by fee arm (store cost allocated per order)")
    axes[1].legend(loc="lower right", fontsize=8)
    _save(fig, "fig_city_night_cm.png")


def store_breakeven():
    st = pd.read_csv(TABLES_DIR / "econ_store_night.csv").sort_values(["city", "store_id"])
    fig, ax = plt.subplots(figsize=(10, 3.0))
    ax.bar(st.store_id, st.avg_orders_per_night, color=[CITY[c] for c in st.city], width=0.7, edgecolor="white")
    be = 2300 / st.vcm_per_order.mean()
    ax.axhline(be, color=NEG, ls="--", lw=1.2)
    ax.text(7.5, be + 1.2, f"break-even ~{be:.0f} orders / store-night", ha="center", color=INK, fontsize=8)
    ax.set_ylim(0, 64)
    ax.set_ylabel("delivered orders per night"); ax.tick_params(axis="x", rotation=45)
    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for c in CITY.values()]
    ax.legend(handles, CITY.keys(), ncol=4, loc="upper right", fontsize=8)
    ax.set_title("Average night orders per store-night vs break-even (16 night-enabled stores, 56 nights)")
    _save(fig, "fig_store_breakeven.png")


def experiment():
    ex = json.loads((TABLES_DIR / "experiment_summary.json").read_text())
    w = pd.DataFrame(ex["weekly"])
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.3), gridspec_kw={"width_ratios": [1, 1.25]})
    ax = axes[0]
    ax.fill_between(w.week_num, w.rel_lift_ci_low, w.rel_lift_ci_high, color=S[0], alpha=0.15, lw=0, label="95% CI")
    ax.plot(w.week_num, w.rel_lift_pct, color=S[0], lw=2, marker="o", ms=5, mec="white", label="weekly lift")
    for x, y in zip(w.week_num, w.rel_lift_pct):
        ax.text(x, y + 2.5, f"{y + 0:.0f}%".replace("-0%", "0%"), ha="center", fontsize=7, color=INK)
    ax.axhline(0, color=AXIS, lw=0.8); ax.set_xlabel("week"); ax.set_ylabel("% lift vs control")
    ax.set_title("Novelty: weekly lift in night orders per user"); ax.legend(fontsize=8, loc="upper right")
    o = pd.DataFrame(ex["outcomes"])
    o = o[~o.metric.str.contains("conditional")].iloc[::-1]
    ax = axes[1]
    cols = [POS if lo > 0 else NEG if hi < 0 else "#9c9c9c" for lo, hi in zip(o.rel_lift_ci_low, o.rel_lift_ci_high)]
    ax.errorbar(o.rel_lift_pct, range(len(o)), xerr=[o.rel_lift_pct - o.rel_lift_ci_low, o.rel_lift_ci_high - o.rel_lift_pct],
                fmt="none", ecolor=INK2, elinewidth=1, capsize=2)
    ax.scatter(o.rel_lift_pct, range(len(o)), c=cols, s=28, zorder=3, edgecolors="white")
    ax.set_yticks(range(len(o)), [m.replace(" (INR, pre store cost)", "").replace("night_orders_per_user [PRIMARY]", "PRIMARY: night orders per user") for m in o.metric], fontsize=7)
    ax.axvline(0, color=AXIS, lw=0.8); ax.set_xlabel("% effect of free delivery (95% CI)")
    ax.set_title("ITT effects (blue = up, red = down, grey = n.s.)")
    _save(fig, "fig_experiment.png")


def forecast():
    fc = pd.read_csv(TABLES_DIR / "forecast_28d.csv", parse_dates=["date"])
    hi = pd.read_csv(TABLES_DIR / "forecast_history.csv", parse_dates=["date"])
    f, h = fc[fc.series == "Total"], hi[hi.series == "Total"]
    fig, ax = plt.subplots(figsize=(10, 2.9))
    ax.fill_between(f.date, f.lo95, f.hi95, color=S[0], alpha=0.12, lw=0, label="95% interval")
    ax.fill_between(f.date, f.lo80, f.hi80, color=S[0], alpha=0.22, lw=0, label="80% interval")
    ax.plot(h.date, h.actual, color=INK2, lw=1.6, label="actual")
    ax.plot(f.date, f.forecast, color=S[0], lw=2, ls="--", label=f"forecast ({f.model.iloc[0]})")
    ax.set_ylabel("night orders per night"); ax.legend(ncol=4, fontsize=8, loc="upper right")
    ax.set_title("Daily night orders: history (28 Sep - 22 Nov) and 4-week forecast (23 Nov - 20 Dec 2026)")
    _save(fig, "fig_forecast.png")


def weekly_cm():
    wk = pd.read_csv(TABLES_DIR / "econ_weekly.csv")
    n = wk[wk.period == "Night"]
    fig, ax = plt.subplots(figsize=(5, 2.6))
    b = ax.bar(n.week_num, n.cm_per_order, color=NEG, width=0.6, edgecolor="white")
    _labels(ax, b, "{:.1f}")
    ax.axhline(0, color=AXIS, lw=0.8); ax.set_xlabel("week"); ax.set_ylabel("INR per night order")
    ax.set_title("Night CM per order by week")
    _save(fig, "fig_weekly_night_cm.png")


def decision_risk():
    rm = pd.read_csv(TABLES_DIR / "decision_retention_map.csv").query("refund_treatment == 'none'")
    t = pd.read_csv(TABLES_DIR / "decision_tornado.csv").sort_values("swing")
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.4), gridspec_kw={"width_ratios": [1, 1.1]})
    ax = axes[0]
    for c, d in rm.groupby("city", sort=False):
        ax.fill_between(100 * d.retention, d.cm_lo95 / 1e3, d.cm_hi95 / 1e3, color=CITY[c], alpha=0.12, lw=0)
        ax.plot(100 * d.retention, d.cm / 1e3, color=CITY[c], lw=2, label=f"{c} ({int(d.stores.iloc[0])} stores)")
    ax.axhline(0, color=INK2, lw=0.9); ax.axvline(90, color=INK2, lw=0.8, ls=":")
    ax.text(60.5, 4, "closing nights = 0", fontsize=7, color=INK2)
    ax.set_xlabel("% of night demand that follows (dotted: base case)"); ax.set_ylabel("8-week night CM (INR thousand)")
    ax.set_title("How much demand has to follow?"); ax.legend(fontsize=7.5, loc="lower right")
    ax, base = axes[1], t.base_cm.iloc[0] / 1e3
    y = range(len(t))
    ax.barh(y, t.cm_low / 1e3 - base, left=base, color=NEG, height=0.6, edgecolor="white", label="unfavourable")
    ax.barh(y, t.cm_high / 1e3 - base, left=base, color=POS, height=0.6, edgecolor="white", label="favourable")
    ax.set_yticks(y, [f"{d}\n({a} / {b})" for d, a, b in zip(t.driver, t.low_setting, t.high_setting)], fontsize=6.5)
    ax.axvline(0, color=INK2, lw=0.9); ax.grid(axis="y", visible=False)
    ax.set_xlabel("plan total, 8 weeks (INR thousand)"); ax.set_title("What moves the plan most?")
    ax.legend(fontsize=7.5, loc="lower left")
    _save(fig, "fig_decision_risk.png")


def order_size():
    t = pd.read_csv(TABLES_DIR / "margin_order_size.csv")
    m = pd.read_csv(TABLES_DIR / "margin_minimum_order.csv")
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.2), gridspec_kw={"width_ratios": [1.35, 1]})
    ax, bands = axes[0], list(dict.fromkeys(t.band))
    for k, (g, c) in enumerate([("Free delivery", S[1]), ("Pays INR 25", S[0])]):
        d = t[t.fee_status == g].set_index("band").loc[bands]
        b = ax.bar(np.arange(len(bands)) + (k - .5) * .4, d.vcm_per_order, .38, color=c, edgecolor="white", label=g)
        _labels(ax, b, "{:,.0f}")
    ax.axhline(0, color=INK2, lw=.9); ax.set_xticks(range(len(bands)), bands); ax.grid(axis="x", visible=False); ax.margins(y=.12)
    ax.set_xlabel("basket, INR"); ax.set_ylabel("INR per night order"); ax.set_title("Margin before store cost, by basket size"); ax.legend(fontsize=8, loc="upper left")
    ax = axes[1]
    for g, c in [("Free delivery", S[1]), ("Pays INR 25", S[0])]:
        d = m[m.fee_status == g]
        ax.plot(d.minimum_basket, d.margin_change / 1e3, color=c, lw=2, marker="o", ms=5, label=g)
    ax.axhline(0, color=INK2, lw=.9)
    ax.set_xlabel("minimum basket, INR"); ax.set_ylabel("INR thousand, 8 weeks"); ax.set_title("Margin gained by a minimum order"); ax.legend(fontsize=8, loc="lower left")
    _save(fig, "fig_order_size.png")


def robustness():
    t = pd.read_csv(TABLES_DIR / "robust_specifications.csv").iloc[::-1].reset_index(drop=True)
    need = json.loads((TABLES_DIR / "robust_summary.json").read_text())["lift_needed_to_pay_pct"]
    fig, ax = plt.subplots(figsize=(10, 4.1))
    for i, r in t.iterrows():
        c = S[1] if r.reported else S[0] if r.excludes_zero else INK2
        ax.plot([r.lo95, r.hi95], [i, i], color=c, lw=2); ax.plot(r.lift_pct, i, "o", color=c, ms=6, mec="white")
    ax.axvline(0, color=INK2, lw=.9); ax.axvline(need, color=NEG, lw=1.4, ls="--")
    ax.text(need - .8, len(t) - 1, f"needed to pay: {need:.0f}%", color=NEG, fontsize=8, ha="right", va="center")
    ax.set_yticks(range(len(t)), t.spec, fontsize=7.5); ax.grid(axis="y", visible=False)
    ax.set_xlabel("extra night orders from free delivery, % (95% interval)"); ax.set_title("Seventeen ways to analyse the same experiment")
    _save(fig, "fig_robustness.png")


def demand_follows():
    r = pd.read_csv(TABLES_DIR / "port_routing.csv").query("period == 'Night' and city != 'All cities'")
    e = pd.read_csv(TABLES_DIR / "port_as_if_closure.csv").set_index("exposure")
    fig, axes = plt.subplots(1, 2, figsize=(10, 3))
    ax = axes[0]
    x = range(len(r))
    ax.vlines(x, r.expected_if_random_pct + r.ci_low_pp, r.expected_if_random_pct + r.ci_high_pp, color=INK2, lw=1.5)
    ax.plot(x, r.same_store_pct, "o", color=S[0], ms=8, mec="white")
    ax.axhline(r.expected_if_random_pct.mean(), color=NEG, lw=1.2, ls="--"); ax.set_ylim(20, 30); ax.set_xlim(-.5, len(r) - .5)
    ax.text(-.45, 29.2, "dashed: stores picked at random", color=NEG, fontsize=7.5)
    ax.set_xticks(x, r.city); ax.grid(axis="x", visible=False); ax.set_ylabel("% of repeat orders"); ax.set_title("Next night order from the same store")
    ax = axes[1]
    names = ["All earlier orders from stores open at night", "Both kinds", "All earlier orders from stores shut at night"]
    d = e.loc[names]
    ax.errorbar(range(3), d.night_orders, yerr=1.96 * d.se, fmt="o", color=S[0], ecolor=INK2, ms=8, mec="white", capsize=3)
    ax.set_xticks(range(3), ["Only stores\nopen at night", "Both kinds", "Only stores\nshut at night"]); ax.set_xlim(-.5, 2.5); ax.set_ylim(.5, .85); ax.grid(axis="x", visible=False)
    ax.set_ylabel("night orders per customer"); ax.set_title("Night orders, by where customers shopped before launch")
    _save(fig, "fig_demand_follows.png")


def promise_capacity():
    p = pd.read_csv(TABLES_DIR / "port_promise.csv")
    c = pd.read_csv(TABLES_DIR / "fcval_capacity.csv")
    c = c[c.scenario.str.startswith("Plan, all")]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.1), gridspec_kw={"width_ratios": [1.5, 1]})
    ax, cols = axes[0], [15, 18, 20, 25]
    for k, ((n, ts), col, nm) in enumerate([((4, 0.0), INK2, "4 stores (today)"), ((3, 1.0), S[0], "3 stores, slower case"), ((2, .5), S[1], "2 stores, half is travel"), ((2, 1.0), S[7], "2 stores, all is travel")]):
        d = p[(p.stores == n) & (p.travel_share == ts)].iloc[0]
        b = ax.bar(np.arange(4) + (k - 1.5) * .21, [d[f"within_{m}_min_pct"] for m in cols], .2, color=col, edgecolor="white", label=nm)
        _labels(ax, b, "{:.0f}")
    ax.set_xticks(range(4), [f"{m} min" for m in cols]); ax.set_ylim(0, 135); ax.set_yticks(range(0, 101, 25)); ax.grid(axis="x", visible=False)
    ax.set_ylabel("% of night orders"); ax.set_title("Delivered within the promise (hypothetical)"); ax.legend(fontsize=7.5, ncol=2, loc="upper left")
    ax = axes[1]
    b = ax.bar(range(len(c)), c.peak_per_store_p95, .55, color=[CITY[x] for x in c.city], edgecolor="white")
    _labels(ax, b, "{:.0f}")
    ax.axhline(c.most_handled_so_far.max(), color=NEG, lw=1.2, ls="--"); ax.text(-.45, c.most_handled_so_far.max() + .5, f"most one store has handled: {c.most_handled_so_far.max():.0f}", color=NEG, fontsize=7.5)
    ax.set_xticks(range(len(c)), [f"{x.city}\n({x.stores} stores)" for x in c.itertuples()], fontsize=8); ax.set_ylim(0, 42); ax.grid(axis="x", visible=False)
    ax.set_ylabel("orders per store"); ax.set_title("Busiest hour under the plan")
    _save(fig, "fig_promise_capacity.png")


def scenario_range():
    """Eight-week night margin of every option, observed and modelled."""
    w = pd.read_csv(TABLES_DIR / "whatif_scenarios.csv")
    p = pd.read_csv(TABLES_DIR / "whatif_presets.csv").set_index("scenario")
    pick = lambda k: float(w[w.scenario.str.startswith(k)].night_cm_8wk.iloc[0])  # noqa: E731
    rows = [("Everyone free", pick("C"), INK2), ("Today: half free, 16 stores", pick("A"), NEG), ("Everyone pays, 16 stores", pick("B"), INK2),
            ("Plan, conservative case", p.loc["Conservative", "cm"], S[0]), ("Close all nights", 0, INK2), ("Plan, base case", p.loc["Base case", "cm"], S[0]), ("Plan, optimistic case", p.loc["Optimistic", "cm"], S[0])]
    fig, ax = plt.subplots(figsize=(10, 2.9))
    for i, (n, v, c) in enumerate(rows[::-1]):
        ax.barh(i, v / 1e5, .6, color=c, edgecolor="white")
        ax.annotate(f"{v / 1e5:+.2f}" if v else "0", (v / 1e5, i), xytext=(4 if v >= 0 else -4, 0), textcoords="offset points", ha="left" if v >= 0 else "right", va="center", fontsize=8, color=INK)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows[::-1]]); ax.axvline(0, color=INK2, lw=.9); ax.margins(x=.1); ax.grid(axis="y", visible=False)
    ax.set_xlabel("night contribution margin over 8 weeks, INR lakh (all except 'Today' are hypothetical)"); ax.set_title("What each option is worth")
    _save(fig, "fig_options.png")


def run():
    decision_risk(); waterfall(); hourly(); city_group(); store_breakeven(); experiment(); forecast(); weekly_cm()
    order_size(); robustness(); demand_follows(); promise_capacity(); scenario_range()
    print(sorted(p.name for p in FIGURES_DIR.glob("*.png")))


if __name__ == "__main__":
    run()
