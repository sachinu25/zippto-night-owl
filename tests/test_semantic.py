"""Rule-based parser: its SQL against an independent pandas recount, its margins against theory, and what it refuses to guess."""
import os

import numpy as np
import pandas as pd
import pytest

os.environ["ZIPPTO_FORCE_OFFLINE"] = "1"

from ai_assistant import assistant, related, semantic  # noqa: E402
from ai_assistant.assistant import ask, grounding_check  # noqa: E402
from ai_assistant.engine import run_query  # noqa: E402
from ai_assistant.guard import UnsafeSQL, validate  # noqa: E402
from src.config import BUNDLE_DIR, PROCESSED_DIR  # noqa: E402
from src.metrics.dashboard_bundle import cohort  # noqa: E402


@pytest.fixture(scope="module")
def orders():
    p = PROCESSED_DIR / "order_economics.parquet"
    if not p.exists():
        pytest.skip("needs the order rows, which are not published")
    o = pd.read_parquet(p)
    o["signup_cohort"], o["on_time"] = cohort(o.signup_date), o.on_time.astype(bool)
    return o


PANDAS = {
    "orders": len, "gmv": lambda d: d.gmv.sum(), "net_gmv": lambda d: d.gmv.sum() - d.refund_amount.sum(), "net_revenue": lambda d: d.net_revenue.sum(), "cm": lambda d: d.cm.sum(),
    "aov": lambda d: d.gmv.mean(), "cm_per_order": lambda d: d.cm.mean(), "variable_cm_per_order": lambda d: d.variable_cm.mean(), "net_revenue_per_order": lambda d: d.net_revenue.mean(),
    "rider_cost_per_order": lambda d: d.rider_cost.mean(), "store_cost_per_order": lambda d: d.store_cost_alloc.mean(), "fee_per_order": lambda d: d.delivery_fee.mean(),
    "refund_rate": lambda d: 100 * d.refund_amount.sum() / d.gmv.sum(), "refund_amount": lambda d: d.refund_amount.sum(), "refunded_orders": lambda d: 100 * (d.refund_amount > 0).mean(),
    "discount_rate": lambda d: 100 * d.discount.sum() / d.gmv.sum(), "discount_total": lambda d: d.discount.sum(), "promo_share": lambda d: 100 * (d.discount > 0).mean(),
    "on_time": lambda d: 100 * d.on_time.mean(), "late_rate": lambda d: 100 * (~d.on_time).mean(), "delivery_minutes": lambda d: d.delivered_minutes.mean(),
    "customers": lambda d: d.customer_id.nunique(), "orders_per_customer": lambda d: len(d) / d.customer_id.nunique(), "orders_per_day": lambda d: len(d) / d.order_date.nunique(),
    "cm_per_day": lambda d: d.cm.sum() / d.order_date.nunique(), "cm_pct": lambda d: 100 * d.cm.sum() / d.net_revenue.sum(),
    "night_share": lambda d: 100 * d.is_night.mean(), "repeat_rate": lambda d: 100 * (d.groupby("customer_id").size() >= 2).mean(),
}
WORDS = {"orders": "orders", "gmv": "gmv", "net_gmv": "net gmv", "net_revenue": "net revenue", "cm": "contribution margin", "aov": "average order value", "cm_per_order": "margin per order",
         "variable_cm_per_order": "margin per order before store cost", "net_revenue_per_order": "net revenue per order", "rider_cost_per_order": "rider cost per order", "store_cost_per_order": "store cost per order",
         "fee_per_order": "delivery fee per order", "refund_rate": "refund rate", "refund_amount": "refunded amount", "refunded_orders": "refunded orders", "discount_rate": "discount rate",
         "discount_total": "total discounts", "promo_share": "share of orders with a promo code", "on_time": "on-time rate", "late_rate": "late orders", "delivery_minutes": "delivery time", "customers": "number of customers",
         "orders_per_customer": "orders per customer", "orders_per_day": "orders per day", "cm_per_day": "margin per day", "cm_pct": "margin percentage", "night_share": "night share of orders", "repeat_rate": "repeat rate"}
