"""Look and feel shared by every dashboard page: colours, CSS, KPI cards, chart helpers, cached tables."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dashboard" / "data"

# ----------------------------------------------------------------------------- design tokens
S = ["#2563c9", "#df752e", "#098775", "#bf8507", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
CITY_COLOR = {"Bengaluru": S[0], "Mumbai": S[1], "Gurugram": S[2], "Hyderabad": S[3]}
PERIOD_COLOR = {"Night": S[0], "Day": S[1]}
GROUP_COLOR = {"free_delivery": S[0], "control": S[1]}
INK, INK2, GRID, AXIS = "#152b45", "#50657b", "#e4ebf4", "#b9c8da"
NEG, POS, MID, FLAT = "#ce4256", "#2563c9", "#efefef", "#9c9c9c"
DIVERGING = [[0, "#b62944"], [0.25, "#ec8a8a"], [0.5, MID], [0.75, "#84b9f3"], [1, "#1757ac"]]
SEQUENTIAL = [[0, "#cce3fd"], [0.5, "#519ced"], [1, "#0e3d7e"]]

CSS = """
<style>
  .block-container {padding-top: 3.7rem; padding-bottom: 3rem; max-width: 1480px;}
  h1, h2, h3 {font-family: system-ui, -apple-system, "Segoe UI", sans-serif; letter-spacing: -0.015em; color: #101f38;}
  h1 {font-size: clamp(1.6rem, 2.3vw, 2.15rem) !important; font-weight: 700 !important; padding: 0 0 .15rem !important;}
  h3 {font-size: 1.18rem !important; font-weight: 650 !important; padding-top: 1.1rem !important;}
  .crumb {font-size: .74rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: #1757ac; margin-bottom: -10px;}

  .kpi {background: #fff; border: 1px solid #dce5ef; border-radius: 14px; padding: 16px 17px; min-height: 132px; overflow-wrap: anywhere;
        box-shadow: 0 3px 10px rgba(20,47,81,.045);}
  [data-testid="stColumn"]:has(.kpi) > div, [data-testid="stColumn"]:has(.kpi) [data-testid="stVerticalBlock"] {height: 100%;}
  [data-testid="stElementContainer"]:only-child:has(.kpi), [data-testid="stElementContainer"]:only-child:has(.kpi) :is([data-testid="stMarkdown"], [data-testid="stMarkdownContainer"], .kpi) {height: 100%;}
  .kpi .lbl {font-size: .84rem; color: #40556f; font-weight: 600; line-height: 1.25;}
  .kpi .val {font-size: clamp(1.22rem, 1.68vw, 1.72rem); letter-spacing: -.035em; font-weight: 700; color: #101f38; margin-top: 5px; line-height: 1.15; font-variant-numeric: tabular-nums;}
  .kpi .sub {font-size: .8rem; color: #5b6675; margin-top: 6px; line-height: 1.35;}
  .kpi .neg {color: #b62944;} .kpi .pos {color: #08745f;}
  .chip {display: inline-block; padding: 1px 7px; border-radius: 5px; font-size: .65rem; font-weight: 700; letter-spacing: .04em; margin-right: 5px;}
  .chip.observed {background: #e8edf3; color: #33404f;} .chip.causal {background: #dff3e4; color: #0a5c1b;}
  .chip.forecast {background: #e4effc; color: #1757ac;} .chip.hypothetical {background: #fff1d6; color: #7a5200;}
  .chip.judgement {background: #f0e9fd; color: #53369f;}

  .callout {border-left: 4px solid #2563c9; background: #eef5fd; padding: 13px 18px; border-radius: 8px; margin: 12px 0; line-height: 1.5;}
  .callout.warn {border-left-color: #ce4256; background: #fdf1f1;}
  .callout.limit {border-left-color: #bf8507; background: #fff8e8; color: #584322;}
  .hero {background: linear-gradient(115deg,#0e203e 0%,#153562 61%,#074655 100%); color: #fff; border-radius: 14px; padding: clamp(18px,2vw,32px); margin: 0 0 4px;}
  .hero .ask {font-size: clamp(1.24rem,1.8vw,1.72rem); font-weight: 700; line-height: 1.3; letter-spacing: -.01em;}
  .hero .why {color: #d9e7f6; font-size: .95rem; margin-top: 8px; line-height: 1.5; max-width: 1040px;}
  .hero .nums {display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; margin-top: 20px; padding-top: 17px; border-top: 1px solid #ffffff38;}
  .hero .n {font-size: clamp(1.15rem,1.48vw,1.52rem); font-weight: 700; font-variant-numeric: tabular-nums;} .hero .n.neg {color: #ff9c9c;} .hero .n.pos {color: #67ebcf;}
  .hero .t {font-size: .8rem; color: #c4d7ec; margin-top: 1px;}
  .badge {display:inline-block; padding: 2px 10px; border-radius: 999px; font-size: .75rem; font-weight: 700;}
  .badge.llm {background:#e6f0fc; color:#1757ac;} .badge.off {background:#e8edf3; color:#33404f;} .badge.sim {background:#fff1d6; color:#7a5200;}
  .small {font-size: .82rem; color: #5b6675;}

  [data-testid="stPlotlyChart"] {background: #fff; border: 1px solid #dce5ef; border-radius: 12px; padding: 6px 0 2px; overflow: hidden; box-shadow: 0 3px 10px rgba(20,47,81,.045);}
  [data-testid="stDataFrame"] {border-radius: 10px; overflow: hidden;}
  [data-testid="stExpander"] details {background: #fff; border-color: #dce5ef; border-radius: 10px;}
  [data-testid="stSidebar"] [data-testid="stExpander"] details {background: transparent; border-color: #2c3d56;}
  [data-testid="stSidebar"] [data-testid="stCaptionContainer"], [data-testid="stSidebar"] [data-testid="stCaptionContainer"] * {color: #b5c2d3 !important; opacity: 1;}
  .navhead {font-size: .69rem; font-weight: 700; color: #8fa2bb; text-transform: uppercase; letter-spacing: .08em; margin: 10px 0 2px 10px;}
  [data-testid="stSidebar"] [class*="st-key-nav_"] button {justify-content: flex-start; min-height: 0; padding: 4px 10px; border-radius: 7px;}
  [data-testid="stSidebar"] [class*="st-key-nav_"] button > div {justify-content: flex-start; text-align: left;}
  [data-testid="stSidebar"] [class*="st-key-nav_"] button[kind="tertiary"]:hover {background: #1d2d45;}
  [data-testid="stSidebar"] [class*="st-key-nav_"] {margin-bottom: -13px;}
  .brand {display:flex; gap:12px; align-items:center; padding:0 6px 14px; border-bottom:1px solid #ffffff29;}
  .brand .mark {display:grid; place-items:center; width:38px; height:38px; border-radius:12px; background:#174865; color:#84f1de; font-size:1.68rem;}
  .brand b {color:#fff; font-size:1.06rem; letter-spacing:-.02em;}
  .brand small {display:block; color:#b4c8de; font-size:.78rem;}
  .hero .eyebrow {color:#83f2d9; font-size:.7rem; font-weight:700; letter-spacing:.14em; margin-bottom:8px;}
  .kpi:has(.val.neg) {border-top:3px solid #db6071; padding-top:14px;}
  .kpi:has(.val.pos) {border-top:3px solid #179882; padding-top:14px;}
  .kpi .sub .chip {margin-bottom:3px;}
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(6) .kpi) .kpi {min-height:167px;}
  [data-testid="stColumn"]:has(.kpi) [data-testid="stExpander"] {margin-top:8px;}
  [data-testid="stMain"] [data-testid="stPlotlyChart"] {margin-top:6px;}
  [data-testid="stMain"] [data-testid="stHorizontalBlock"]:has([class*="st-key-tour_"]) {margin-top:6px;}
  [data-testid="stSidebar"] [class*="st-key-nav_"] button[kind="primary"] {background:#1a4a78; border-color:#1a4a78; box-shadow:inset 3px 0 #63e1cd;}
  [data-testid="stSidebar"] [class*="st-key-nav_"] button p {font-size:.87rem; line-height:1.35;}
  [data-testid="stSidebar"] .navhead {color:#9cb7d4; margin-top:13px;}
  [class*="st-key-tour_"] button {font-weight:600; min-height:3rem; border-color:#cfdeed; color:#164e93;}
  .kpi abbr {text-decoration:underline dotted #8da5bd; text-underline-offset:3px; cursor:help;}
  @media (min-width:761px) and (max-width:1260px) {
    .hero .nums {grid-template-columns:repeat(2,minmax(0,1fr));}
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5) .kpi) > [data-testid="stColumn"],
    [data-testid="stHorizontalBlock"]:has([class*="st-key-tour_"]) > [data-testid="stColumn"] {flex:1 1 28% !important; min-width:0;}
  }
  @media (max-width:760px) {
    .hero .nums {grid-template-columns:repeat(2,minmax(0,1fr));}
    .block-container {padding-inline:1rem;}
    .hero .nums {gap:12px;}
    .hero .t {font-size:.76rem;}
    [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .kpi) > [data-testid="stColumn"],
    [data-testid="stHorizontalBlock"]:has([class*="st-key-tour_"]) > [data-testid="stColumn"] {flex:1 1 44% !important; min-width:0 !important; width:auto !important;}
    .kpi {min-height:0; padding:12px;}
    .kpi .val {font-size:1.17rem;}
    .hero .why, .callout {font-size:.9rem;}
  }
  @media (max-width:380px) {.hero .nums {grid-template-columns:1fr;}}
</style>"""


@st.cache_data
def table(name):
    p = DATA / name
    return json.loads(p.read_text()) if name.endswith(".json") else pd.read_csv(p)


# ----------------------------------------------------------------------------- numbers and cards
def inr(x, d=0):
    if pd.isna(x):
        return "-"
    a = abs(x)
    s = f"{a / 1e7:,.2f} Cr" if a >= 1e7 else f"{a / 1e5:,.2f} L" if a >= 1e5 else f"{a:,.{d}f}"
    return ("-" if x < 0 else "") + "₹" + s


def kpi_card(col, label, value, sub="", tone=None):
    """`sub` may start with an evidence label ("CAUSAL · ..."): it becomes a coloured chip."""
    glossary = {
        "GMV": "Gross merchandise value before discounts and refunds.",
        "AOV": "Gross merchandise value divided by delivered orders.",
        "Net revenue": "Goods margin after discounts plus delivery fees.",
        "Contribution margin": "Net revenue less rider, packaging and allocated store costs.",
        "Night share": "Night orders as a share of delivered orders in this view.",
        "Night repeat rate": "Share of night customers with at least two delivered night orders.",
        "On-time": "Share delivered within the promised minutes.",
        "Night CM · 8 weeks": "Contribution margin after allocated store costs. The official calculation excludes refunds.",
        "Free-delivery lift": "Relative change in night orders per assigned user versus the paid group.",
    }
    if label in glossary:
        label = f'<abbr title="{glossary[label]}">{label}</abbr>'
    cls = f"val {tone}" if tone else "val"
    sub = re.sub(r"^(OBSERVED|CAUSAL|FORECAST|HYPOTHETICAL|JUDGEMENT)(?: · |, |$)", lambda m: f'<span class="chip {m[1].lower()}">{m[1]}</span>', sub)
    col.markdown(f'<div class="kpi"><div class="lbl">{label}</div><div class="{cls}">{value}</div>'
                 f'<div class="sub">{sub}</div></div>', unsafe_allow_html=True)


def callout(text, kind=""):
    st.markdown(f'<div class="callout {kind}">{text}</div>', unsafe_allow_html=True)


def gap(px=10):
    st.markdown(f'<div style="height:{px}px"></div>', unsafe_allow_html=True)


def download(df, name, label="Download CSV"):
    st.download_button(label, df.to_csv(index=False).encode("utf-8"), file_name=name, mime="text/csv", key=f"dl_{name}")


WORDS = {"cm": "CM", "vcm": "variable CM", "gmv": "GMV", "aov": "AOV", "mae": "MAE", "rmse": "RMSE", "wape": "WAPE", "po": "per order", "pct": "%", "inr": "(₹)", "ci": "CI", "id": "ID",
         "ist": "(IST)", "wk": "week", "8wk": "(8 weeks)", "be": "break-even", "h": "(hold-out)", "avg": "average", "n": "count", "rel": "relative", "abs": "absolute", "itt": "ITT",
         "p": "p", "sql": "SQL", "lo95": "low (95%)", "hi95": "high (95%)", "lo80": "low (80%)", "hi80": "high (80%)", "dax": "DAX"}
HEADS = {"p_value": "p-value", "p_holm": "p-value (Holm)", "p_holm_within_metric": "p-value (Holm)", "rel_lift_pct": "Lift, %", "rel_lift_ci_low": "Lift, low", "rel_lift_ci_high": "Lift, high",
         "treatment_mean": "Free delivery", "control_mean": "Pays ₹25", "abs_diff": "Difference", "ci_low": "Low", "ci_high": "High", "std_mean_diff": "Standardised difference", "n_t": "Users, free",
         "n_c": "Users, paying", "night_cm": "Night CM (₹)", "cm": "CM (₹)", "bias_pct": "Bias, %", "n": "Forecasts compared", "k": "k", "on_time_pct": "On time, %"}
MODEL = {"ses": "Exponential smoothing", "moving_avg_7": "Average of last 7 nights", "mean_14": "Average of last 14 nights", "holt_winters": "Holt-Winters", "naive": "Same as last night",
         "seasonal_naive": "Same night last week", "novelty_decay": "Fading launch effect", "linear_trend": "Straight-line trend"}


def heading(c) -> str:
    """Readable table header for a column name."""
    c = str(c)
    if c in HEADS or "_" not in c and c.lower() not in WORDS and c != c.lower():
        return HEADS.get(c, c)
    t = " ".join(WORDS.get(w, w) for w in c.split("_"))
    return t[:1].upper() + t[1:]


def grid(data, on=st, **kw):
    """Table with readable headers. Accepts a DataFrame or a Styler."""
    cols = (data if isinstance(data, pd.DataFrame) else data.data).columns
    on.dataframe(data, **{"hide_index": True, "width": "stretch", "column_config": {c: heading(c) for c in cols}, **kw})


# ----------------------------------------------------------------------------- charts
def layout(fig, h=360, title=None, ytitle=None, xtitle=None, legend=True):
    fig.update_layout(
        height=h, margin=dict(l=18, r=24, t=(48 if title else 14) + (24 if legend else 0), b=12),
        title=dict(text=title, font=dict(size=14, color=INK, weight=650), x=0, xref="container", y=1, yref="container", yanchor="top", pad=dict(l=16, t=14)),
        paper_bgcolor="#ffffff", plot_bgcolor="#ffffff", font=dict(family="system-ui, Segoe UI, sans-serif", color=INK2, size=12),
        showlegend=legend, legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0, font=dict(color=INK2), bgcolor="rgba(255,255,255,0)"),
        hoverlabel=dict(bgcolor="#ffffff", font_color=INK, font_size=13, bordercolor=AXIS), bargap=0.28)
    fig.update_xaxes(showgrid=False, automargin=True, linecolor=AXIS, title=xtitle, tickfont=dict(color=INK2))
    fig.update_yaxes(gridcolor=GRID, automargin=True, zerolinecolor=AXIS, title=ytitle, tickfont=dict(color=INK2))
    return fig


def legend_below(fig, rows=1):
    """Legend at the bottom edge of the chart, below the axis title whatever the chart's height."""
    fig.update_layout(margin=dict(t=fig.layout.margin.t - 24, b=48 + 20 * rows), legend=dict(orientation="h", yref="container", yanchor="bottom", y=0.012, xanchor="left", x=0))
    return fig


def bar(df, x, y, color=None, cmap=None, h=340, title=None, ytitle=None, xtitle=None, text_fmt=None, orient="v", barmode="group"):
    fig = go.Figure()
    groups = [None] if color is None else list(dict.fromkeys(df[color]))
    for g in groups:
        d = df if g is None else df[df[color] == g]
        col = (cmap or {}).get(g, S[0]) if g is not None else S[0]
        txt = d[y].map(text_fmt) if text_fmt else None
        kw = dict(x=d[x], y=d[y]) if orient == "v" else dict(y=d[x], x=d[y], orientation="h")
        fig.add_trace(go.Bar(**kw, name=str(g) if g is not None else y, marker=dict(color=col, line=dict(color="#ffffff", width=2)),
                             text=txt, textposition="outside", cliponaxis=False, textfont=dict(color=INK),
                             hovertemplate=f"%{{{'x' if orient == 'v' else 'y'}}}<br>{heading(y)}: %{{{'y' if orient == 'v' else 'x'}:,.2f}}<extra>{g or ''}</extra>"))
    fig.update_layout(barmode=barmode)
    return layout(fig, h, title, ytitle, xtitle, legend=color is not None)


def signed_bar(df, x, y, h=320, title=None, ytitle=None, orient="v"):
    cols = [POS if v >= 0 else NEG for v in df[y]]
    kw = dict(x=df[x], y=df[y]) if orient == "v" else dict(y=df[x], x=df[y], orientation="h")
    big = df[y].abs().max() >= 1000
    labels = ([f"{v:,.0f}" if big else f"{v:,.2f}" for v in df[y]]) if len(df) <= 12 else None
    fig = go.Figure(go.Bar(**kw, marker=dict(color=cols, line=dict(color="#ffffff", width=2)),
                           text=labels, textposition="outside", cliponaxis=False, textfont=dict(color=INK),
                           hovertemplate="%{x}<br>%{y:,.2f}<extra></extra>" if orient == "v" else "%{y}<br>%{x:,.2f}<extra></extra>"))
    return layout(fig, h, title, ytitle, legend=False)


def points(x, y, lo, hi, h=320, title=None, ytitle=None, xtitle=None, colors=None, hover="%{x}<br>%{y:.2f}", orient="v"):
    """Estimates with 95% intervals (vertical, or horizontal for long labels)."""
    x, y, lo, hi = (list(v) for v in (x, y, lo, hi))
    err = dict(type="data", symmetric=False, array=[b - a for a, b in zip(y, hi)], arrayminus=[a - b for a, b in zip(y, lo)], color=INK2, thickness=1.5, width=4)
    kw = dict(x=x, y=y, error_y=err) if orient == "v" else dict(y=x, x=y, error_x=err)
    fig = go.Figure(go.Scatter(**kw, mode="markers", marker=dict(size=11, color=colors or S[0], line=dict(color="#fff", width=2)), hovertemplate=hover + "<extra></extra>"))
    fig = layout(fig, h, title, ytitle, xtitle, legend=False)
    (fig.update_xaxes if orient == "v" else fig.update_yaxes)(type="category")       # "9-10" is a band, not a date
    return fig
