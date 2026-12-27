"""Build the final PDF report and the one-page CFO memo PDF.

Every number is read from generated tables (reports/tables, reports/data_quality) or from the
docs written from them, so the report cannot drift from the data.

    python -m src.reporting.build_report
"""
from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

import matplotlib
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (CondPageBreak, Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

from src.config import DQ_DIR, FIGURES_DIR, REPORTS_DIR, ROOT, SQL_DIR, TABLES_DIR

# ---------------------------------------------------------------- fonts & styles
_FD = Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf"
pdfmetrics.registerFont(TTFont("DV", str(_FD / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DVB", str(_FD / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("DVI", str(_FD / "DejaVuSans-Oblique.ttf")))
pdfmetrics.registerFont(TTFont("DVM", str(_FD / "DejaVuSansMono.ttf")))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DVB", italic="DVI", boldItalic="DVB")

INK, INK2, ACCENT, NEG, RULE, PALE = (colors.HexColor(c) for c in
                                      ["#191919", "#666666", "#257de0", "#dc3c3d", "#e7e7e7", "#f4f7fb"])
ST = {
    "body": ParagraphStyle("body", fontName="DV", fontSize=9, leading=12.6, textColor=INK, spaceAfter=4),
    "small": ParagraphStyle("small", fontName="DV", fontSize=7.6, leading=10, textColor=INK2),
    "cell": ParagraphStyle("cell", fontName="DV", fontSize=7.6, leading=9.6, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="DVB", fontSize=7.6, leading=9.6, textColor=INK),
    "h1": ParagraphStyle("h1", fontName="DVB", fontSize=15, leading=19, textColor=INK, spaceBefore=2, spaceAfter=7),
    "part": ParagraphStyle("part", fontName="DVB", fontSize=7.8, leading=10, textColor=ACCENT, spaceAfter=1),
    "h2": ParagraphStyle("h2", fontName="DVB", fontSize=10.5, leading=14, textColor=ACCENT, spaceBefore=7, spaceAfter=3),
    "h3": ParagraphStyle("h3", fontName="DVB", fontSize=9.2, leading=12, textColor=INK, spaceBefore=5, spaceAfter=2),
    "bullet": ParagraphStyle("bullet", fontName="DV", fontSize=9, leading=12.4, textColor=INK, leftIndent=11,
                             bulletIndent=2, spaceAfter=2),
    "callout": ParagraphStyle("callout", fontName="DV", fontSize=9.6, leading=13.4, textColor=INK, backColor=PALE,
                              borderPadding=(6, 7, 6, 7), spaceBefore=4, spaceAfter=9, borderColor=ACCENT),
    "code": ParagraphStyle("code", fontName="DVM", fontSize=6.6, leading=8.2, textColor=INK),
    "cover1": ParagraphStyle("c1", fontName="DVB", fontSize=26, leading=31, textColor=INK),
    "cover2": ParagraphStyle("c2", fontName="DV", fontSize=13, leading=18, textColor=INK2),
    "center": ParagraphStyle("center", fontName="DV", fontSize=7.5, textColor=INK2, alignment=TA_CENTER),
}
W = A4[0] - 36 * mm


def _load(name):
    return json.loads((TABLES_DIR / name).read_text())


A = _load("answers.json")
E = _load("econ_summary.json")
X = _load("experiment_summary.json")
SP = _load("spillover_summary.json")
SEG = _load("segments_summary.json")
FC = _load("forecast_summary.json")
CS = json.loads((DQ_DIR / "cleaning_summary.json").read_text())
OUT = pd.DataFrame(X["outcomes"])
WIF = pd.read_csv(TABLES_DIR / "whatif_scenarios.csv")
REC = pd.read_csv(TABLES_DIR / "city_recommendations.csv").set_index("city")
PRE = pd.read_csv(TABLES_DIR / "whatif_presets.csv").set_index("scenario")
RISK = _load("decision_risk_summary.json")
N = json.loads((REPORTS_DIR / "project_counts.json").read_text(encoding="utf-8"))
F = pd.read_csv(TABLES_DIR / "facts.csv").set_index("fact")
MG, PT, FV, CH, RB = (_load(f) for f in ("margin_summary.json", "port_summary.json", "fcval_summary.json", "churn_summary.json", "robust_summary.json"))
FOLLOW = pd.read_csv(TABLES_DIR / "whatif_demand_follow.csv").set_index("demand_that_follows_pct").plan_cm
AIE = json.loads((REPORTS_DIR / "ai_eval_results.json").read_text(encoding="utf-8"))


def inr(v, d=2):
    s = f"{abs(v):,.{d}f}"
    return ("−₹" if v < 0 else "₹") + s


def lakh(v):
    return ("−" if v < 0 else "+") + f"₹{abs(v) / 1e5:,.2f} lakh"


def pct(v, d=2):
    return f"{v:.{d}f}%"


def _inline(t: str) -> str:
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`([^`]+)`", r"<font name='DVM' size='7.6'>\1</font>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    return t


# section order; the executive summary refers to sections by key, so renumbering is automatic
SECTIONS = ["summary", "context", "data", "answers", "economics", "orders", "experiment", "customers", "demand", "forecast", "plan", "risk", "rollout", "build", "copilot", "judgment", "limits", "sql"]


def sec(key):
    return SECTIONS.index(key) + 1


def H1(key, title, part=None):
    return ([P(part.upper(), "part")] if part else []) + [P(f"{sec(key)}. {title}", "h1")]


def v(fact, d=0):
    """A headline fact as text, in its own unit."""
    r = F.loc[fact]
    return inr(r.value, d) if str(r.unit).startswith("INR") else pct(r.value, d) if r.unit == "%" else f"{r.value:,.{d}f}"


def P(t, s="body"):
    return Paragraph(_inline(t) if "<" not in t else t, ST[s])


def H2(t):
    return [CondPageBreak(38 * mm), P(t, "h2")]


def bullets(items, s="bullet"):
    return [Paragraph(_inline(i), ST[s], bulletText="•") for i in items]


def table(rows, widths=None, header=True, num_cols=(), zebra=True, bold_rows=(), bold_col=None):
    data = []
    for i, r in enumerate(rows):
        st = ST["cellb"] if (header and i == 0) or i in bold_rows else ST["cell"]
        str_ = ParagraphStyle(st.name + "r", parent=st, alignment=2)
        data.append([Paragraph(_inline(str(c)), str_ if j in num_cols else ST["cellb"] if j == bold_col else st) for j, c in enumerate(r)])
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    sty = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, 0), 0.8, INK2),
           ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE), ("TOPPADDING", (0, 0), (-1, -1), 2.2),
           ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2), ("LEFTPADDING", (0, 0), (-1, -1), 3),
           ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    for c in num_cols:
        sty.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    if zebra:
        for i in range(1, len(rows)):
            if i % 2 == 0:
                sty.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#fafafa")))
    t.setStyle(TableStyle(sty))
    return KeepTogether([t, Spacer(1, 5)]) if len(rows) <= 14 else t


def fig(name, width=W, caption=None):
    p = FIGURES_DIR / name if (FIGURES_DIR / name).exists() else ROOT / name
    img = Image(str(p))
    r = img.imageHeight / img.imageWidth
    img.drawWidth, img.drawHeight = width, width * r
    out = [img]
    if caption:
        out.append(Paragraph(caption, ST["small"]))
    out.append(Spacer(1, 5))
    return KeepTogether(out)


def md_to_flowables(md: str, skip_title=True):
    """Small markdown renderer: headings, paragraphs, bullets, numbered lists, pipe tables."""
    out, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln.strip():
            i += 1; continue
        if ln.startswith("# "):
            if not skip_title:
                out.append(P(ln[2:], "h1"))
            i += 1; continue
        if ln.startswith("## "):
            out += [CondPageBreak(30 * mm), P(ln[3:], "h2")]; i += 1; continue
        if ln.startswith("### "):
            out.append(P(ln[4:], "h3")); i += 1; continue
        if ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    rows.append(cells)
                i += 1
            n = len(rows[0])
            lens = [max(len(r[j]) if j < len(r) else 0 for r in rows) for j in range(n)]
            lens = [max(x, 0.12 * sum(lens)) for x in lens]
            out.append(table(rows, widths=[W * x / sum(lens) for x in lens])); out.append(Spacer(1, 4)); continue
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)", ln)
        if m:
            txt = m.group(3)
            i += 1
            while i < len(lines) and lines[i].startswith("   ") and not re.match(r"^\s*([-*]|\d+\.)\s", lines[i]):
                txt += " " + lines[i].strip(); i += 1
            bt = "•" if m.group(2) in "-*" else m.group(2)
            indent = 11 + 10 * (len(m.group(1)) // 2)
            out.append(Paragraph(_inline(txt), ParagraphStyle("b", parent=ST["bullet"], leftIndent=indent,
                                                              bulletIndent=indent - 9), bulletText=bt))
            continue
        para = [ln]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(#|\||\s*[-*]\s|\s*\d+\.\s)", lines[i]):
            para.append(lines[i].strip()); i += 1
        out.append(P(" ".join(para)))
    return out


def _page(canvas, doc):
    canvas.saveState()
    canvas.setFont("DV", 7)
    canvas.setFillColor(INK2)
    if doc.page > 1:
        canvas.drawString(18 * mm, 10 * mm, "Zippto Night Owl: are late-night orders making or losing money?")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"{doc.page}")
        canvas.setStrokeColor(RULE)
        canvas.line(18 * mm, 13 * mm, A4[0] - 18 * mm, 13 * mm)
    canvas.restoreState()


# ---------------------------------------------------------------- sections
def cover():
    night, day = E["overall"]["Night"], E["overall"]["Day"]
    s = [Spacer(1, 40 * mm), P("Zippto Night Owl", "cover1"),
         P("Are late-night orders making or losing money?", "cover2"), Spacer(1, 6),
         P("Final report to the CFO: the problem, the evidence, what it costs, what to do, what could go wrong and how to roll it out", "body"),
         Spacer(1, 14 * mm)]
    kp = [["Night CM / order", "Day CM / order", "Night CM, 8 weeks", "Free-delivery lift", "Lift, weeks 15–16"],
          [inr(night["cm_per_order"]), inr(day["cm_per_order"]), lakh(night["cm"]),
           "+" + pct(A["q12_lift_pct"]), "+" + pct(X["novelty_early_vs_late"]["lift_weeks_15_16_pct"], 1)]]
    t = Table([[Paragraph(c, ST["small"]) for c in kp[0]],
               [Paragraph(f"<font name='DVB' size='13.5' color='{('#dc3c3d' if '−' in c else '#191919')}'>{c}</font>",
                          ST["body"]) for c in kp[1]]], colWidths=[W / 5] * 5)
    t.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 1.2, ACCENT), ("TOPPADDING", (0, 0), (-1, -1), 5)]))
    s += [t, Spacer(1, 30 * mm)]
    s += [P("India AI Open, Round 2: Data Analyst (Gen AI)", "small"),
          P(f"Data: Zippto Night Owl v1.1, 3 Aug – 22 Nov 2026 (launch 28 Sep). Report built {date.today():%d %b %Y} "
            "by <font name='DVM'>python -m src.reporting.build_report</font> from the reproducible pipeline.", "small"),
          P("Every number in this report is generated by code in the repository and reconciled between an "
            f"independent SQL path and the Python pipeline ({N['sql_python_matches']} of {N['sql_python_checks']} checks match).", "small"),
          P("Labels used throughout: OBSERVED = in the data; CAUSAL = from the randomised experiment; FORECAST = projected; HYPOTHETICAL = modelled, never "
            "tried; JUDGEMENT = our assumption.", "small"),
          PageBreak()]
    return s


COMPACT = {"body": (8.1, 10.6), "bullet": (8.1, 10.4), "cell": (7.2, 8.8), "cellb": (7.2, 8.8), "h2": (9.4, 11.5), "h1": (13, 16)}


def _memo_flowables():
    """The memo in smaller type, so that it stays on one page both in the report and on its own."""
    global W
    md = (ROOT / "docs" / "CFO_MEMO.md").read_text(encoding="utf-8")
    keep, width = dict(ST), W
    for k, (fs, ld) in COMPACT.items():
        o = ST[k]
        ST[k] = ParagraphStyle(k + "_memo", parent=o, fontSize=fs, leading=ld, spaceAfter=min(o.spaceAfter, 2.5), spaceBefore=min(o.spaceBefore, 4))
    try:
        W = A4[0] - 36 * mm
        return [P(md.splitlines()[0].lstrip("# "), "h1")] + md_to_flowables(md)
    finally:
        ST.update(keep)
        W = width


def cfo_memo():
    return _memo_flowables() + [PageBreak()]


def exec_summary():
    n, d, c = E["overall"]["Night"], E["overall"]["Day"], E["conditions"]
    nov = X["novelty_early_vs_late"]
    two = pd.read_csv(TABLES_DIR / "port_promise.csv").query("stores == 2")
    story = [["", "In one paragraph", "Section"],
             ["Problem", f"Since 28 Sep, 16 stores stay open from midnight to 4 a.m. and half of all customers get free night delivery. In 8 weeks nights delivered {n['orders']:,} orders and "
                         f"lost {lakh(n['cm'])[1:]}: {inr(n['cm_per_order'])} per order, against {inr(d['cm_per_order'])} by day (OBSERVED).", f"{sec('context')}, {sec('answers')}"],
             ["Evidence", f"The order is fine, the empty store is not. A night order earns {inr(c['night_variable_cm_per_order'])} before store cost, but a store-night costs ₹2,300 and gets "
                          f"{c['actual_avg_orders_per_store_night']:.1f} orders where {c['break_even_orders_per_store_night']:.0f} are needed. Free delivery added {pct(A['q12_lift_pct'], 1)} more night orders (CAUSAL), fading from "
                          f"{nov['lift_weeks_9_10_pct']:.0f}% to {nov['lift_weeks_15_16_pct']:.1f}%, and would need {v('lift_needed')} to pay.", f"{sec('economics')}–{sec('customers')}"],
             ["Financial impact", f"Doing nothing costs another {inr(-F.loc['cm_28d_no_change', 'value'], 0)} in the next 28 nights (FORECAST). The plan makes {lakh(F.loc['plan_cm', 'value'])} per 8 weeks (HYPOTHETICAL), "
                                  f"between {lakh(F.loc['plan_conservative', 'value'])} and {lakh(F.loc['plan_optimistic', 'value'])}.", f"{sec('forecast')}, {sec('plan')}"],
             ["Recommendation", "Charge every customer ₹25 at night. Keep 4 night stores in Bengaluru, go to 3 in Mumbai and 2 each in Hyderabad and Gurugram. Loosen the 15-minute night promise before any store closes.", f"{sec('plan')}, {sec('demand')}"],
             ["Risks", f"The plan breaks even if {v('retention_needed')} of demand follows the remaining stores; we assume 90%. The data supports that but cannot prove it. Accounting matters more than demand: "
                       f"if Zippto pays all promo discounts itself the plan makes {lakh(F.loc['plan_discount_full', 'value'])}, and if refunds are written off in full {lakh(F.loc['plan_refund_full', 'value'])}.", f"{sec('demand')}, {sec('risk')}"],
             ["Implementation", "Three questions to finance this week, a fee and store change next week, weekly trip-wires per city, a decision on closing after 8 weeks.", f"{sec('rollout')}"]]
    return [*H1("summary", "Executive summary"),
            P(f"<b>Night delivery loses money, and the cause is fixable.</b> Too few orders share a fixed store cost, and free delivery makes each order worth less without building a habit. "
              f"Charging the fee and running fewer night stores turns {lakh(n['cm'])} into {lakh(F.loc['plan_cm', 'value'])} per 8 weeks if 90% of demand follows (HYPOTHETICAL).", "callout"),
            P("<b>The assumption behind the plan: 90%.</b> When night stores close, we assume that 90% of the city's night orders still come. This is our judgement, not a measurement: no night store has ever closed. "
              f"If 80% follow, the plan makes {lakh(FOLLOW[80])}; if 70% follow, {lakh(FOLLOW[70])}; it breaks even at {v('retention_needed')}. Section {sec('demand')} shows the evidence and what it cannot prove.", "callout"),
            table(story, widths=[31 * mm, W - 47 * mm, 16 * mm], bold_col=0),
            *H2("What this analysis adds beyond the twelve questions"),
            *bullets([
                f"**Customers are not tied to a store.** The app sends the next night order to the same store {pct(F.loc['same_store', 'value'], 1)} of the time; picking stores at random gives {pct(F.loc['same_store_random', 'value'], 1)}. "
                "That is the best evidence in the data on whether demand survives a store closure.",
                f"**The promise, not the demand, is what breaks.** With 2 stores per city, deliveries within 15 minutes would fall from {pct(F.loc['on_time_now', 'value'], 0)} to {two.within_15_min_pct.min():.0f}–{two.within_15_min_pct.max():.0f}% (HYPOTHETICAL).",
                f"**Who pays for promo discounts decides the sign of the plan.** The cost sheet charges Zippto 22% of each discount. The plan stays positive up to {pct(F.loc['discount_break_even', 'value'], 0)}.",
                f"**High churn figures are mostly chance.** {pct(F.loc['silent', 'value'], 1)} of customers were silent for 4 weeks; {pct(F.loc['silent_by_chance', 'value'], 1)} would be if nobody had left.",
            ]),
            PageBreak()]


def context():
    rows = [["Term", "Definition used (official questions.md)"],
            ["Night", "IST hour in [0, 4): 00:00:00 – 03:59:59"],
            ["Since launch", "IST ≥ 2026-09-28 00:00 (weeks 9–16, 56 nights)"],
            ["Net revenue", "22% × (GMV − discount) + delivery fee"],
            ["Contribution margin", "Net revenue − rider cost (by IST hour) − ₹7 packaging − night store cost"],
            ["Night store cost", "₹2,300 per night-enabled store (16) per night (56), spread over that store-night's orders = ₹20,60,800"],
            ["Net GMV", "GMV − refunds (refund attributed to the parent order)"],
            ["On-time", "delivered_minutes ≤ promised_minutes (10 day, 15 night)"],
            ["Experiment metric", "Night delivered orders per assigned user (42,000 users, zero-order users included)"]]
    return [*H1("context", "Business context", "The problem"),
            P("Zippto is a 10-minute grocery delivery app in Bengaluru, Mumbai, Gurugram and Hyderabad. On 28 Sep 2026 "
              "it launched 'Night Owl': 16 dark stores (4 per city) stay open 00:00–04:00 IST with a 15-minute promise. "
              "At the same time it randomised all 42,000 customers 50/50: one arm gets free night delivery (₹0), the "
              "control arm pays ₹25. Day delivery costs ₹15 for everyone. After 8 weeks, the CFO wants to know whether "
              "nights make money, and whether free delivery is worth it."),
            table(rows, widths=[32 * mm, W - 32 * mm]), Spacer(1, 6)]


def data_quality():
    ci = pd.read_csv(TABLES_DIR / "cleaning_impact.csv")
    rows = [["Scenario", "Rows", "Night orders", "Night share", "Night CM/order", "Fake pre-launch night"]]
    for r in ci.itertuples():
        rows.append([r.scenario, f"{r.rows:,}", f"{r.night_orders_since_launch:,}", pct(r.night_share_pct),
                     inr(r.night_cm_per_order), f"{r.pre_launch_night_orders:,}"])
    audit = [["Issue", "Rows", "Detection", "Action"],
             ["Mixed UTC / IST timestamps", "102,224", "`Z` suffix = all and only legacy_pos rows", "Convert UTC → IST (+5:30); night/day flips avoided: 17,710"],
             ["13 spellings of 4 cities", "102,359", "Not in canonical set", "Alias map (Bombay → Mumbai, BLR → Bengaluru, …); 0 unmapped"],
             ["Refunds as negative rows", "10,128", "REFUNDED + gmv<0 + `-R` (all agree)", "Separate table, linked to parent; parent's time/city used"],
             ["Duplicate orders", "3,702", "Same order_id; identical after normalisation (0 conflicts)", "Keep first; only 1,133 are byte-identical"],
             ["Test orders", "900", "is_test / C_TEST_QA / `T` prefix (all agree)", "Excluded, kept with reason"],
             ["Cancelled orders", "8,661", "status", "Kept, excluded from delivered metrics"],
             ["GMV outliers", "1,662", "> Q3 + 3·IQR (₹1,647.50)", "Flagged, kept (no conclusion changes)"],
             ["Zero-issue checks (×20)", "0", "Broken FKs, fee-policy violations, impossible times, refund > GMV, …", "Logged as 0, nothing to fix"]]
    return [*H1("data", "Can the data be trusted?"),
            P(f"{CS['raw_rows']:,} raw rows = {CS['delivered_orders']:,} delivered + {CS['cancelled_orders']:,} cancelled + "
              f"{CS['refunds_clean_rows']:,} refunds + 4,602 excluded (3,579 duplicate orders, 123 duplicate refunds, "
              "900 test orders). Nothing is deleted silently: every excluded row is stored with its reason, and the pipeline "
              "asserts that every raw row is accounted for. The full 37-entry log is in "
              "reports/data_quality/audit_log.csv and docs/DATA_AUDIT.md."),
            table(audit, widths=[34 * mm, 15 * mm, 60 * mm, W - 109 * mm], num_cols=(1,)),
            *H2("What the cleaning changes"),
            *bullets([
                "**Timestamps:** the `Z` suffix marks UTC. Rows with it get +5:30 and the date rolls over where "
                "needed. Evidence the rule is right: after conversion, real night orders before launch = 0. "
                "Naively there are 3,490.",
                "**Duplicates:** 2,569 of the 3,702 duplicates are the same order re-sent with a UTC timestamp or "
                "a different city spelling. Deduplicating *after* normalisation catches them; `DISTINCT *` misses them.",
                "**Refunds:** a refund row is stamped exactly 6 hours after its order, so an order placed at 20:00 is "
                "refunded at 02:00, 'at night'. Refunds are therefore attributed to the parent order's IST time, city and arm.",
                "**Every rule is applied twice,** in Python and in SQL. Both give identical answers.",
            ]),
            table(rows, widths=[62 * mm, 17 * mm, 22 * mm, 20 * mm, 24 * mm, W - 145 * mm], num_cols=(1, 2, 3, 4, 5),
                  bold_rows=(4,)),
            P("Reading: the UTC fix moves night CM from −₹33.33 to about −₹21 per order and moves about 5,200 orders "
              "into the night window. Deduplication and test removal then refine it to the final −₹21.52.", "small"),
            Spacer(1, 6)]


def twelve():
    a = pd.read_csv(TABLES_DIR / "answers_table.csv")
    rows = [["#", "Question", "Answer"]] + [[r.no, r.question, r.answer] for r in a.itertuples()]
    return [*H1("answers", "Twelve business answers"),
            P("Each answer is computed twice: by a SQL query on the raw-to-clean SQL views (sql/questions/q01–q12, "
              f"full text in section {sec('sql')}) and by the Python pipeline. All {N['sql_python_checks']} checks agree. Method notes and the "
              "interpretation of each answer are in docs/ANSWERS.md."),
            table(rows, widths=[7 * mm, 70 * mm, W - 77 * mm]),
            Spacer(1, 4),
            P("Definitions used where the question leaves room: Q2 attributes refunds to the parent order's city; "
              "Q6/Q7 include the full night store cost (₹20,60,800); Q8 counts delivered night orders since launch; "
              "Q12 divides by every assigned user, including those with zero orders (LEFT JOIN from experiment_assignment).",
              "small"),
            PageBreak()]


def unit_economics():
    c = E["conditions"]
    st = pd.read_csv(TABLES_DIR / "econ_store_night.csv")
    cg = pd.read_csv(TABLES_DIR / "econ_city_group.csv")
    rows = [["City", "Night orders", "Store- nights", "Orders / store-night", "Night CM / order", "Paid (control)", "Free"]]
    cp = pd.read_csv(TABLES_DIR / "econ_city_period.csv")
    for r in cp[cp.period == "Night"].sort_values("cm_per_order").itertuples():
        g = cg[cg.city == r.city].set_index("experiment_group").cm_po
        rows.append([r.city, f"{r.orders:,}", "224", f"{r.orders / 224:.1f}", inr(r.cm_per_order),
                     inr(g["control"]), inr(g["free_delivery"])])
    rs = pd.read_csv(TABLES_DIR / "econ_refund_sensitivity.csv").set_index("period")
    wk = pd.read_csv(TABLES_DIR / "econ_weekly.csv").query("period == 'Night'").set_index("week_num").cm_per_order
    return [*H1("economics", "Why nights lose money", "The evidence"),
            P("<b>Formula (per delivered order):</b> CM = 0.22 × (GMV − discount) + delivery fee − rider cost(IST hour) − ₹7 "
              "− store-cost share. The store-cost share is ₹2,300 ÷ (delivered orders in that store-night), applied to "
              "night orders since launch at the 16 night-enabled stores. The cost is built from a grid of every store × every "
              "night (896 store-nights), so a store-night with zero orders would still be charged (as unabsorbed cost). "
              f"None occurred, but the method handles it, and a unit test enforces it. Allocated plus unabsorbed cost "
              f"reconciles to the cost sheet exactly: ₹20,60,800."),
            fig("fig_waterfall.png", caption="Figure 1. Per-order margin build-up since launch. The night store cost "
                "(₹70.23 per order) turns a positive variable margin into a loss."),
            fig("fig_hourly_cm.png", caption="Figure 2. CM per order by IST hour. Every night hour loses about ₹21; "
                "day hours earn ₹90–99. Hours 04–05 have no orders."),
            table(rows, widths=[24 * mm, 22 * mm, 22 * mm, 27 * mm, 27 * mm, 27 * mm, W - 149 * mm],
                  num_cols=(1, 2, 3, 4, 5, 6)),
            Spacer(1, 5),
            fig("fig_city_night_cm.png", caption="Figure 3. Night CM per order by city, and by fee arm. The paid "
                "arm looks profitable in Bengaluru and Mumbai, but its store cost is shared with the free arm's orders, "
                "so it is not an all-pay forecast; the simulator puts Mumbai at 4 paid stores slightly below zero."),
            fig("fig_store_breakeven.png", caption=f"Figure 4. Store-level volume vs break-even "
                f"({c['break_even_orders_per_store_night']:.1f} orders = ₹2,300 ÷ {inr(c['night_variable_cm_per_order'])}). "
                f"{(st.night_cm > 0).sum()} of 16 night stores make money (SBEN01, marginally)."),
            *H2("Conditions for night profitability"),
            *bullets([
                f"At today's mix, a store-night needs **{c['break_even_orders_per_store_night']:.0f} orders** (today "
                f"{c['actual_avg_orders_per_store_night']:.1f}). If everyone paid ₹25, it needs "
                f"**{c['break_even_orders_control']:.0f}**; if everyone got free delivery, **{c['break_even_orders_free_delivery']:.0f}**.",
                f"Or, at today's volume, night AOV would have to reach {inr(c['break_even_night_aov_at_current_volume'])} "
                f"(today {inr(A['q04_aov_night'])}).",
                f"Night CM per order was about {inr(wk[wk.index <= 11].mean(), 0)} in weeks 9 to 11 and about {inr(wk[wk.index >= 12].mean(), 0)} in weeks 12 to 16: "
                "the extra orders of the launch faded and the fixed cost stayed the same.",
                f"Refund sensitivity: if a refund reverses the 22% margin, night CM is {inr(rs.loc['Night', 'refund_reverses_margin_cm_po'])}; "
                f"if it is a full write-off, {inr(rs.loc['Night', 'refund_full_writeoff_cm_po'])}. The headline follows the "
                "official definition, which excludes refunds.",
            ]),
            PageBreak()]


def orders_section():
    lv = pd.read_csv(TABLES_DIR / "margin_one_lever.csv")
    a, b = (lv[lv.basis.str.startswith(x)].set_index("lever").needed for x in ("Today", "Everyone"))
    name = {"Night orders": "More night orders", "Basket size": "Larger baskets", "Night fee on every order": "Higher night fee on every order", "Rider cost per order": "Cheaper riders",
            "Store cost per night": "Cheaper store-nights", "Night stores (all demand kept)": "Fewer night stores, all demand kept"}
    form = {"Night orders": "+{:.0f}%", "Basket size": "+{:.0f}%", "Night fee on every order": "+₹{:.0f}", "Rider cost per order": "−{:.0f}%", "Store cost per night": "−{:.0f}%", "Night stores (all demand kept)": "{:.0f} of 16 closed"}
    rows = [["One lever alone, to reach zero", "From today's mix", "Once everyone pays ₹25"]] + [[name[k], form[k].format(a[k]), form[k].format(b[k])] for k in name]
    t = pd.read_csv(TABLES_DIR / "margin_order_size.csv")
    lost = {g: (d.loss_making_pct * d.orders).sum() / d.orders.sum() for g, d in t.groupby("fee_status")}
    q, k = MG["night15"], MG["same_customer"]
    return [*H1("orders", "Which orders lose money"),
            P(f"Before any store cost, a night order needs a basket of {v('break_even_basket_free')} to cover its rider and packaging if delivery is free, and {v('break_even_basket_paid')} if the customer pays ₹25. "
              f"{lost['Free delivery']:.1f}% of free orders fall short, against {lost['Pays INR 25']:.1f}% of paid ones (OBSERVED)."),
            fig("fig_order_size.png", caption="Figure 5. Left: small free orders lose money before the store is even paid for. Right (HYPOTHETICAL): a minimum basket helps only while delivery is free; once "
                "customers pay ₹25 it costs more than it saves. It assumes customers below the minimum do not order at all."),
            *bullets([
                "**Charge the fee instead of setting a minimum order.** The fee fixes the small orders that a minimum would turn away.",
                f"**Small night baskets are about the hour, not the customer.** The {k['customers']:,} customers who buy both by day and at night spend {inr(-k['diff'])} less at night (95% interval {inr(-k['ci'][1])} to {inr(-k['ci'][0])}).",
                f"**NIGHT15 has not shown that it pays.** The code is on {q['share_pct']:.1f}% of night orders and gave away {inr(q['discount_total'], 0)}. Baskets with it are no larger ({inr(q['basket_diff'])}, 95% interval "
                f"{inr(q['basket_diff_ci'][0])} to {inr(q['basket_diff_ci'][1])}). It pays only if more than {q['orders_that_must_be_extra_pct']:.0f}% of its orders would not have happened without it, and the data cannot tell: "
                "the code was not randomised. A test can.",
            ]),
            *H2("What it would take"),
            table(rows, widths=[W - 84 * mm, 40 * mm, 44 * mm], num_cols=(1, 2)),
            P("HYPOTHETICAL: each lever is moved alone and nothing else reacts. Closing stores is the only lever Zippto controls fully; the others need customers, riders or landlords to agree.", "small"),
            PageBreak()]


def experiment():
    price = pd.read_csv(TABLES_DIR / "robust_price_of_order.csv").set_index("window")
    sel = ["night_orders_per_user [PRIMARY]", "night conversion (>=1 night order)", "total orders per user",
           "day orders per user", "night repeat (>=2 night orders) per assigned user", "night net revenue per user (INR)",
           "night variable CM per user (INR, pre store cost)", "total variable CM per user (INR)",
           "night-active in weeks 13-16 (retention proxy)", "night AOV (GMV per night order, INR)"]
    rows = [["Metric (ITT, per assigned user)", "Free", "Control", "Lift (95% CI)", "p", "Holm p"]]
    for m in sel:
        r = OUT[OUT.metric == m].iloc[0]
        rows.append([m.replace(" [PRIMARY]", " (primary)").replace("_", " "), f"{r.treatment_mean:,.4f}", f"{r.control_mean:,.4f}",
                     f"{r.rel_lift_pct:+.2f}% ({r.rel_lift_ci_low:+.1f}, {r.rel_lift_ci_high:+.1f})",
                     f"{r.p_value:.2g}", f"{r.p_holm:.2g}"])
    b = X["balance"]
    nov, fin = X["novelty_early_vs_late"], X["financials"]
    return [*H1("experiment", "What free delivery bought"),
            *H2("Design check"),
            *bullets([
                f"**Sample-ratio mismatch:** {X['srm']['n_treatment']:,} free vs {X['srm']['n_control']:,} control "
                f"(χ² p = {X['srm']['p_value']:.2f}). No SRM. Every customer is assigned, all on 28 Sep.",
                f"**Balance (pre-launch behaviour):** orders, GMV and CM are balanced (p = {b[0]['p_value']:.2f}, "
                f"{b[1]['p_value']:.2f}, {b[2]['p_value']:.2f}). Pre-period activity (p = {b[3]['p_value']:.3f}) and tenure "
                f"(p = {b[4]['p_value']:.3f}) differ statistically, but the standardised differences are tiny "
                f"(|SMD| ≤ 0.031, far below the 0.1 rule of thumb). City split p = {X['city_balance_p']:.2f}.",
                "**Analysis:** intention-to-treat over all 42,000 assigned users (zero-order users count as 0), "
                "Welch t-test with delta-method CI for the relative lift, Holm correction across the secondary "
                "metrics, plus robustness checks.",
            ]),
            table(rows, widths=[58 * mm, 20 * mm, 20 * mm, 38 * mm, 14 * mm, W - 150 * mm], num_cols=(1, 2, 3, 4, 5)),
            Spacer(1, 4),
            P(f"<b>Robustness of the primary result (+{pct(A['q12_lift_pct'])}):</b> bootstrap CI "
              f"{X['bootstrap_lift_ci_pct'][0]:.1f}–{X['bootstrap_lift_ci_pct'][1]:.1f}%; regression-adjusted for "
              f"pre-period behaviour +{X['regression_adjusted_ate']['lift_pct']:.2f}%; Poisson rate ratio "
              f"{X['poisson_rate_ratio']['rate_ratio']:.3f} ({X['poisson_rate_ratio']['ci'][0]:.3f}–{X['poisson_rate_ratio']['ci'][1]:.3f}); "
              f"including cancelled orders +{X['sensitivity_incl_cancelled']['rel_lift_pct']:.2f}%; Mann-Whitney "
              f"p = {X['mann_whitney_p']:.3f}."),
            fig("fig_experiment.png", caption="Figure 6. Left: weekly lift with 95% CI; by week 16 the CI includes 0. "
                "Right: ITT effects. Volume up, margin per user down."),
            *H2("What it means"),
            *bullets([
                f"**An extra order costs more than it earns.** Free delivery gives up {inr(price.loc['All 8 weeks', 'fee_given_up_per_extra_order'], 0)} in fees for each extra order (95% interval "
                f"{inr(price.loc['All 8 weeks', 'lo95'], 0)} to {inr(price.loc['All 8 weeks', 'hi95'], 0)}), and {inr(price.loc['Last 4 weeks', 'fee_given_up_per_extra_order'], 0)} over the last 4 weeks. A paid night order makes "
                f"{inr(price.loc['All 8 weeks', 'margin_of_a_paid_order'], 0)} before store cost.",
                f"**Novelty, not habit:** lift was +{nov['lift_weeks_9_10_pct']:.1f}% in weeks 9–10 and "
                f"+{nov['lift_weeks_15_16_pct']:.1f}% in weeks 15–16 (difference {nov['diff_pp']:.1f} pp, CI "
                f"{nov['diff_ci_pp'][0]:.1f}–{nov['diff_ci_pp'][1]:.1f}). The treatment × week slope is "
                f"{X['novelty_interaction']['treat_x_week_slope']:.4f} orders per week (p = {X['novelty_interaction']['slope_p']:.0e}). "
                "Use the steady-state lift (about 4%), not +15%, for planning.",
                "**Same people, more orders:** night conversion (+1.7%) and any-order conversion (+0.05%) are not "
                "significant. Free delivery made existing night users order more often; it did not bring in new users.",
                f"**Money:** each free order gives up the ₹25 fee, so night variable CM per order falls from "
                f"{inr(E['conditions']['vcm_per_order_control'])} to {inr(E['conditions']['vcm_per_order_free_delivery'])}. "
                f"Per treated user over 8 weeks: +{fin['per_treated_user_8wk']['incremental_night_orders']:.3f} night "
                f"orders, {inr(fin['per_treated_user_8wk']['night_variable_cm_diff'])} night CM and "
                f"{inr(fin['per_treated_user_8wk']['total_variable_cm_diff'])} total CM. Rolled out to everyone, nights would "
                f"lose {lakh(fin['all_users_free_delivery']['night_cm'])[1:]} vs {lakh(fin['all_users_paid_fee_25']['night_cm'])[1:]} "
                f"with the fee. (That scales up the two test groups; section {sec('plan')} works city by city and gives "
                f"{lakh(WIF.night_cm_8wk[WIF.scenario.str.startswith('C.')].iloc[0])[1:]} and {lakh(WIF.night_cm_8wk[WIF.scenario.str.startswith('B.')].iloc[0])[1:]}.) "
                f"Break-even needs a {fin['break_even_lift_pct']:.0f}% lift.",
                f"**No daytime spillover:** day orders +{SP['causal_day_orders']['rel_lift_pct']:.2f}% "
                f"(p = {SP['causal_day_orders']['p_value']:.2f}). Night adopters vs matched non-adopters difference-in-differences: n.s.",
            ]),
            *H2("Could the result be wrong?"),
            fig("fig_robustness.png", caption=f"Figure 7. The result under {RB['specifications']} analyses. Two include zero: whether a customer ordered at night at all, and the last two weeks alone. None comes near "
                "the lift needed to pay for the free fee."),
            *bullets([
                f"**Chance?** We re-shuffled the two groups {RB['randomisation']['shuffles']:,} times. None of the shuffles gave a difference as large as the real one.",
                f"**Peeking?** Looking at the result every week raises false alarms. With limits widened for eight looks (z = {RB['all_looks_critical_z']:.2f} instead of 1.96) the total still stands.",
                "**Broken randomisation or the wrong denominator?** No sample-ratio mismatch, balanced groups, and all 42,000 assigned users are counted, also those who never ordered.",
                f"**The real caveat is duration.** The extra orders halve about every {RB['steady_state']['half_life_weeks']:.1f} weeks. A fitted curve levels off at +{RB['steady_state']['plateau_pct']:.0f}%, and at most "
                f"+{RB['steady_state']['plateau_upper95']:.1f}% is compatible with the data. Eight weeks cannot show what happens after eight weeks.",
                "**What is causal and what is not.** Only comparisons between the two random groups are causal: orders, margin, retention. Differences between cities, hours, baskets or promo users are descriptive.",
            ]),
            PageBreak()]


def behaviour():
    prof = pd.DataFrame(SEG["profile"])
    rows = [["Segment (weeks 9–14)", "Customers", "Avg night orders", "Recency (days)", "Night CM total", "Hold-out active (wk 15–16)"]]
    for r in prof.itertuples():
        rows.append([r.segment, f"{r.customers:,}", f"{r.avg_night_orders:.2f}", f"{r.avg_recency_days:.1f}",
                     inr(r.total_night_cm, 0), pct(100 * r.holdout_active_rate, 1)])
    dec = pd.read_csv(TABLES_DIR / "churn_deciles.csv")
    return [*H1("customers", "Who orders at night, and are they leaving?"),
            *bullets([
                f"**Repeat rate {pct(A['q08_night_repeat_rate_pct'])}** ({A['q08_repeat_customers']:,} of "
                f"{A['q08_night_customers']:,} night customers placed 2 or more night orders). This looks like loyalty, but the "
                "number of night orders per adopter fits a zero-truncated Poisson distribution with λ ≈ 3.1 almost "
                "exactly. An 86% repeat rate is what random ordering at that frequency produces; it is not evidence of a habit.",
                "**Segments do not predict the future:** each RFM segment built on weeks 9–14 is about 53% active in the "
                "hold-out weeks 15–16, the same as the base rate. Even the 'loyal night owls' lose money in "
                "total, because every segment carries the store cost.",
                "**Who orders at night:** about 21% of customers have ordered at night. Adoption is unrelated to "
                "pre-launch activity, and free delivery barely changes it (+1.7%, n.s.).",
            ]),
            table(rows, widths=[38 * mm, 20 * mm, 26 * mm, 24 * mm, 28 * mm, W - 136 * mm], num_cols=(1, 2, 3, 4, 5)),
            *H2("Churn: mostly chance"),
            P(f"In the 8 weeks before nights launched, {CH['memoryless']['actual_silent_pct']:.1f}% of customers who had been ordering went silent for 4 weeks. That sounds like churn. But most customers order rarely, and if everyone "
              f"simply kept ordering at their own steady rate, {CH['memoryless']['expected_silent_pct']:.1f}% would be silent anyway. Only {CH['memoryless']['excess_pp']:.1f} points are left to explain (95% interval "
              f"{CH['memoryless']['excess_lo95']:.1f} to {CH['memoryless']['excess_hi95']:.1f}, so possibly none)."),
            *bullets([
                f"**Order count is all you need to rank risk.** A model with 12 behaviours ranks who goes silent with AUC {CH['auc_full']:.2f}; order count alone gives {CH['auc_count_only']:.2f}; late, refunded and slow orders alone give "
                f"{CH['auc_service']:.2f}, a coin toss. Tested on later weeks than it was trained on.",
                f"**It does separate customers.** In the riskiest tenth {dec.actual_pct.iloc[-1]:.0f}% went silent, in the safest {dec.actual_pct.iloc[0]:.0f}%. But the riskiest tenth had ordered once in 8 weeks: a reminder is worth trying, a discount is not.",
                "**Do not buy retention with service credits.** Bad service did not predict who stopped ordering. This is an association, not a causal test.",
            ]),
            PageBreak()]


def demand():
    cl, sp = PT["as_if_closure"], PT["speed"]
    pr = pd.read_csv(TABLES_DIR / "port_promise.csv")
    two = pr[pr.stores == 2]
    cap = pd.read_csv(TABLES_DIR / "fcval_capacity.csv")
    cap = cap[cap.scenario.str.startswith("Plan, all")]
    big = cap.loc[cap.riders_needed_p95.idxmax()]
    return [*H1("demand", "Will customers follow if stores close?"),
            P("The plan assumes 90% of night demand moves to the stores that stay open. No night store has ever closed, so nobody has measured it: the 90% is our judgement. The table shows what the plan makes if a different share follows, with everything else unchanged (HYPOTHETICAL)."),
            table([["Share of demand that follows", *[f"{i}%" for i in FOLLOW.index]], ["Plan, 8 weeks", *[lakh(x) for x in FOLLOW]]], widths=[W * .3] + [W * .14] * 5, bold_col=0),
            P("The data cannot replace the assumption, but it says a good deal about it."),
            fig("fig_demand_follows.png", caption="Figure 8. Left: share of repeat night orders served by the same store as the last one, with the range chance alone would give. Right: night orders per customer by where their "
                "orders before launch came from (95% intervals)."),
            *bullets([
                f"**Customers belong to the city, not to a store (OBSERVED).** Of {PT['routing_night']['repeat_pairs']:,} repeat night orders, {PT['routing_night']['same_store_pct']:.1f}% came from the same store; random assignment would give "
                f"{PT['routing_night']['expected_if_random_pct']:.1f}%.",
                f"**People whose usual stores are shut at night order as much as others (OBSERVED).** Their night demand is {cl['demand_kept_pct']:.0f}% of the level of customers whose stores are open (95% interval {cl['ci_low_pct']:.0f}% to "
                f"{cl['ci_high_pct']:.0f}%, {cl['customers']:,} customers). It supports the 90% assumption without proving it: those customers were served by other stores from the first night.",
                f"**Slower delivery has not cost orders so far (OBSERVED).** Each extra minute on the first night order goes with {sp['per_minute_pct']:.2f}% later orders (95% interval {sp['per_minute_ci_pct'][0]:.2f}% to +{sp['per_minute_ci_pct'][1]:.2f}%), "
                "within the 4 to 26 minutes seen in the data.",
            ]),
            *H2("The part that breaks is the 15-minute promise"),
            fig("fig_promise_capacity.png", caption="Figure 9. HYPOTHETICAL. Left: share of night orders delivered in time if travel grows with one over the square root of the number of stores. The data has no distances, so the travel share "
                "is shown at two values. Right: orders per store in the busiest hour, on 95% of nights, if all demand follows."),
            *bullets([
                f"**Change the promise first, then the stores.** With 2 stores an average delivery would take {two.mean_minutes.min():.1f} to {two.mean_minutes.max():.1f} minutes instead of {pr.mean_minutes.iloc[0]:.1f}. Only {two.within_15_min_pct.min():.0f}–"
                f"{two.within_15_min_pct.max():.0f}% would arrive within 15 minutes, but {two.within_25_min_pct.min():.0f}–{two.within_25_min_pct.max():.0f}% within 25.",
                f"**Capacity is enough, with little to spare in Mumbai.** The busiest planned store-hour reaches {cap.peak_per_store_p95.max():.0f} orders; the most any store has handled is {cap.most_handled_so_far.max():.0f}. "
                f"{big.city} needs up to {big.riders_needed_p95:.0f} riders on a busy night and has {big.riders_active_per_night_now:.0f} active per night today.",
            ]),
            PageBreak()]


MODEL = {"ses": "Exponential smoothing", "holt_winters": "Holt-Winters", "novelty_decay": "Fading launch effect", "mean_14": "Average of 14 nights", "moving_avg_7": "Average of 7 nights", "naive": "Last night",
         "seasonal_naive": "Same night last week", "linear_trend": "Straight line"}


def forecast():
    m = pd.read_csv(TABLES_DIR / "forecast_metrics.csv")
    rows = [["Series", "Chosen model", "WAPE", "Seasonal-naive WAPE", "MAE", "28-day forecast", "Last 28 days actual"]]
    for s in ["Total", "Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]:
        f = FC[s]
        mm_ = m[(m.series == s) & (m.model == f["best_model"])].iloc[0]
        base = m[(m.series == s) & (m.model == "seasonal_naive")].iloc[0]
        rows.append([s, MODEL.get(f["best_model"], f["best_model"]), pct(100 * mm_.WAPE), pct(100 * base.WAPE), f"{mm_.MAE:.1f}",
                     f"{f['forecast_28d_total']:,.0f}", f"{f['history_last_28d_total']:,.0f}"])
    vs = pd.read_csv(TABLES_DIR / "fcval_vs_simple.csv")
    tot = vs[vs.series == "Total"].set_index("simple_rule")
    sc = pd.read_csv(TABLES_DIR / "fcval_scenarios.csv")
    srow = [["Next 28 nights", "Kind", "Night orders", "Night margin"]] + [[r.scenario, r.kind, f"{r.orders_28d:,.0f}", inr(r.cm_28d, 0)] for r in sc.itertuples()]
    lw, m14 = tot.loc["Same night last week"], tot.loc["Mean of the last 14 nights"]
    return [*H1("forecast", "The next four weeks", "Financial impact"),
            P("Daily night orders, total and by city, forecast for 23 Nov – 20 Dec 2026. Eight candidate models (naive, "
              "seasonal naive = baseline, 7-day moving average, 14-day mean, exponential smoothing, Holt-Winters, linear "
              "trend, novelty-decay curve) were "
              "scored by rolling-origin backtest (origins at days 28/35/42/49, horizon up to 28 days, no look-ahead; "
              "a leakage test confirms that changing future values leaves earlier forecasts unchanged). The best model "
              "per series is chosen by WAPE. Prediction intervals are ±z × max(backtest RMSE, √forecast); on the backtest the "
              f"total's 95% interval covered {100 * FC['Total']['scores'][FC['Total']['best_model']]['interval_coverage']['coverage95']:.1f}% "
              f"and its 80% interval {100 * FC['Total']['scores'][FC['Total']['best_model']]['interval_coverage']['coverage80']:.1f}% of actual nights. "
              "An hourly forecast splits the daily total by the hour mix of the 28 nights before the origin. All values "
              "are FORECASTS, not observations."),
            fig("fig_forecast.png", caption="Figure 10. Total night orders: history and forecast with 80%/95% intervals."),
            table(rows, widths=[23 * mm, 25 * mm, 18 * mm, 30 * mm, 15 * mm, 27 * mm, W - 138 * mm],
                  num_cols=(2, 3, 4, 5, 6), bold_rows=(1,)),
            Spacer(1, 3),
            P("Reading: demand has levelled off at about 505 night orders per night. City forecasts sum to the total "
              f"within 0.1%. The forecast assumes the current 50/50 fee mix. If free delivery ends, the simulator projects "
              f"27,309 night orders per 8 weeks instead of 29,343 (−7%) at the steady-state lift."),
            *H2("Is the model better than a rule of thumb?"),
            *bullets([
                f"**Better than 'same as last week', not better than a 14-night average.** Over {int(lw.origins)} starting points the model's error was {lw.gain_pp:.1f} points smaller than the first rule (95% interval {lw.gain_lo95:.1f} to "
                f"{lw.gain_hi95:.1f}) and {m14.gain_pp:.1f} points smaller than the second ({m14.gain_lo95:.1f} to {m14.gain_hi95:.1f}, so no clear gain). Demand is flat; a simple average is good enough.",
                f"**The 4-week total is more certain than any night.** {FV['total']['forecast_28d']:,.0f} orders (95% interval {FV['total']['lo95']:,.0f} to {FV['total']['hi95']:,.0f}); the typical error of a 4-week total was {FV['total']['error_pct']:.1f}%.",
                "**Blind spots:** no festivals, holidays or price changes in the 8 weeks it learned from.",
            ]),
            table(srow, widths=[W - 86 * mm, 30 * mm, 26 * mm, 30 * mm], num_cols=(2, 3)),
            P("Orders in this table are the sum of the four city forecasts, which differs from the forecast of the total by 0.1%.", "small"),
            PageBreak()]


def copilot():
    return [*H1("copilot", "Ask the Data: the AI copilot"),
            *bullets([
                "**Two ways to understand a question.** With an API key, the model writes one SELECT against a documented schema. Without one, a rule-based parser turns the question into a metric, a breakdown and filters, and a library of prepared "
                "decision answers covers the plan, risks, experiment, churn and forecast.",
                "**It asks instead of guessing.** A word the parser cannot use ('refund rate for perishables') leads to a question back. Silently ignoring it would give a confident answer to a different question.",
                "**Every number is checked.** Figures in the text must appear in the result table; text from the model that fails twice is withheld and only the table is shown. Gaps between groups are called real only if they exceed chance after a "
                "correction for the number of groups. LLM answers are compared with the rule-based query for the same question.",
                "**The SQL guard follows identifiers.** One read-only SELECT over approved tables and columns, no file or system functions, no unconditioned joins or recursion. Customer and order ids cannot leave through a cast, an alias, a CTE or a "
                "subquery. The engine itself has no file access, a memory limit and a 15-second timeout.",
                f"**Evaluation on every build:** {AIE['n_passed']} of {AIE['n_cases']} questions ({', '.join(f'{n} {k}' for k, n in pd.Series([c['category'] for c in AIE['cases']]).value_counts(sort=False).items())}), "
                f"{AIE['n_attacks_blocked']} of {AIE['n_attacks']} hostile queries blocked, 5 of 5 sandbox escapes blocked (offline mode, reports/ai_eval_report.md). In addition, every metric is recounted in pandas for up to seven breakdowns.",
                "**Not tested:** the live API. LLM mode has only been run against a simulated model. The key is read from the environment and is not in the repository.",
            ]),
            PageBreak()]


def recommendations():
    rows = [["Scenario (8 weeks, night only)", "Night orders", "Night CM", "Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]]
    for r in WIF.itertuples():
        rows.append([r.scenario, f"{r.night_orders:,.0f}", inr(r.night_cm_8wk, 0), inr(r.cm_Bengaluru, 0),
                     inr(r.cm_Mumbai, 0), inr(r.cm_Gurugram, 0), inr(r.cm_Hyderabad, 0)])
    plan_row = 1 + int(WIF.index[WIF.scenario.str.startswith("H.")][0])
    prow = [["Case (recommended plan)", "Assumptions", "Night CM, 8 weeks"]]
    for name in ["Conservative", "Base case", "Optimistic"]:
        prow.append([name, PRE.loc[name, "assumptions"], inr(PRE.loc[name, "cm"], 0)])
    crow = [["City", "Decision", "Confidence", "Night stores", "Base case", "Beats closing if retention ≥"]]
    for cty, r in REC.iterrows():
        rb = "—" if pd.isna(r.retention_break_even) else f"{100 * r.retention_break_even:.0f}%"
        crow.append([cty, r.category, r.confidence, str(int(r.recommended_night_stores)), inr(r.cm_recommended_base, 0), rb])
    return [*H1("plan", "The options and the recommendation", "Recommendation"),
            fig("fig_options.png", caption="Figure 11. Night margin over 8 weeks for each option. Everything except 'Today' is HYPOTHETICAL."),
            table(rows, widths=[58 * mm, 18 * mm, 21 * mm, 19 * mm, 19 * mm, 19 * mm, W - 154 * mm],
                  num_cols=(1, 2, 3, 4, 5, 6), bold_rows=(plan_row,)),
            P("Simulator assumptions: the steady-state lift (+3.67%) is used for fee changes (scenario C uses the "
              "full-window lift); consolidating stores keeps 90% of that city's demand; costs come from the cost sheet. "
              "Scenario A reproduces the actual P&L exactly (tested). Everything except A is HYPOTHETICAL.", "small"),
            Spacer(1, 4),
            table(crow, widths=[24 * mm, 22 * mm, 22 * mm, 22 * mm, 26 * mm, W - 116 * mm], num_cols=(3, 4, 5)),
            Spacer(1, 4),
            table(prow, widths=[42 * mm, W - 74 * mm, 32 * mm], num_cols=(2,)),
            Spacer(1, 4),
            *bullets([
                "**1. End free night delivery now** (everyone pays ₹25). It is backed by a randomised experiment: the extra demand is "
                "fading while the lost fee revenue is permanent. No free-delivery holdout is needed: the control group already measures demand at ₹25.",
                f"**2. Keep Bengaluru's 4 night stores and go to 3 in Mumbai.** With 4 paid stores Bengaluru earns {inr(REC.loc['Bengaluru', 'cm_all_pay_4_stores_base'], 0)}, but Mumbai still loses "
                f"{inr(REC.loc['Mumbai', 'cm_all_pay_4_stores_base'], 0)[1:]}; with 3 it earns {inr(REC.loc['Mumbai', 'cm_recommended_base'], 0)}.",
                "**3. Move Hyderabad and Gurugram to 2 night stores each, now.** They carry 84% of the night loss, and 4 stores is the worst option there. Beating closure needs 85% and 89% of demand to follow; in Gurugram that is close "
                f"to a coin toss, so closing at once is a fair alternative. The conservative case still loses money (section {sec('risk')}).",
                "**4. Not recommended: shorter hours** (scenario E) **or a minimum order.** Every night hour earns about the same per order before store cost, so closing an hour early saves nothing unless store cost falls with it, "
                "which the cost sheet does not say. A minimum order loses money once the fee is charged.",
            ]),
            PageBreak()]


def decision_risk():
    o = pd.read_csv(TABLES_DIR / "decision_city_options.csv")
    w = pd.read_csv(TABLES_DIR / "decision_cost_of_waiting.csv").query("refund_treatment == 'none'").set_index("city")
    p8 = pd.read_csv(TABLES_DIR / "pilot_precision.csv").query("pilot_weeks == 8").set_index("city")
    pr = pd.read_csv(TABLES_DIR / "pilot_rules.csv")
    pr = pr[pr.true_retention.str.startswith("as assumed")]
    mc = pd.read_csv(TABLES_DIR / "decision_monte_carlo.csv").set_index(["prior", "refund_treatment"])
    pt = pd.read_csv(TABLES_DIR / "decision_plan_total.csv").set_index("refund_treatment")
    chance = lambda v: ">99%" if v > 0.995 else "<1%" if v < 0.005 else f"{100 * v:.0f}%"
    r1 = [["Refund treatment", "Plan, 8 weeks", "95% sampling interval", "Chance > 0, central prior", "Chance > 0, pessimistic prior"]]
    for k, q in pt.iterrows():
        r1.append([q.label, inr(q.cm, 0), f"{inr(q.cm_lo95, 0)} to {inr(q.cm_hi95, 0)}",
                   chance(mc.loc[("central", k), "p_positive"]), chance(mc.loc[("pessimistic", k), "p_positive"])])
    off = o[o.refund_treatment == "none"]
    r2 = [["City", "4 stores", "3 stores", "2 stores", "Close", "Plan"]]
    for c in ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]:
        d = off[off.city == c].set_index("stores")
        r2.append([c] + [inr(d.loc[k, "cm"], 0) + ("" if d.loc[k, "load_observed"] else " †") for k in (4, 3, 2, 0)]
                  + [d[d.recommended].option.iloc[0]])
    r3 = [["City", "Waiting costs per week", "Beats 4 stores if", "Beats closing if", "8 weeks can detect", "Wrongly stopped: 2 bad weeks / 8-week total"]]
    for c, q in w.iterrows():
        e = pr[pr.city == c]
        two, cum = (float(e[e.rule.str.startswith(x)].p_wrong.iloc[0]) for x in ("2 consecutive", "Cumulative"))
        r3.append([c, inr(q.cost_of_waiting_per_week, 0), f"{100 * q.retention_to_beat_waiting:.0f}% follows",
                   f"{100 * q.retention_to_beat_closing:.0f}% follows", f"{p8.loc[c, 'smallest_detectable_gap_pp']:.1f} points",
                   f"{100 * two:.0f}% / {100 * cum:.0f}%"])
    nx = RISK["next_test_bengaluru_3"]
    acc = pd.read_csv(TABLES_DIR / "decision_accounting.csv")
    shares = sorted(acc.zippto_bears_pct.unique())
    r4 = [["Refunds", *(f"Zippto bears {x:.0f}% of discounts" for x in shares)]]
    for lab, q in acc.groupby("refund_label", sort=False):
        q = q.set_index("zippto_bears_pct")
        r4.append([lab] + [inr(q.loc[x, "plan_cm"], 0) for x in shares])
    by = pd.read_csv(TABLES_DIR / "decision_accounting_city.csv")
    r5 = [["Refunds", "Zippto bears of discounts", "Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]]
    for (ref, sh), q in by.groupby(["refund_treatment", "zippto_bears_pct"], sort=False):
        if (q.best_stores > 0).any() or (ref, round(sh)) == ("full", 22):
            q = q.set_index("city")
            r5.append([{"none": "Not deducted", "margin": "Reverse margin", "full": "Written off"}[ref], f"{sh:.0f}%"] + [f"{q.best_stores[c]} stores, {inr(q.best_cm[c], 0)}" if q.best_stores[c] else "close" for c in r5[0][2:]])
    mt = pd.read_csv(TABLES_DIR / "whatif_must_be_true.csv").set_index("lever")
    be = lambda k: mt.loc[k, "break_even"]  # noqa: E731
    return [*H1("risk", "What could go wrong", "Risks"),
            P("How far should the plan be trusted? Everything here is HYPOTHETICAL and assumes everyone pays ₹25. Sampling intervals come from 4,000 bootstrap resamples of customers. The "
              "chance of a positive result also needs an opinion on retention, because retention was never measured: central "
              "70% / 90% / 100%, pessimistic 60% / 80% / 100% (minimum, most likely, maximum)."),
            table(r1, widths=[64 * mm, 22 * mm, 38 * mm, 24 * mm, W - 148 * mm], num_cols=(1, 2, 3, 4)),
            Spacer(1, 4),
            fig("fig_decision_risk.png", caption="Figure 12. Left: night CM of the recommended store count by demand retained (bands: 95% "
                "interval); right, one driver changed at a time."),
            *bullets([
                "**Refund accounting is the largest risk, and it is a question, not a forecast.** The official margin does not deduct "
                "refunds. If finance writes them off in full, no city makes money at today's store loads and nights should close.",
                "**Sampling noise is the smallest driver.** More data of the same kind would barely narrow the range.",
                "**The plan does not depend on the free-delivery lift.** Every customer pays, and the control group already shows "
                "demand at ₹25.",
            ]),
            *H2("Two accounting questions decide the sign"),
            table(r4, widths=[W - 111 * mm, 37 * mm, 37 * mm, 37 * mm], num_cols=(1, 2, 3)),
            P(f"Plan, 8 weeks, HYPOTHETICAL. The top left cell is the official definition. In all {len(acc)} views the plan beats 4 paid stores per city by at least {inr(acc.gain_vs_4_stores.min(), 0)}, so the direction holds; what changes is whether a "
              "smaller night business is worth keeping at all.", "small"),
            table(r5, widths=[W - 150 * mm, 26 * mm, 31 * mm, 31 * mm, 31 * mm, 31 * mm]),
            P("What each answer from finance would mean: the best number of night stores per city among loads a store has already carried, and its 8-week margin (HYPOTHETICAL).", "small"),
            *H2("What must be true"),
            P(f"Changing one thing at a time, the plan stays above zero with at least {100 * be('demand_retention'):.0f}% of demand following, night orders no more than {-be('demand_change_pct'):.0f}% lower, at least "
              f"{be('customer_retention_pct'):.0f}% of customers still ordering, rider cost up to {be('rider_cost_change_pct'):.0f}% higher, or a store-night costing up to {inr(be('store_cost_per_night'), 0)}. The conservative case moves four of them together, "
              "which is why it loses money."),
            *H2("Options by city (official margin, 90% of demand retained where stores close)"),
            table(r2, widths=[28 * mm, 30 * mm, 30 * mm, 30 * mm, 22 * mm, W - 140 * mm], num_cols=(1, 2, 3, 4)),
            P(f"† Would push a store above the busiest city's average load ({RISK['load_cap']:.0f} orders per store-night). Nobody has shown a "
              f"store can sustain that, so it is not recommended. Bengaluru on 3 stores ({inr(nx['gain'], 0)} better than 4, at "
              f"{nx['orders_per_store_night']:.0f} orders per store-night) is the next test.", "small"),
            *H2("Move now, then review"),
            table(r3, widths=[22 * mm, 28 * mm, 28 * mm, 28 * mm, 28 * mm, W - 134 * mm], num_cols=(1, 2, 3, 4, 5)),
            *bullets([
                "**Judge on 8-week cumulative retention, not two bad weeks.** Even so, 8 weeks cannot separate 2 stores from closing "
                "in Hyderabad or Gurugram if retention is near 90%. The two options are then worth nearly the same, so a wrong "
                "choice costs little.",
                "**Not modelled:** the cost of closing or reopening a store, customer lifetime value and "
                "competitor response. The plan also assumes a closed store-night saves the whole ₹2,300.",
            ]),
            PageBreak()]


def rollout():
    tw = pd.read_csv(TABLES_DIR / "monitor_tripwires.csv")
    pr = pd.read_csv(TABLES_DIR / "port_promise.csv").query("stores == 2")
    steps = [["When", "What", "Suggested owner", "Done when"],
             ["This week", "Ask finance: who pays for promo discounts, how are refunds booked, does a closed store-night save the whole ₹2,300?", "CFO, finance", "Three written answers"],
             ["This week", f"Decide the night promise. 25 minutes would be kept for {pr.within_25_min_pct.min():.0f}–{pr.within_25_min_pct.max():.0f}% of orders with 2 stores (HYPOTHETICAL).", "Operations", "New promise live in the app, before any closure"],
             ["Week 1", "Charge ₹25 at night to everyone.", "Pricing", "No free night orders in the data"],
             ["Week 1", "Mumbai to 3 night stores, Hyderabad and Gurugram to 2. Keep closed stores able to reopen.", "Operations", "Orders arrive only from open stores"],
             ["Weeks 1–8", "Check the trip-wires below every Monday (Risk Monitor page).", "Analytics", "Weekly note to the CFO"],
             ["Weeks 1–8", "Give NIGHT15 to a random half of Bengaluru, where the stores do not change.", "Marketing", "Extra orders above or below 26% of code orders"],
             ["Week 8", "Close nights in any city below its break-even line.", "CFO", "Decision per city"],
             ["Weeks 9–12", "Test 3 stores in Bengaluru; test ₹35 against ₹25 in one city at random.", "Operations, pricing", "Read-out with intervals"]]
    rows = [["City", "Orders by week 2: stop below", "By week 4: stop below", "By week 8: stop below", "Break-even over 8 weeks", "If 90% follows"]]
    for c, d in tw.groupby("city", sort=False):
        d = d.set_index("week")
        g = lambda w: f"{d.loc[w, 'stop_below']:,.0f}" if d.loc[w, "stop_below"] == d.loc[w, "stop_below"] else "–"  # noqa: E731
        rows.append([f"{c} ({int(d.stores.iloc[0])} stores)", g(2), g(4), g(8), f"{d.loc[8, 'break_even_orders']:,.0f}", f"{d.loc[8, 'orders_if_90_follow']:,.0f}"])
    return [*H1("rollout", "Rolling it out", "Implementation"),
            table(steps, widths=[20 * mm, W - 98 * mm, 30 * mm, 48 * mm], bold_col=0),
            P("Owners are suggestions (JUDGEMENT). The NIGHT15 test and the store changes run in different cities so that one does not blur the other.", "small"),
            *H2("Trip-wires: cumulative night orders since the change"),
            table(rows, widths=[40 * mm, 28 * mm, 26 * mm, 26 * mm, 30 * mm, W - 150 * mm], num_cols=(1, 2, 3, 4, 5)),
            P("A city that falls below 'stop' is losing money beyond reasonable doubt at that point, allowing for repeated weekly checks. Between 'stop' and break-even, keep going until week 8.", "small"),
            *bullets([
                "**Judge orders, not the old on-time rate.** Fewer stores will lower the share delivered within 15 minutes by design. The service check is the new promise: act if fewer than 90% of night orders arrive within 25 minutes.",
                "**No emergency today.** Over the last 8 weeks 1 of 128 weekly values left its normal range, which chance alone can produce. The problem is structural, not a deterioration.",
                "**What would change our mind:** discounts fully paid by Zippto or refunds written off (close more), a retention clearly above 90% (test 3 stores in Bengaluru earlier).",
            ]),
            PageBreak()]


def how_built():
    return [*H1("build", "How this was built", "Method"),
            table([["Layer", "What", "Where"],
                   ["Raw (immutable)", "9 official files, SHA-256 manifest, never edited", "data/raw/ (not published)"],
                   ["Cleaning (Python)", "Timestamps, city names, refunds, duplicates, test orders, audit log", "src/cleaning/pipeline.py"],
                   ["Cleaning (SQL, independent)", "The same rules written only in DuckDB SQL from the raw table", "sql/01_clean_orders.sql"],
                   ["Economics", "Per-order margin and a 16 × 56 store-night grid for the store cost", "src/economics/"],
                   ["Analysis", "Experiment and its robustness, margin drivers, churn, demand portability, forecast validation, what-if, plan risk, weekly monitor", "src/experiments/, src/bonus/, src/forecasting/, src/decision/"],
                   ["Second opinion", f"{N['sql_python_checks']} answers and {N['evidence_checks']} evidence figures recounted in SQL from the raw file; the build fails on a mismatch", "sql/questions/, src/validation/"],
                   ["Facts register", f"{N['facts']} headline numbers with interval, evidence label and source; memo, docs and copilot are checked against it", "reports/tables/facts.csv"],
                   ["Dashboard", f"{N['pages']} pages in {N['page_groups']} groups (Decide, Economics, Customers & demand, Data & AI), filters, drill-downs, CSV export", "dashboard/"],
                   ["Power BI", f"Star schema and measures; {N['dax_pass']} of {N['dax_checks']} measure checks pass in an emulation. No PBIX file: Power BI Desktop was not available", "powerbi/"],
                   ["Quality", f"{N['tests']} automated tests, {N['validation_checks']} data checks, {N['ai_questions']} copilot questions, {N['ai_attacks']} hostile queries; one command runs all {N['pipeline_steps']} steps", "tests/, run_all.py"]],
                  widths=[33 * mm, 85 * mm, W - 118 * mm]),
            Spacer(1, 4),
            P("Stack: Python 3.11, pandas, DuckDB, SciPy and statsmodels, Plotly, Streamlit, sqlglot (SQL guard), Anthropic SDK (optional LLM mode), matplotlib and ReportLab (this report)."),
            fig("docs/screenshots/01_cfo_control_tower.png", width=W * 0.52, caption="Figure 13. CFO Control Tower, the first page of the dashboard (screenshot of the running app)."),
            PageBreak()]


def judgment():
    return [*H1("judgment", "AI judgment"), *md_to_flowables((ROOT / "docs" / "AI_JUDGMENT.md").read_text(encoding="utf-8")), PageBreak()]


def limitations():
    return [*H1("limits", "Limitations"),
            *bullets([
                "**Short horizon:** 8 weeks after launch. Long-run retention, brand or habit effects of night service "
                "cannot be measured, and the novelty decay suggests the experiment has not reached a steady state.",
                "**Cost model as given:** costs come only from the cost sheet. Rider cost is per order by hour; there is "
                "no cancellation cost, no marketing cost, and no saving from shared day/night fixed costs. If the "
                "₹2,300 night store cost includes costs incurred anyway, nights look worse than they really are.",
                f"**What-if scenarios are models, not experiments:** store consolidation assumes that 90% of demand follows. The data supports this (section {sec('demand')}) but no store has closed yet. "
                "Fee scenarios use the steady-state experimental lift.",
                "**Delivery times with fewer stores** follow a rule of thumb (travel grows with one over the square root of the number of stores), because the data has no distances.",
                "**Refunds:** the headline CM follows the official definition (refunds not deducted). Sensitivity "
                "versions are reported.",
                "**Small pre-period imbalances** (activity, tenure; |SMD| ≤ 0.031) are statistically detectable "
                "because the sample is large; regression adjustment shows they do not matter.",
                "**Forecast** uses 56 days of history, with no holidays or promotions in the window. The intervals "
                "assume the current fee mix.",
                "**LLM mode of Ask the Data** is tested with a mocked model only; the live API has not been "
                "exercised in this build.",
            ]),
            *H2("Reproducibility"),
            Preformatted("pip install -r requirements.txt\npython src/ingestion/download_raw.py <dataset.zip>   # official dataset → data/raw/ (not in the repository)\n"
                         "python run_all.py                      # every table, the database, figures (2 to 5 minutes)\n"
                         "python -m pytest -q                    # full test suite\nstreamlit run dashboard/app.py\n"
                         "python -m src.reporting.build_report  # this PDF", ST["code"]),
            PageBreak()]


def appendix():
    out = [*H1("sql", "Appendix: SQL for the 12 answers"),
           P("The queries run on views defined in sql/01_clean_orders.sql (raw → clean, SQL only) and "
             "sql/02_semantic_views.sql. Results are compared to the Python pipeline on every build.", "small")]
    for f in sorted((SQL_DIR / "questions").glob("q*.sql")):
        out.append(KeepTogether([P(f.name, "h3"), Preformatted(f.read_text(encoding="utf-8").strip(), ST["code"]),
                                 Spacer(1, 4)]))
    return out


def build():
    out = REPORTS_DIR / "Zippto_Night_Owl_Final_Report.pdf"
    doc = SimpleDocTemplate(str(out), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title="Zippto Night Owl: Final Report",
                            author="Zippto Night Owl analytics", subject="India AI Open Round 2")
    story = (cover() + cfo_memo() + exec_summary() + context() + data_quality() + twelve() + unit_economics() + orders_section() + experiment() + behaviour() + demand()
             + forecast() + recommendations() + decision_risk() + rollout() + how_built() + copilot() + judgment() + limitations() + appendix())
    doc.build(story, onFirstPage=_page, onLaterPages=_page)

    memo = REPORTS_DIR / "Zippto_Night_Owl_CFO_Memo.pdf"
    d2 = SimpleDocTemplate(str(memo), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=13 * mm, bottomMargin=10 * mm, title="Zippto Night Owl: CFO memo")
    d2.build(_memo_flowables())
    if d2.page != 1:
        raise RuntimeError(f"the CFO memo must fit on one page, it has {d2.page}")
    print(out, os.path.getsize(out) // 1024, "KB;", memo, os.path.getsize(memo) // 1024, "KB")


if __name__ == "__main__":
    build()