KEY = {"city": ("by city", lambda o: o.city), "store": ("by store", lambda o: o.store_id), "week": ("by week", lambda o: o.week_num.astype(str)), "hour": ("by hour", lambda o: o.hour_ist.map("{:02d}:00".format)),
       "weekday": ("by weekday", lambda o: o.order_date.dt.strftime("%a")), "weekend": ("weekend vs weekday", lambda o: np.where(o.order_date.dt.day_of_week >= 5, "Weekend", "Weekday")),
       "tenure": ("by tenure", lambda o: o.signup_cohort.map({"<3m": "Under 3 months", "3-6m": "3-6 months", "6-12m": "6-12 months", "12m+": "Over a year"}))}


def test_every_order_metric_is_covered():
    assert set(PANDAS) == set(WORDS) == {k for k in semantic.METRICS if semantic.METRICS[k].source != "store_nights"}


@pytest.mark.parametrize("metric", list(PANDAS))
def test_metric_equals_pandas_recount(orders, metric):
    """Each metric by city in Mumbai-free words, by one time or customer breakdown, and under a filter."""
    launch = orders[orders.is_post_launch]
    dims = ["city", "tenure"] if metric == "repeat_rate" else ["city", "week", "weekday"] if metric == "night_share" else ["city", "store", "week", "hour", "weekday", "weekend", "tenure"]
    for dim in dims:
        phrase, key = KEY[dim]
        for extra, sub in [("", launch), (" at night", launch[launch.is_night]), (" at night in October", launch[launch.is_night & (launch.order_date.dt.month == 10)])]:
            if metric == "night_share" and extra:
                continue
            q = semantic.parse(f"{WORDS[metric]} {phrase}{extra}")
            assert (q.metric, q.dims, q.leftover) == (metric, [dim], []), f"{WORDS[metric]} {phrase}{extra} -> {q}"
            df = run_query(validate(semantic.build(q)[0]))
            got = df.iloc[1:].set_index(df.columns[0])[metric].sort_index()
            want = sub.groupby(np.asarray(key(sub))).apply(PANDAS[metric], include_groups=False).sort_index()
            assert list(got.index) == list(want.index)
            np.testing.assert_allclose(got.to_numpy(float), want.to_numpy(float), atol=.0051, rtol=1e-9)
            assert abs(float(df[metric].iloc[0]) - float(PANDAS[metric](sub))) <= .0051


def test_orders_per_store_night_equals_pandas():
    sn = pd.read_parquet(BUNDLE_DIR / "store_nights.parquet")
    df = run_query(validate(semantic.build(semantic.parse("orders per store-night by city"))[0]))
    want = sn.groupby(sn.city.astype(str)).n_orders.mean()
    np.testing.assert_allclose(df.iloc[1:].set_index("city").orders_per_store_night.sort_index(), want.sort_index(), atol=.0051)


def test_margin_of_a_ratio_matches_a_bootstrap(orders):
    d = orders[orders.is_post_launch & orders.is_night & (orders.city == "Mumbai")]
    df = run_query(validate(semantic.build(semantic.parse("refund rate by city at night"))[0])).set_index("city")
    x, y = d.refund_amount.to_numpy(), d.gmv.to_numpy()
    rng = np.random.default_rng(1)
    idx = rng.integers(0, len(d), (600, len(d)))
    boot = 1.96 * (100 * x[idx].sum(1) / y[idx].sum(1)).std()
    assert df.loc["Mumbai", "margin_95"] == pytest.approx(boot, rel=.12)


def test_noise_is_rarely_called_a_real_gap():
    """Two hundred comparisons of four groups with no true difference: the 'larger than chance' verdict should be rare."""
    rng = np.random.default_rng(7)
    false = 0
    for _ in range(200):
        g = rng.normal(100, 1, 4)
        hi, lo = (pd.Series(dict(v=v, margin_95=1.96)) for v in (g.max(), g.min()))
        false += bool(semantic._gap(hi, lo, 6))
    assert false / 200 <= .08


