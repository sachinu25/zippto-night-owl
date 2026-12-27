"""Judge presentation (PowerPoint): 12 slides with native, editable charts.

Every number is read from the generated tables. The speaker notes are the five-minute script of docs/PRESENTATION.md, cut at its
"[slide n]" marks, so slides and script cannot drift apart. src/validation/claims.py then checks the text of both.

    python -m src.reporting.build_deck        # writes reports/Zippto_Night_Owl_Deck.pptx
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import re

import pandas as pd
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.enum.dml import MSO_THEME_COLOR as C
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from src.config import DQ_DIR, REPORTS_DIR, ROOT, TABLES_DIR

OUT = REPORTS_DIR / "Zippto_Night_Owl_Deck.pptx"
# theme: midnight navy, one warm accent (the owl's eye), blue = earns, red = loses (same meaning as in the dashboard and report)
THEME = dict(dk1="191919", lt1="FFFFFF", dk2="101C2E", lt2="F3F5F9", accent1="257DE0", accent2="DC3C3D", accent3="F2A600", accent4="84B9F3", accent5="5B6B82", accent6="C9D2DE", hlink="257DE0", folHlink="5B6B82")
INK, WHITE, NAVY, PALE, BLUE, RED, AMBER, SKY, SLATE, SILVER = (C.TEXT_1, C.BACKGROUND_1, C.TEXT_2, C.BACKGROUND_2, C.ACCENT_1, C.ACCENT_2, C.ACCENT_3, C.ACCENT_4, C.ACCENT_5, C.ACCENT_6)
W, H, M = 13.333, 7.5, 0.6                    # slide size and side margin, inches


def _j(n):
    return json.loads((TABLES_DIR / f"{n}.json").read_text(encoding="utf-8"))


def _t(n):
    return pd.read_csv(TABLES_DIR / f"{n}.csv")


def lakh(v, d=2, sign=True):
    return f"{'−' if v < 0 else '+' if sign else ''}₹{abs(v) / 1e5:.{d}f} lakh"


def inr(v, d=2, sign=False):
    return f"{'−' if v < 0 else '+' if sign else ''}₹{abs(v):,.{d}f}"


# ------------------------------------------------------------------ frame: theme, layouts, slides
def _frame() -> tuple[Presentation, dict]:
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(W), Inches(H)
    master = prs.slide_master
    theme = next(r.target_part for r in master.part.rels.values() if r.reltype.endswith("/theme"))
    x = etree.fromstring(theme.blob)
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    x.set("name", "Night Owl")
    for key, hexa in THEME.items():
        slot = x.find(f".//a:clrScheme/a:{key}", ns)
        for ch in list(slot):
            slot.remove(ch)
        etree.SubElement(slot, f"{{{ns['a']}}}srgbClr").set("val", hexa)
    for tag, face in (("majorFont", "Cambria"), ("minorFont", "Calibri")):
        x.find(f".//a:{tag}/a:latin", ns).set("typeface", face)
    theme._blob = etree.tostring(x, xml_declaration=True, encoding="UTF-8", standalone=True)
    keep = {"Title Slide": "dark", "Title Only": "content"}
    for lay in list(prs.slide_layouts):
        if lay.name not in keep:
            prs.slide_layouts.remove(lay)
    lays = {keep[lay.name]: lay for lay in prs.slide_layouts}
    lays["dark"].name, lays["content"].name = "Night cover", "Finding"

    def place(sh, x0, y0, w, h):
        sh.left, sh.top, sh.width, sh.height = Inches(x0), Inches(y0), Inches(w), Inches(h)

    def style(sh, size, color, bold, anchor):
        tf = sh.text_frame
        tf.word_wrap, tf.vertical_anchor = True, anchor
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
        lst = sh._element.txBody.find(qn("a:lstStyle"))
        for ch in list(lst):
            lst.remove(ch)
        p = etree.SubElement(lst, qn("a:lvl1pPr"), algn="l", marL="0", indent="0")
        etree.SubElement(p, qn("a:buNone"))
        r = etree.SubElement(p, qn("a:defRPr"), sz=str(size * 100), b=str(int(bold)))
        etree.SubElement(etree.SubElement(r, qn("a:solidFill")), qn("a:schemeClr"), val=color)

    for holder in [master, *lays.values()]:
        for sh in list(holder.placeholders):
            kind = sh.placeholder_format.type
            if "DATE" in str(kind) or "FOOTER" in str(kind):
                sh._element.getparent().remove(sh._element)
            elif "SLIDE_NUMBER" in str(kind):
                place(sh, W - M - 0.8, 6.98, 0.8, 0.28)
                style(sh, 11, "bg2" if holder is lays["dark"] else "accent5", False, MSO_ANCHOR.MIDDLE)
                sh._element.txBody.find(qn("a:lstStyle")).find(qn("a:lvl1pPr")).set("algn", "r")
            elif "TITLE" in str(kind) and "SUB" not in str(kind):
                dark = holder is lays["dark"]
                place(sh, M, 2.0 if dark else 0.45, 9.2 if dark else W - 2 * M, 1.9 if dark else 1.05)
                style(sh, 44 if dark else 30, "bg1" if dark else "tx2", True, MSO_ANCHOR.BOTTOM if dark else MSO_ANCHOR.TOP)
            elif "SUBTITLE" in str(kind):
                place(sh, M, 4.15, 9.2, 1.2)
                style(sh, 20, "accent6", False, MSO_ANCHOR.TOP)
            elif holder is master:
                place(sh, M, 1.7, W - 2 * M, 4.9)
    bg = lays["dark"].background.fill
    bg.solid()
    bg.fore_color.theme_color = NAVY
    return prs, lays


class Deck:
    def __init__(self):
        self.prs, self.lays = _frame()
        self.sections: list[tuple[str, list[int]]] = []

    def section(self, name):
        self.sections.append((name, []))

    def slide(self, title, label=None, source=None, layout="content", subtitle=None):
        s = self.prs.slides.add_slide(self.lays[layout])
        self.s = s
        self.sections[-1][1].append(s.slide_id)
        s.shapes.title.text = title
        for ph in s.placeholders:
            if "SUBTITLE" in str(ph.placeholder_format.type):
                ph.text = subtitle or ""
        for ph in self.lays[layout].placeholders:               # python-pptx does not copy the slide number to new slides
            if "SLIDE_NUMBER" in str(ph.placeholder_format.type):
                el = copy.deepcopy(ph._element)
                s.shapes._spTree.append(el)
        if source:
            self.text(("" if not label else f"{label}  ·  ") + source, M, 6.98, W - 2 * M - 1.0, 0.28, 11, SLATE, name="Evidence and source", anchor=MSO_ANCHOR.MIDDLE, lead=label)
        return s

    def text(self, t, x, y, w, h, size=16, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, font=None, name=None, lead=None, after=0):
        """Text box. `t` may be a list of paragraphs; `lead` marks the opening words in bold."""
        b = self.s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        self._fill(b.text_frame, t, size, color, bold, align, anchor, font, lead, after)
        b.name = name or "Text"
        return b

    @staticmethod
    def _fill(tf, t, size, color, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, font=None, lead=None, after=0, margin=0.0):
        tf.word_wrap, tf.vertical_anchor = True, anchor
        tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = Inches(margin)
        for i, para in enumerate(t if isinstance(t, list) else [t]):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment, p.space_after = align, Pt(after)
            parts = [(lead, True), (para[len(lead):], bold)] if lead and para.startswith(lead) else [(q, bold or k % 2 == 1) for k, q in enumerate(para.split("**"))]
            for q, b in parts:
                if q:
                    r = p.add_run()
                    r.text, r.font.size, r.font.bold, r.font.color.theme_color = q, Pt(size), b, color
                    if font:
                        r.font.name = font

    def box(self, x, y, w, h, fill=PALE, shape=MSO_SHAPE.ROUNDED_RECTANGLE, name="Card", radius=.05):
        b = self.s.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
        b.fill.solid()
        b.fill.fore_color.theme_color = fill
        b.line.fill.background()
        b.shadow.inherit = False
        b.name = name
        if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            b.adjustments[0] = radius
        return b

    def stat(self, big, small, x, y, w, color=NAVY, size=44, small_size=15, h=1.6, ink=INK):
        """Big number with one line of meaning below it."""
        self.text(big, x, y, w, .8, size, color, True, font="+mj-lt", name="Key figure", anchor=MSO_ANCHOR.BOTTOM)
        self.text(small, x, y + .88, w, h - .88, small_size, ink, name="What it means")

    # ---------------------------------------------------------------- charts
    def _axis(self, ax, size=13, labels=True, color=SLATE):
        ax.has_major_gridlines = False
        ax.format.line.color.theme_color = SILVER
        ax.tick_labels.font.size = Pt(size)
        ax.tick_labels.font.color.theme_color = color
        if not labels:
            ax.visible = False

    def bars(self, cats, vals, x, y, w, h, fmt, colors, title, horizontal=False, lo=None, hi=None, gap=55, size=14, err=None, alt=None, cat_size=13):
        """One-series bar chart, value labels on, value axis off. `err` = (minus, plus) draws error bars."""
        d = CategoryChartData()
        d.categories = cats
        d.add_series(title, [float(v) for v in vals])
        kind = XL_CHART_TYPE.BAR_CLUSTERED if horizontal else XL_CHART_TYPE.COLUMN_CLUSTERED
        g = self.s.shapes.add_chart(kind, Inches(x), Inches(y), Inches(w), Inches(h), d)
        g.name = title
        g._element.nvGraphicFramePr.cNvPr.set("descr", alt or f"{title}: " + ", ".join(f"{c.replace(chr(10), ' ')} {fmt(v)}" for c, v in zip(cats, vals)))
        ch = g.chart
        self._title(ch, title)
        ch.has_legend = False
        ch.font.name = "+mn-lt"
        va, ca = ch.value_axis, ch.category_axis
        self._axis(va, labels=False)
        self._axis(ca, cat_size, color=INK)
        ca.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        if horizontal:
            ca.reverse_order = True
        lo, hi = min(0, *vals) if lo is None else lo, max(0, *vals) if hi is None else hi
        pad = (.42 if horizontal and lo < 0 else .16) * (hi - lo)      # room for the value labels beside the bars
        va.minimum_scale, va.maximum_scale = (lo - pad if lo < 0 else 0), hi + (pad if hi > 0 else 0)
        pl = ch.plots[0]
        pl.gap_width, pl.vary_by_categories = gap, False
        ser = pl.series[0]
        ser.invert_if_negative = False
        for i, v in enumerate(vals):
            pt = ser.points[i]
            pt.format.fill.solid()
            pt.format.fill.fore_color.theme_color = colors[i] if isinstance(colors, list) else colors
            dpt = ser._element.findall(qn("c:dPt"))[-1]              # without this PowerPoint draws negative points as empty boxes
            if dpt.find(qn("c:invertIfNegative")) is None:
                dpt.find(qn("c:idx")).addnext(etree.fromstring('<c:invertIfNegative xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" val="0"/>'))
            if err is None:
                self._point_label(pt, fmt(v), size)
        if err is not None:
            self._error_bars(ser, *err)
        return ch

    @staticmethod
    def _title(ch, title):
        ch.has_title = True
        tf = ch.chart_title.text_frame
        tf.text = title
        ch.chart_title.include_in_layout = False
        f = tf.paragraphs[0].runs[0].font
        f.size, f.bold, f.color.theme_color, f.name = Pt(14), True, NAVY, "+mn-lt"

    @staticmethod
    def _point_label(pt, text, size=14, pos=XL_LABEL_POSITION.OUTSIDE_END, color=INK):
        dl = pt.data_label
        tf = dl.text_frame
        tf.text = text
        f = tf.paragraphs[0].runs[0].font
        f.size, f.bold, f.color.theme_color, f.name = Pt(size), True, color, "+mn-lt"
        tf.word_wrap = False
        dl.position = pos

    @staticmethod
    def _error_bars(ser, minus, plus):
        """Custom error bars; python-pptx has no call for them, so the element is written in schema order (before c:cat)."""
        def lit(tag, vals):
            pts = "".join(f'<c:pt idx="{i}"><c:v>{v:.4f}</c:v></c:pt>' for i, v in enumerate(vals))
            return f'<c:{tag}><c:numLit><c:formatCode>General</c:formatCode><c:ptCount val="{len(vals)}"/>{pts}</c:numLit></c:{tag}>'
        xml = ('<c:errBars xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
               '<c:errBarType val="both"/><c:errValType val="cust"/><c:noEndCap val="0"/>' + lit("plus", plus) + lit("minus", minus)
               + '<c:spPr><a:ln w="15875"><a:solidFill><a:schemeClr val="tx2"/></a:solidFill></a:ln></c:spPr></c:errBars>')
        ser._element.find(qn("c:cat")).addprevious(etree.fromstring(xml))

    @staticmethod
    def target_line(ch, name):
        """Turn the second series of a column chart into a dashed line on the same axes (a combination chart)."""
        plot = ch._chartSpace.find(".//" + qn("c:barChart"))
        ser = plot.findall(qn("c:ser"))[1]
        plot.remove(ser)
        for tag in ("c:invertIfNegative", "c:dPt", "c:dLbls", "c:spPr"):
            for el in ser.findall(qn(tag)):
                ser.remove(el)
        ser.find(qn("c:tx")).addnext(etree.fromstring('<c:marker xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:symbol val="none"/></c:marker>'))
        ser.find(qn("c:tx")).addnext(etree.fromstring('<c:spPr xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                                                      '<a:ln w="28575"><a:solidFill><a:schemeClr val="accent2"/></a:solidFill><a:prstDash val="dash"/></a:ln></c:spPr>'))
        ser.append(etree.fromstring('<c:smooth xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" val="0"/>'))
        line = etree.fromstring('<c:lineChart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:grouping val="standard"/><c:varyColors val="0"/></c:lineChart>')
        line.append(ser)
        line.append(etree.fromstring('<c:marker xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" val="1"/>'))
        for ax in plot.findall(qn("c:axId")):
            line.append(copy.deepcopy(ax))
        plot.addnext(line)

    def table(self, head, rows, x, y, widths, row_h=.5, size=15, color=None, align=None, name="Table", head_h=None):
        g = self.s.shapes.add_table(len(rows) + 1, len(head), Inches(x), Inches(y), Inches(sum(widths)), Inches(row_h * (len(rows) + 1)))
        g.name = name
        t = g.table
        g._element.graphic.graphicData.tbl.tblPr.find(qn("a:tableStyleId")).text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"      # "No Style, No Grid"
        for i, wd in enumerate(widths):
            t.columns[i].width = Inches(wd)
        for r, row in enumerate([head, *rows]):
            t.rows[r].height = Inches(head_h if head_h and not r else row_h)
            for c, v in enumerate(row):
                cell = t.cell(r, c)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.margin_left = cell.margin_right = Inches(.12)
                cell.margin_top = cell.margin_bottom = Inches(.04)
                cell.fill.solid()
                cell.fill.fore_color.theme_color = NAVY if r == 0 else PALE if r % 2 else WHITE
                col = WHITE if r == 0 else (color(r - 1, c) if color else None) or INK
                tf = cell.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.RIGHT if (align or [0] * 9)[c] else PP_ALIGN.LEFT
                run = p.add_run()
                run.text, run.font.size, run.font.bold, run.font.color.theme_color = str(v), Pt(size - (1 if r == 0 else 0)), r == 0 or c == 0 or col not in (INK,), col
        return t

    def save(self, path, props):
        ids = "".join(f'<p14:section name="{n}" id="{{{i:08X}-0000-4000-8000-000000000000}}"><p14:sldIdLst>' + "".join(f'<p14:sldId id="{k}"/>' for k in sl) + "</p14:sldIdLst></p14:section>" for i, (n, sl) in enumerate(self.sections, 1))
        ext = etree.fromstring('<p:extLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"><p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}">'
                               f'<p14:sectionLst xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">{ids}</p14:sectionLst></p:ext></p:extLst>')
        root = self.prs.part._element
        for old in root.findall(qn("p:extLst")):
            root.remove(old)
        root.append(ext)
        for k, v in props.items():
            setattr(self.prs.core_properties, k, v)
        self.prs.save(path)


# ------------------------------------------------------------------ notes
def script() -> dict[int, str]:
    """{slide number: what to say}, from docs/PRESENTATION.md."""
    text = (ROOT / "docs" / "PRESENTATION.md").read_text(encoding="utf-8").split("## Five-minute script")[1].split("\n## ")[0]
    out: dict[int, str] = {}
    for first, body in re.findall(r"^\*\*\d:\d\d[^*]*slide (\d+)[^*]*\*\*\n(.*?)(?=^\*\*\d:\d\d|\Z)", text, re.S | re.M):
        parts = re.split(r"\*?\[slide (\d+)\]\*?", body.strip().strip('"'))
        for n, t in zip([first, *parts[1::2]], parts[::2]):
            out[int(n)] = t.replace('"', "").strip()
    return out


# ------------------------------------------------------------------ the twelve slides
def build(verbose=True) -> dict:
    f = _t("facts").set_index("fact")
    v = f.value
    A, X, E, RK = (_j(n) for n in ("answers", "experiment_summary", "econ_summary", "decision_risk_summary"))
    counts = json.loads((REPORTS_DIR / "project_counts.json").read_text(encoding="utf-8"))
    dq = json.loads((DQ_DIR / "cleaning_summary.json").read_text(encoding="utf-8"))
    clean = _t("cleaning_impact").set_index("scenario")
    naive = clean.loc[clean.index.str.startswith("Naive")].iloc[0]
    stores = _t("econ_store_night").sort_values("avg_orders_per_night", ascending=False)
    weekly, nov = pd.DataFrame(X["weekly"]), X["novelty_early_vs_late"]
    promise = _t("port_promise")
    two = promise[promise.stores == 2]
    wif = _t("whatif_scenarios").assign(k=lambda d: d.scenario.str[0]).set_index("k").night_cm_8wk
    rec = _t("city_recommendations").set_index("city")
    acc = _t("decision_accounting").set_index(["refund_treatment", "zippto_bears_pct"]).plan_cm
    trip = _t("monitor_tripwires").query("week == 2").set_index("city")
    wait = _t("decision_cost_of_waiting").query("refund_treatment == 'none'").set_index("city")
    cp = _t("econ_city_period").query("period == 'Night'").set_index("city").cm
    cond, loss = E["conditions"], v.night_cm_total
    n_plan = int(rec.recommended_night_stores.sum())
    two_city_share = 100 * (cp["Hyderabad"] + cp["Gurugram"]) / loss
    say, D = script(), Deck()

    # 1 title
    D.section("The answer")
    D.slide("Zippto Night Owl", layout="dark", subtitle="Are late-night orders making or losing money?")
    D.box(10.35, 1.55, 2.3, 2.3, AMBER, MSO_SHAPE.OVAL, "Moon")
    D.box(9.75, 1.2, 2.2, 2.2, NAVY, MSO_SHAPE.OVAL, "Moon shadow")
    D.text("Briefing for the CFO  ·  night delivery from 28 September to 22 November 2026, 16 stores in 4 cities", M, 6.3, 11, .4, 16, SILVER, name="Scope")

    # 2 answer
    D.slide(f"Losing: {lakh(loss, sign=False).replace('−', '')} in eight weeks. The cause is stores that sit too empty, and that can be fixed",
            "OBSERVED and HYPOTHETICAL", "night margin after goods, rider, packaging and night store cost; the plan is a model, not a result")
    cards = [(inr(v.night_cm_per_order), "average margin of a night order. A day order makes " + inr(v.day_cm_per_order) + ".", RED),
             (f"{cond['actual_avg_orders_per_store_night']:.1f} of {v.break_even_orders:.1f}", "orders a store gets per night, against the number it needs to pay for being open.", NAVY),
             (lakh(v.plan_cm), f"per eight weeks if everyone pays ₹25 and {n_plan} of 16 stores stay open at night. Range {lakh(v.plan_conservative)} to {lakh(v.plan_optimistic)}.", BLUE)]
    for i, (big, small, col) in enumerate(cards):
        x = M + i * 4.11
        D.box(x, 1.95, 3.9, 2.85)
        D.stat(big, small, x + .3, 2.1, 3.35, col, 40, 18, 2.6)
    D.text("**Decide:** charge the fee, change the 15-minute promise, then run fewer night stores. **First ask finance** who pays for promo discounts and how refunds are booked.", M, 5.3, W - 2 * M, .9, 20, NAVY, name="Decision")

    # 3 data
    D.section("Evidence")
    D.slide("Almost a third of the timestamps were in UTC. Left alone, they invent night orders and overstate the loss",
            "OBSERVED", "data/raw/orders.csv; every rule and its row count is in the audit log")
    naive_orders = int(naive.pre_launch_night_orders)
    D.bars(["As delivered", "Converted to IST"], [naive_orders, 0], M, 1.75, 3.9, 4.9, lambda x: f"{x:,.0f}", [SILVER, BLUE], "Night orders before nights existed", size=18)
    D.bars(["As delivered", "Cleaned"], [naive.night_cm_per_order, v.night_cm_per_order], 4.75, 1.75, 3.9, 4.9, inr, [SILVER, RED], "Margin per night order", size=15)
    rows = [(f"{dq['raw_utc_rows']:,}", "UTC timestamps converted"), (f"{dq['duplicate_rows_removed_total']:,}", "duplicate rows removed, after conversion"), (f"{dq['test_rows_removed']:,}", "test orders removed"),
            (f"{counts['sql_python_matches']} of {counts['sql_python_checks']}", "answers identical in SQL and Python")]
    for i, (big, small) in enumerate(rows):
        D.text(big, 9.15, 1.85 + i * 1.18, 3.6, .55, 28, NAVY, True, font="+mj-lt", name="Key figure", anchor=MSO_ANCHOR.BOTTOM)
        D.text(small, 9.15, 2.42 + i * 1.18, 3.6, .4, 15, SLATE, name="What it means")

    # 4 economics
    D.slide("A night order earns money. An open store with too few of them does not", "OBSERVED", f"56 nights. Red: Hyderabad and Gurugram. Dark blue: the one store above zero ({inr(stores.night_cm.max(), 0, True)}), which also earns a little more per order")
    d = CategoryChartData()
    d.categories = [s[1:].replace("BEN", "Beng\n").replace("MUM", "Mum\n").replace("GUR", "Gur\n").replace("HYD", "Hyd\n") for s in stores.store_id]
    d.add_series("Orders per store and night", stores.avg_orders_per_night.round(1).tolist())
    d.add_series("Needed to break even", [round(v.break_even_orders, 1)] * len(stores))
    g = D.s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(M), Inches(1.7), Inches(8.2), Inches(5.1), d)
    g.name = "Orders per store and night"
    g._element.nvGraphicFramePr.cNvPr.set("descr", "Average orders per store and night for the 16 night stores against the break-even line: " + ", ".join(f"{s} {o:.1f}" for s, o in zip(stores.store_id, stores.avg_orders_per_night)))
    ch = g.chart
    D._title(ch, f"Average orders per store and night (dashed line: {v.break_even_orders:.1f} needed)")
    ch.has_legend, ch.font.name = False, "+mn-lt"
    D._axis(ch.value_axis, labels=False)
    D._axis(ch.category_axis, 12, color=INK)
    ch.value_axis.minimum_scale, ch.value_axis.maximum_scale = 0, 56
    pl = ch.plots[0]
    pl.gap_width, pl.overlap = 45, 100
    for i, r in enumerate(stores.itertuples()):
        pt = pl.series[0].points[i]
        pt.format.fill.solid()
        pt.format.fill.fore_color.theme_color = BLUE if r.night_cm > 0 else SKY if r.city in ("Bengaluru", "Mumbai") else RED
        D._point_label(pt, f"{r.avg_orders_per_night:.0f}", 12, XL_LABEL_POSITION.INSIDE_END, INK if r.night_cm <= 0 and r.city in ("Bengaluru", "Mumbai") else WHITE)
    D.target_line(ch, "Needed")
    D.stat(inr(cond["night_variable_cm_per_order"]), "earned by one night order before the store is paid", 9.3, 1.75, 3.45, BLUE, 36)
    D.stat("₹2,300", "to keep one store open for one night, with 5 orders or 50", 9.3, 3.4, 3.45, RED, 36)
    D.stat(f"{two_city_share:.0f}%", "of the loss comes from Hyderabad and Gurugram", 9.3, 5.05, 3.45, RED, 36)

    # 5 experiment
    ex = X["outcomes"][[i for i, o in enumerate(X["outcomes"]) if "PRIMARY" in o["metric"]][0]]
    D.slide(f"Free delivery raised night orders by {v.lift:.2f}%, then the effect faded", "CAUSAL", "randomised test on 42,000 customers; bars show the lift in each week, thin lines the 95% interval")
    b = D.bars([f"Week {int(w) - 8}" for w in weekly.week_num], weekly.rel_lift_pct, M, 1.7, 8.2, 5.1, lambda x: f"{x:.0f}%", [BLUE if lo > 0 else SILVER for lo in weekly.rel_lift_ci_low],
               "Extra night orders from free delivery, by week of the test", lo=-8, hi=46, err=((weekly.rel_lift_pct - weekly.rel_lift_ci_low).tolist(), (weekly.rel_lift_ci_high - weekly.rel_lift_pct).tolist()))
    self_axis = b.value_axis
    self_axis.visible = True
    self_axis.minimum_scale, self_axis.maximum_scale, self_axis.major_unit = -10, 50, 10
    self_axis.tick_labels.number_format, self_axis.tick_labels.number_format_is_linked = '0"%"', False
    self_axis.format.line.fill.background()
    self_axis.has_major_gridlines = True
    self_axis.major_gridlines.format.line.color.theme_color = SILVER
    self_axis.major_gridlines.format.line.width = Pt(.5)
    D.stat(f"{ex['rel_lift_ci_low']:.0f}–{ex['rel_lift_ci_high']:.0f}%", "95% interval of the average lift", 9.3, 1.75, 3.45, BLUE, 36)
    D.stat(f"{int(v.shuffles_as_extreme)} of 200,000", "random re-shuffles of the groups gave a lift this large", 9.3, 3.4, 3.45, NAVY, 32)
    D.stat(f"{nov['lift_weeks_9_10_pct']:.0f}% → {nov['lift_weeks_15_16_pct']:.1f}%", "first two weeks against the last two", 9.3, 5.05, 3.45, RED, 36)

    # 6 price of the lift
    D.slide(f"Each extra order cost ₹{v.price_per_extra_order_8wk:.0f} in lost fees and brought in ₹{v.margin_paid_order:.0f}", "CAUSAL and OBSERVED", "fee income given up in the free arm, divided by its extra orders; margin before store cost")
    b = D.bars(["Lift needed for free delivery to pay", "Highest lift in any week", "Average lift, 8 weeks", "Last two weeks"], [v.lift_needed, weekly.rel_lift_pct.max(), v.lift, nov["lift_weeks_15_16_pct"]], M, 1.7, 7.2, 5.0, lambda x: f"{x:.1f}%",
               [RED, SILVER, BLUE, SKY], "Extra night orders", horizontal=True, size=18, cat_size=14)
    D.box(8.3, 1.95, 4.43, 2.05)
    D.stat(f"₹{v.price_per_extra_order_8wk:.0f}", "of fees given up to win one extra order", 8.6, 2.05, 3.9, RED, 44, 16)
    D.box(8.3, 4.3, 4.43, 2.05)
    D.stat(f"₹{v.margin_paid_order:.0f}", "earned by a paid night order before the store cost", 8.6, 4.4, 3.9, BLUE, 44, 16)

    # 7 will customers follow
    D.slide("Customers show no tie to a store, so they may well follow. The 15-minute promise will not survive", "OBSERVED and HYPOTHETICAL", "no store has ever closed, so this is evidence and not proof; travel time with two stores is modelled as a range")
    D.bars(["In the data", "Pure chance,\n1 store in 4"], [v.same_store, v.same_store_random], M, 1.75, 4.5, 4.9, lambda x: f"{x:.1f}%", [BLUE, SILVER], "Next night order from the same store", lo=0, hi=60, size=18, cat_size=14)
    d = CategoryChartData()
    cats = ["4 stores today", "2 stores, best case", "2 stores, worst case"]
    now = promise.iloc[0]
    d.categories = cats
    best, worst = two.loc[two.mean_minutes.idxmin()], two.loc[two.mean_minutes.idxmax()]
    d.add_series("Within 15 minutes", [now.within_15_min_pct, best.within_15_min_pct, worst.within_15_min_pct])
    d.add_series("Within 25 minutes", [now.within_25_min_pct, best.within_25_min_pct, worst.within_25_min_pct])
    g = D.s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(5.6), Inches(1.75), Inches(7.13), Inches(4.9), d)
    g.name = "Night orders that arrive in time"
    g._element.nvGraphicFramePr.cNvPr.set("descr", f"Share of night orders within 15 and 25 minutes: today {now.within_15_min_pct:.0f}% and {now.within_25_min_pct:.0f}%; with two stores {worst.within_15_min_pct:.0f} to {best.within_15_min_pct:.0f}% and {worst.within_25_min_pct:.0f} to {best.within_25_min_pct:.0f}%")
    ch = g.chart
    D._title(ch, "Night orders that arrive in time")
    ch.font.name = "+mn-lt"
    ch.has_legend = True
    ch.legend.position, ch.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
    ch.legend.font.size = Pt(14)
    D._axis(ch.value_axis, labels=False)
    D._axis(ch.category_axis, 14, color=INK)
    ch.value_axis.minimum_scale, ch.value_axis.maximum_scale = 0, 115
    ch.plots[0].gap_width, ch.plots[0].overlap = 60, -5
    for s, col in zip(ch.plots[0].series, (RED, BLUE)):
        s.format.fill.solid()
        s.format.fill.fore_color.theme_color = col
        for i, val in enumerate(s.values):
            D._point_label(s.points[i], f"{val:.0f}%", 16)

    # 8 plan
    D.section("Recommendation")
    D.slide(f"Charge ₹25 and run {n_plan} of 16 night stores: from {lakh(loss)} to {lakh(v.plan_cm)}", "HYPOTHETICAL", "simulated eight weeks; 90% of demand assumed to follow, 74% needed to break even")
    opts = [("Free delivery for all", wif["C"]), ("Today", wif["A"]), ("₹25 for all, 16 stores", wif["B"]), ("₹25, close Hyderabad\nand Gurugram", wif["F"]), (f"Plan: ₹25, {n_plan} stores", v.plan_cm)]
    D.bars([o[0] for o in opts], [o[1] for o in opts], M, 1.7, 6.6, 5.0, lambda x: lakh(x), [RED, RED, RED, SKY, BLUE], "Night margin over eight weeks", horizontal=True, size=14, cat_size=14, gap=45)
    order = ["Bengaluru", "Mumbai", "Hyderabad", "Gurugram"]
    D.table(["City", "Night stores", "Now", "Plan"], [[c, f"4 → {int(rec.recommended_night_stores[c])}" if rec.recommended_night_stores[c] != 4 else "4, no change", inr(rec.observed_night_cm_8wk[c], 0), inr(rec.cm_recommended_base[c], 0, True)] for c in order],
            7.5, 1.95, [1.45, 1.5, 1.2, 1.08], .56, 15, lambda r, c: RED if c == 2 else BLUE if c == 3 else None, [0, 0, 1, 1], "City plan")
    D.text([f"**Range** {lakh(v.plan_conservative)} to {lakh(v.plan_optimistic)}", f"**Assumes 90% of demand follows.** Nobody has measured it; {v.retention_needed:.0f}% is break-even", f"**Beats 16 paid stores** by at least {lakh(v.gain_vs_4_stores)} in every accounting view"], 7.5, 5.1, 5.2, 1.5, 16, INK, name="What it depends on", after=6)

    # 9 accounting
    D.slide("Two bookkeeping answers can turn the plan from a gain into a loss", "HYPOTHETICAL", "same plan and same customers in every bar; only the accounting rule changes")
    five = [("Official cost sheet", acc[("none", 22)]), ("Refunds cancel\nthe goods margin", acc[("margin", 22)]), ("Zippto pays promo\ndiscounts in full", acc[("none", 100)]), ("Both", acc[("margin", 100)]), ("Refunds written\noff in full", acc[("full", 22)])]
    D.bars([o[0] for o in five], [o[1] for o in five], M, 1.7, 7.2, 5.0, lambda x: lakh(x), [BLUE if o[1] > 0 else RED for o in five], "Night margin of the plan over eight weeks", horizontal=True, size=15, cat_size=14, gap=45)
    D.text("Ask finance first", 8.4, 1.85, 4.3, .45, 20, NAVY, True, font="+mj-lt", name="Heading")
    asks = [("1", "Who pays for promo discounts?", f"The plan stands while Zippto pays up to {v.discount_break_even:.0f}% of them."), ("2", "How are refunds booked?", "Written off in full, every city is better off shut at night."), ("3", "Is ₹2,300 a night saved when a store shuts?", "The whole saving rests on it.")]
    for i, (n, q, a) in enumerate(asks):
        y = 2.6 + i * 1.33
        c = D.box(8.4, y + .03, .5, .5, NAVY, MSO_SHAPE.OVAL, "Number")
        D._fill(c.text_frame, n, 16, WHITE, True, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        D.text([f"**{q}**", a], 9.1, y, 3.65, 1.2, 15, INK, name="Question for finance", after=2)

    # 10 rollout
    D.section("Rollout")
    D.slide("Change the promise first, then the fee, then the stores", "JUDGEMENT", "order of steps is our recommendation; guardrails come from the tables")
    steps = [("This week", "Ask", ["Who pays for discounts, how refunds are booked, what a closed store saves", "New night promise: 20 to 25 minutes, not 15"]),
             ("Next week", "Charge", ["₹25 night fee for everyone", "No free group kept: the control group already shows demand at ₹25"]),
             ("Next week", "Consolidate", [f"Mumbai to {int(rec.recommended_night_stores['Mumbai'])} stores", "Hyderabad and Gurugram to 2 each", "Bengaluru stays at 4"]),
             ("Every Monday", "Watch", ["Orders per city against the stop line", "At least 90% of orders within 25 minutes", "After 8 weeks, close nights in any city below its bar"])]
    cw, gap = 2.8, .31
    for i, (when, verb, items) in enumerate(steps):
        x = M + i * (cw + gap)
        a = D.box(x, 1.85, cw + (.18 if i < 3 else 0), 1.05, [NAVY, NAVY, NAVY, BLUE][i], MSO_SHAPE.PENTAGON if i < 3 else MSO_SHAPE.RECTANGLE, "Step")
        D._fill(a.text_frame, [when, f"**{verb}**"], 16, WHITE, margin=.12, anchor=MSO_ANCHOR.MIDDLE)
        D.box(x, 3.1, cw, 3.45, name="Card", radius=.03)
        bx = D.text(items, x + .2, 3.3, cw - .4, 3.1, 16, INK, name="Actions", after=10)
        for p in bx.text_frame.paragraphs:
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", "200000")
            pPr.set("indent", "-200000")
            etree.SubElement(pPr, qn("a:buFont"), typeface="Arial")
            etree.SubElement(pPr, qn("a:buChar"), char="•")

    # 11 trip-wires
    three = ["Mumbai", "Gurugram", "Hyderabad"]
    D.slide(f"One number per city says stop. Waiting costs ₹{round(v.cost_of_waiting, -3):,.0f} a week", "HYPOTHETICAL", "stop lines allow for normal weekly noise; waiting means charging ₹25 but keeping all 16 stores")
    D.table(["City", "Orders expected in 2 weeks", "Stop if below", "Demand needed to beat 4 stores", "Demand needed to beat closing"],
            [[c, f"{trip.orders_if_90_follow[c]:,.0f}", f"{trip.stop_below[c]:,.0f}", f"{100 * wait.retention_to_beat_waiting[c]:.0f}%", f"{100 * wait.retention_to_beat_closing[c]:.0f}%"] for c in three],
            M, 1.9, [2.1, 2.5, 2.1, 2.7, 2.73], .62, 18, lambda r, c: RED if c == 2 else None, [0, 1, 1, 1, 1], "Trip-wires", .75)
    D.box(M, 4.85, 5.9, 1.7)
    D.text(["**Why not pilot one city first?**", f"In Hyderabad and Gurugram two stores beat four even if only {100 * wait.retention_to_beat_waiting['Hyderabad']:.0f}% and {100 * wait.retention_to_beat_waiting['Gurugram']:.0f}% of demand follows. Keeping four costs about ₹28,500 a week in each."], M + .25, 5.02, 5.4, 1.4, 16, INK, name="Why now", after=3)
    D.box(M + 6.23, 4.85, 5.9, 1.7)
    D.text(["**What would change our mind**", "Orders under the red number, more than 10% of night orders later than 25 minutes, or finance booking refunds as a full loss."], M + 6.48, 5.02, 5.4, 1.4, 16, INK, name="What would change our mind", after=3)

    # 12 close
    D.slide("Three decisions for today", layout="dark", subtitle="")
    s = D.s
    for ph in list(s.placeholders):
        if "SUBTITLE" in str(ph.placeholder_format.type):
            ph._element.getparent().remove(ph._element)
    t = s.shapes.title
    t.left, t.top, t.width, t.height = Inches(M), Inches(.6), Inches(9.2), Inches(.9)
    D.box(11.55, .6, 1.18, 1.18, AMBER, MSO_SHAPE.OVAL, "Moon")
    D.box(11.24, .42, 1.13, 1.13, NAVY, MSO_SHAPE.OVAL, "Moon shadow")
    for i, (n, q, a) in enumerate([("1", "End free night delivery", f"₹25 for everyone. Free delivery needed a {v.lift_needed:.0f}% lift to pay; it delivered {v.lift:.0f}%."), ("2", f"Run {n_plan} night stores, not 16", "Bengaluru 4, Mumbai 3, Hyderabad 2, Gurugram 2, with a new delivery promise."),
                                   ("3", "Settle discounts and refunds with finance", "They decide whether the plan earns or loses.")]):
        y = 2.0 + i * 1.3
        c = D.box(M, y, .7, .7, AMBER, MSO_SHAPE.OVAL, "Number")
        D._fill(c.text_frame, n, 22, NAVY, True, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        D.text([f"**{q}**"], M + 1.0, y - .06, 10.8, .45, 24, WHITE, name="Decision")
        D.text(a, M + 1.0, y + .42, 10.8, .4, 18, SILVER, name="Reason")
    D.text(f"One command rebuilds every number from the raw file: python run_all.py  ·  {counts['tests']} tests  ·  {counts['pages']}-page dashboard  ·  {counts['ai_questions']}/{counts['ai_questions']} questions", M, 6.3, 11.5, .4, 15, SILVER, name="Proof")

    slides = D.prs.slides
    missing = [i for i in range(1, len(slides) + 1) if i not in say]
    if missing or len(say) != len(slides):
        raise RuntimeError(f"script and slides do not match: no text for slides {missing}, script covers {sorted(say)}")
    for i, sl in enumerate(slides, 1):
        sl.notes_slide.notes_text_frame.text = say[i]
    when = dt.datetime(2026, 12, 26)
    D.save(OUT, dict(title="Zippto Night Owl: are late-night orders making or losing money?", author="Zippto Night Owl project", subject="Decision briefing", created=when, modified=when, last_modified_by="run_all.py", keywords=""))
    if verbose:
        print(f"{OUT.name}: {len(slides)} slides, {OUT.stat().st_size / 1024:.0f} KB")
    return dict(slides=len(slides))


if __name__ == "__main__":
    build()
