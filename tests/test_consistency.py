"""The report, the memo (page and PDF), the slides, the README and the dashboard must state the same loss, plan, assumptions and accounting."""
import re
import zipfile

import pandas as pd
import pytest

from src.config import REPORTS_DIR, ROOT, TABLES_DIR

F = pd.read_csv(TABLES_DIR / "facts.csv").set_index("fact").value
FOLLOW = pd.read_csv(TABLES_DIR / "whatif_demand_follow.csv").set_index("demand_that_follows_pct").plan_cm


def _flat(s):
    return re.sub(r"\s+", " ", s.replace("\u2212", "-").replace("\u2013", "-").replace("\xa0", " ").replace("**", "").replace("lakh", "L"))


def _pdf(name):
    q = pytest.importorskip("pypdfium2")
    d = q.PdfDocument(REPORTS_DIR / name)
    return " ".join(d[i].get_textpage().get_text_range() for i in range(len(d)))


def _deck():
    with zipfile.ZipFile(REPORTS_DIR / "Zippto_Night_Owl_Deck.pptx") as z:
        text = [t for n in z.namelist() if re.fullmatch(r"ppt/(slides/slide|notesSlides/notesSlide)\d+\.xml", n) for t in re.findall(r"<a:t>([^<]*)</a:t>", z.read(n).decode("utf-8"))]
        bars = [float(v) for n in z.namelist() if n.startswith("ppt/charts/chart") for v in re.findall(r"<c:v>(-?\d+\.\d+)</c:v>", z.read(n).decode("utf-8"))]
    return " ".join(text + [lakh(v) for v in bars if abs(v) > 1000])               # chart labels are drawn from these values


def _dashboard():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=120).run()
    return " ".join(m.value for m in at.markdown)


@pytest.fixture(scope="module")
def pieces():
    return {k: _flat(v) for k, v in dict(readme=(ROOT / "README.md").read_text(encoding="utf-8"), memo=(ROOT / "docs" / "CFO_MEMO.md").read_text(encoding="utf-8"), memo_pdf=_pdf("Zippto_Night_Owl_CFO_Memo.pdf"),
                                         report=_pdf("Zippto_Night_Owl_Final_Report.pdf"), slides=_deck(), dashboard=_dashboard()).items()}


def lakh(x, sign=True):
    return f"{'-' if x < 0 else '+' if sign else ''}₹{abs(x) / 1e5:.2f} L"


ALL = ("readme", "memo", "memo_pdf", "report", "slides", "dashboard")
WANT = [
    ("night loss", lambda: lakh(-631513.43, False), ALL), ("plan", lambda: lakh(F["plan_cm"]), ALL), ("conservative case", lambda: lakh(F["plan_conservative"]), ALL), ("optimistic case", lambda: lakh(F["plan_optimistic"], False), ALL),
    ("break-even share of demand", lambda: f"{F['retention_needed']:.0f}%", ALL), ("assumed share of demand", lambda: "90%", ALL),
    ("plan if 80% follow", lambda: lakh(FOLLOW[80], False), ("readme", "memo", "memo_pdf", "report")), ("plan if 80% follow, in rupees", lambda: f"₹{FOLLOW[80]:,.0f}", ("dashboard",)),
    ("refunds written off", lambda: lakh(F["plan_refund_full"]), ("readme", "memo", "memo_pdf", "report", "slides")), ("discounts paid in full", lambda: lakh(F["plan_discount_full"]), ("readme", "memo", "memo_pdf", "report", "slides")),
    ("loss per night order", lambda: "-₹21.52", ALL),
]


@pytest.mark.parametrize("name, value, where", WANT, ids=[w[0] for w in WANT])
def test_same_figure_everywhere(pieces, name, value, where):
    v = value()
    missing = [k for k in where if v not in pieces[k] and v.lstrip("+") not in pieces[k]]
    assert not missing, f"{name} {v} is missing in {missing}"


def test_the_assumption_is_called_an_assumption_everywhere(pieces):
    for k, t in pieces.items():
        assert re.search(r"(nobody has (ever )?measured|judgement, not a (finding|measurement)|No night store has ever closed)", t, re.I), k


def test_same_recommendation_everywhere(pieces):
    rec = pd.read_csv(TABLES_DIR / "city_recommendations.csv").set_index("city").recommended_night_stores
    assert rec.to_dict() == {"Bengaluru": 4, "Mumbai": 3, "Gurugram": 2, "Hyderabad": 2} and rec.sum() == 11
    for k, t in pieces.items():
        assert re.search(r"\b11\b (of 16 )?(night )?stores|11 of 16", t) or re.search(r"3 in Mumbai|Mumbai to 3", t), k
        assert re.search(r"₹25", t), k


def test_synthetic_data_is_never_mixed_in():
    for p in [*(ROOT / "dashboard" / "data").iterdir(), *TABLES_DIR.iterdir()]:
        if p.suffix in (".csv", ".json"):
            assert "DEMO-" not in p.read_text(encoding="utf-8"), p.name