@pytest.mark.parametrize("question, word", [("refund rate for perishables in Mumbai", "perishables"), ("night orders excluding Mumbai", "excluding"), ("revenue except Hyderabad", "except"), ("orders not in Mumbai", "not"),
                                            ("margin per customer at night", "per customer"), ("stores with more than 40 orders", "40"), ("AOV for customers aged 25", "25"), ("how many orders today", "today"),
                                            ("refund rate in December", "december"), ("what will the refund rate be", "will")])
def test_unknown_words_are_asked_about_not_ignored(question, word):
    a = ask(question)
    assert a.status == "clarify" and a.data is None and a.sql is None
    assert f"'{word}'" in a.text


def test_follow_up_keeps_and_replaces_the_right_parts():
    a = ask("Refund rate by hour in Mumbai at night")
    b = ask("what about Hyderabad?", a.query)
    q = semantic.Query(**{k: b.query[k] for k in ("metric", "dims", "filters")})
    assert q.metric == "refund_rate" and q.dims == ["hour"] and "Hyderabad" in q.filters["city"][0] and "Mumbai" not in q.filters["city"][0]
    assert "Follow-up" in b.interpretation
    c = ask("now on-time rate by city", b.query)
    assert c.query["metric"] == "on_time" and c.query["dims"] == ["city"]


def test_per_day_is_a_rate_and_by_day_a_breakdown():
    assert semantic.parse("orders per day by city").metric == "orders_per_day"
    assert "period" in semantic.parse("orders per day by city at night").filters
    assert "period" in semantic.parse("orders per night by city").filters
    assert semantic.parse("orders by day of the week").dims == ["weekday"]
    assert semantic.parse("orders per day of the week").dims == ["weekday"]


def test_a_full_question_is_not_mistaken_for_a_follow_up():
    a = ask("Refund rate by hour in Mumbai at night")
    assert ask("Tell me about Gurugram", a.query).intent == "city_brief"
    assert ask("How do weekends compare?", a.query).status == "clarify"


def test_why_lines_add_up_to_the_gap(orders):
    a = ask("Why is Gurugram losing money at night?")
    t = a.data.set_index("line").gap
    assert t["margin per order"] == pytest.approx(t.drop("margin per order").sum(), abs=.03)
    n = orders[orders.is_post_launch & orders.is_night]
    want = n[n.city == "Gurugram"].cm.mean() - n[n.city != "Gurugram"].cm.mean()
    assert t["margin per order"] == pytest.approx(want, abs=.006)


def test_night_code_is_compared_with_night_orders_only():
    assert "night" in ask("average order value with NIGHT15").interpretation


def test_suggested_questions_are_all_understood():
    todo, seen = ["refund rate at night", "margin by store at night in Mumbai", "orders per store-night by city", "repeat rate by city", "orders per day by city", "margin per order by hour at night in Hyderabad", "delivery time by week"], set()
    while todo and len(seen) < 80:
        q = todo.pop(0)
        if q in seen:
            continue
        seen.add(q)
        a = ask(q)
        assert a.status == "answered", (q, a.text or a.error)
        todo += a.next_questions + (a.options if a.status == "clarify" else [])
    assert len(seen) > 30


def test_every_answer_is_grounded_and_checked():
    for q in ["Refund rate by city at night in October", "orders above INR 700 at night by city", "late orders between 1 and 3 am", "AOV weekend vs weekday", "Tell me about Mumbai"]:
        a = ask(q)
        assert a.status == "answered" and a.checks[1].startswith("Every number"), (q, a.checks)


def test_questions_finer_than_the_published_totals_are_declined_with_a_reason():
    for q, why in [("orders above INR 1000 at night by city", "INR 200, 400 and 700"), ("refund rate by store and hour in week 12", "fewer than 10 orders"), ("customers by store and week in October", "drop one")]:
        a = ask(q)
        assert a.status != "answered" and a.data is None and why in (a.text or "") + (a.error or ""), (q, a.status, a.text, a.error)


