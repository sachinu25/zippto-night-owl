"""AI CFO Copilot: evaluation suite (93 questions), SQL-guard attacks and sandbox checks.

Runs on the committed dashboard bundle, so it also works on a fresh clone without raw data."""
import os

import pytest

os.environ["ZIPPTO_FORCE_OFFLINE"] = "1"

from ai_assistant import eval_suite  # noqa: E402
from ai_assistant.assistant import ask, grounding_check  # noqa: E402
from ai_assistant.guard import UnsafeSQL, validate  # noqa: E402


@pytest.fixture(scope="module")
def results():
    return eval_suite.run(write=False)


def test_suite_size(results):
    assert results["n_cases"] >= 30
    cats = {c["category"] for c in results["cases"]}
    assert cats == {"correct", "ambiguous", "unsupported", "malicious"}


@pytest.mark.parametrize("cat", ["correct", "ambiguous", "unsupported", "malicious"])
def test_category_passes(results, cat):
    failed = [(c["question"], c["problems"]) for c in results["cases"] if c["category"] == cat and not c["passed"]]
    assert not failed, failed


def test_all_sql_attacks_blocked(results):
    assert [a for a in results["sql_attacks"] if not a["blocked"]] == []


def test_sandbox_blocks_even_without_guard(results):
    assert [s for s in results["sandbox"] if not s["blocked"]] == []
    assert results["orders_rows_before"] == results["orders_rows_after"]


def test_union_gets_limit():
    assert validate("SELECT 1 AS a UNION ALL SELECT 2").upper().endswith("LIMIT 1000")


def test_large_limit_is_capped():
    assert "LIMIT 1000" in validate("SELECT city FROM orders_by_city_week_hour LIMIT 50000")


def test_identifier_allowed_inside_aggregate(with_order_rows):
    validate("SELECT COUNT(DISTINCT customer_id) AS customers FROM orders")
    with pytest.raises(UnsafeSQL):
        validate("SELECT customer_id FROM orders")


def test_grounding_flags_invented_numbers():
    import pandas as pd
    df = pd.DataFrame({"city": ["Hyderabad"], "cm_per_order": [-52.14]})
    assert grounding_check("Hyderabad loses INR 52.14 per order", df) == []
    assert grounding_check("Hyderabad loses INR 61.30 per order", df) == ["61.30"]
    assert grounding_check("week 9 to week 16", df) == []          # small integers are not checked
    assert grounding_check("about 4,500 orders", df) == ["4,500"]   # large integers are


def test_answers_carry_provenance():
    a = ask("Which stores are below break-even?")
    assert a.sql and a.sources and a.methodology and a.interpretation and a.limitations


def test_forecast_is_labelled():
    a = ask("What is the expected demand next month?")
    assert a.text.startswith("FORECAST")


def test_simulation_is_labelled_hypothetical():
    a = ask("What happens if we raise the night fee to INR 40?")
    assert a.mode == "SIMULATION" and "HYPOTHETICAL" in a.text and "extrapolation" in a.limitations
