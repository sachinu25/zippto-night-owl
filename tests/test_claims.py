"""The documents and the slides against the tables: do they agree, and would the check notice if they did not?"""
import json
import random
import re
import zipfile
from collections import defaultdict

import pandas as pd
import pytest

from src.config import REPORTS_DIR, ROOT
from src.validation import claims


@pytest.fixture(scope="module")
def sources():
    return claims.pool(), claims.ledger()


def _status(sentence, sources):
    return [claims.source(g, *sources)[0] for g in claims.figures(sentence)]


def test_every_figure_in_the_documents_and_slides_has_a_source():
    t = claims.run(verbose=False, write=False)
    bad = t[t.status == "UNMATCHED"]
    assert bad.empty, bad[["document", "figure", "context"]].to_string()
    assert {*claims.DOCS, claims.DECK, "dashboard/app.py", "src/reporting/build_report.py"} <= set(t.document) and len(t) > 800


def test_a_wrong_figure_is_noticed(sources):
    """Change every checked figure by 3 to 25% and count how often the check objects. This is its measured power, not a guess."""
    rnd, caught = random.Random(1), defaultdict(list)
    for doc in claims.DOCS:
        for g in filter(claims.checked, claims.figures(claims.words((ROOT / doc).read_text(encoding="utf-8")))):
            x, dec = float(g["num"].replace(",", "")), len(g["num"].split(".")[1]) if "." in g["num"] else 0
            for _ in range(4):
                s = f"{x * (1 + rnd.choice([-1, 1]) * rnd.uniform(.03, .25)):.{dec}f}"
                if s != f"{x:.{dec}f}":
                    caught[min(len(re.sub(r"\D", "", g["num"]).lstrip("0")), 5)].append(claims.source({**g, "num": s}, *sources)[0] == "UNMATCHED")
    every = [c for v in caught.values() for c in v]
    assert len(every) > 1200 and sum(every) / len(every) >= .94
    assert all(sum(v) / len(v) >= .85 for v in caught.values()), {k: sum(v) / len(v) for k, v in caught.items()}


@pytest.mark.parametrize("right, wrong", [
    ("Night orders lose −₹21.52 per order at night.", "Night orders lose −₹21.94 per order at night."),
    ("Free delivery gave a lift of 14.85%.", "Free delivery gave a lift of 14.95%."),
    ("Break-even needs 47.2 orders; the average store gets 32.7.", "Break-even needs 42.7 orders; the average store gets 37.2."),
    ("The plan makes +₹1.70 lakh.", "The plan makes +₹1.90 lakh."),
    ("Waiting in Mumbai costs ₹9,762 a week.", "Waiting in Mumbai costs ₹9,672 a week."),
])
def test_known_sentences(right, wrong, sources):
    assert "UNMATCHED" not in _status(right, sources)
    assert "UNMATCHED" in _status(wrong, sources)


def test_a_right_number_with_the_wrong_meaning_is_noticed(sources):
    assert _status("The refund rate is 80.3%.", sources) == ["UNMATCHED"]          # 80.3% is the on-time rate
    assert _status("Riders cost ₹2,300 each.", sources) == ["UNMATCHED"]           # ₹2,300 is the store


def test_deck_has_a_script_native_charts_and_alt_text():
    from src.reporting.build_deck import script
    say = script()
    with zipfile.ZipFile(ROOT / claims.DECK) as z:
        slides = sorted(n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        assert len(slides) == len(say) == json.loads((REPORTS_DIR / "project_counts.json").read_text(encoding="utf-8"))["slides"]
        assert not [n for n in z.namelist() if n.startswith("ppt/media/")]          # charts are charts, not pictures
        charts = 0
        for n in slides:
            x = z.read(n).decode("utf-8")
            frames = re.findall(r"<p:graphicFrame>.*?</p:graphicFrame>", x, re.S)
            for fr in (f for f in frames if "drawingml/2006/chart" in f):
                charts += 1
                assert re.search(r'<p:cNvPr [^>]*descr="[^"]{20,}"', fr), n
            assert 'type="title"' in x or 'type="ctrTitle"' in x, n
        notes = " ".join("".join(re.findall(r"<a:t>([^<]*)</a:t>", z.read(n).decode("utf-8"))) for n in z.namelist() if n.startswith("ppt/notesSlides/notesSlide"))
    assert charts >= 8
    for text in say.values():
        assert text.split("\n")[0][:60].replace("&", "&amp;") in notes


def test_claims_file_is_current():
    saved = pd.read_csv(REPORTS_DIR / "claims_check.csv")
    assert not (saved.status == "UNMATCHED").any() and set(saved.document) >= {*claims.DOCS, claims.DECK}


def test_numbers_typed_into_code_are_read_but_computed_ones_are_not(tmp_path):
    f = tmp_path / "typed.py"
    f.write_text('def g(x):\n    """Docstring with 12.34% is ignored."""\n    q = "SELECT 77.77 AS x FROM orders WHERE y > 5"\n    return f"Refund rate is {x:.1f}% against a typed 9.99% here", q\n', encoding="utf-8")
    text = " ".join(claims.typed_text(str(f)))
    assert "9.99%" in text and "12.34" not in text and "77.77" not in text and ".1f" not in text