def test_cards_come_from_the_facts_table_and_related_questions_are_answered():
    facts = pd.read_csv(BUNDLE_DIR / "facts.csv").set_index("fact")
    assert set(related.SHORT) <= set(facts.index)
    questions = set()
    for name, (keys, qs) in related.RELATED.items():
        assert set(keys) <= set(facts.index), name
        assert all(c["note"].split(" · ")[0] == facts.evidence[k] for c, k in zip(related.cards(keys), keys))
        questions |= set(qs)
    for q in sorted(questions):
        a = ask(q)
        assert a.status == "answered" and a.next_questions, (q, a.status, a.text or a.error)


# ------------------------------------------------------------------ guard: identifiers cannot leak in disguise
@pytest.mark.parametrize("sql", ["SELECT CAST(customer_id AS VARCHAR) AS c FROM orders", "WITH c AS (SELECT customer_id AS x FROM orders) SELECT x FROM c", "SELECT MAX(order_id) AS m FROM orders",
                                 "SELECT SUM(gmv) AS s FROM orders GROUP BY customer_id", "SELECT SUM(gmv) AS s FROM orders WHERE customer_id = 7", "SELECT city FROM orders, experiment_users"])
def test_identifier_and_cost_rules(sql, with_order_rows):
    with pytest.raises(UnsafeSQL):
        validate(sql)


@pytest.mark.parametrize("sql", ["SELECT COUNT(DISTINCT customer_id) AS c FROM orders", "WITH c AS (SELECT customer_id, COUNT(*) AS n FROM orders GROUP BY 1) SELECT AVG(n) AS a FROM c",
                                 "SELECT a.city, COUNT(*) AS n FROM orders a JOIN experiment_users b ON a.customer_id = b.customer_id GROUP BY a.city"])
def test_legitimate_uses_of_identifiers_still_work(sql, with_order_rows):
    assert validate(sql)


# ------------------------------------------------------------------ LLM mode with a mocked model
def _mock(monkeypatch, sql, *answers):
    monkeypatch.setattr(assistant, "llm_available", lambda: True)
    left = list(answers)

    def fake(system, user, schema):
        if "answer" in schema["properties"]:
            return {"answer": left.pop(0) if len(left) > 1 else left[0], "caveats": ""}
        return {"sql": sql, "chart_type": "table", "x": "", "y": "", "interpretation": "", "assumptions": "", "is_fee_what_if": False, "fee_inr": 0}
    monkeypatch.setattr(assistant, "_call_model", fake)


REFUND = "SELECT city, ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate FROM orders_by_city_launch_hour_group WHERE is_post_launch AND is_night GROUP BY city"


def test_llm_text_with_invented_numbers_is_withheld(monkeypatch):
    _mock(monkeypatch, REFUND, "Mumbai refunds 9.75% of GMV.", "Mumbai refunds 8.88% of GMV.")
    a = ask("refund rate by city at night")
    assert "withheld" in a.text and "8.88" not in a.text and a.data is not None and a.warnings


def test_llm_gets_one_chance_to_correct_its_text(monkeypatch):
    _mock(monkeypatch, REFUND, "Mumbai refunds 9.75% of GMV.", "Mumbai refunds 2.82% of GMV.")
    a = ask("refund rate by city at night")
    assert a.text == "Mumbai refunds 2.82% of GMV." and not a.warnings


def test_llm_answer_is_cross_checked_against_the_rule_based_query(monkeypatch):
    _mock(monkeypatch, REFUND, "See the table.")
    assert any("gives the same numbers" in c for c in ask("refund rate by city at night").checks)
    _mock(monkeypatch, REFUND.replace(" AND is_night", ""), "See the table.")          # forgot the night filter
    assert any("different numbers" in w for w in ask("refund rate by city at night").warnings)


def test_grounding_ignores_clock_times_but_not_figures():
    df = pd.DataFrame({"v": [1.5]})
    assert grounding_check("From 00:00 to 03:59 on 28 Sep 2026", df) == []
    assert grounding_check("a loss of 2,026 and 59.5", df) == ["2,026", "59.5"]
