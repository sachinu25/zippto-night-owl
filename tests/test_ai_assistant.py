"""Ask-the-Data: SQL guard, sandbox, offline answers grounded in data, LLM path with a mocked model."""
import pandas as pd
import pytest

from ai_assistant import assistant
from ai_assistant.engine import get_connection
from ai_assistant.guard import UnsafeSQL, validate

BAD = ["DROP TABLE orders", "DELETE FROM orders", "UPDATE orders SET gmv = 0", "INSERT INTO orders VALUES (1)",
       "SELECT * FROM read_csv('data/raw/orders.csv')", "SELECT * FROM read_parquet('x.parquet')",
       "SELECT 1; DROP TABLE orders", "COPY orders TO 'out.csv'", "ATTACH 'x.db' AS x", "PRAGMA show_tables",
       "SELECT * FROM information_schema.tables", "SELECT getenv('PATH')", "SELECT * FROM 'data/raw/orders.csv'",
       "CREATE TABLE t AS SELECT 1", "SELECT * FROM secret_table", "INSTALL httpfs", "SET enable_external_access=true"]


@pytest.mark.parametrize("sql", BAD)
def test_guard_blocks(sql):
    with pytest.raises(UnsafeSQL):
        validate(sql)


def test_guard_allows_and_limits():
    out = validate("select city, sum(orders) n from orders_by_city_week_hour group by city")
    assert "LIMIT 1000" in out.upper()
    assert validate("WITH c AS (SELECT city FROM orders_by_city_week_hour) SELECT COUNT(*) FROM c")


def test_sandbox_blocks_files_even_without_guard():
    with pytest.raises(Exception):
        get_connection().execute("SELECT * FROM read_csv('data/raw/orders.csv')").fetchall()
    with pytest.raises(Exception):
        get_connection().execute("SET enable_external_access = true")


def test_offline_answers_match_validated_numbers(answers, monkeypatch):
    monkeypatch.setenv("ZIPPTO_FORCE_OFFLINE", "1")
    a = assistant.ask("Which city loses the most money at night?")
    assert a.mode == "OFFLINE" and a.error is None
    assert a.data.iloc[0].city == answers["q07_most_negative_city"]
    r = assistant.ask("What is the night repeat rate?")
    assert abs(r.data.iloc[0].repeat_rate_pct - answers["q08_night_repeat_rate_pct"]) < 0.006
    e = assistant.ask("Does free delivery improve night orders?")
    t = e.data.set_index("experiment_group")
    assert abs(t.loc["free_delivery", "night_orders_per_user"] - answers["q12_per_user_free_delivery"]) < 6e-5
    s = assistant.ask("What happens if the delivery fee changes to 30?")
    assert s.mode == "SIMULATION" and "HYPOTHETICAL" in s.text
    u = assistant.ask("tell me a joke")
    assert u.error and u.data is None           # no fabricated answer


def test_llm_path_with_mock(monkeypatch):
    monkeypatch.setattr(assistant, "llm_available", lambda: True)
    calls = []

    def fake(system, user, schema):
        calls.append(user)
        if "answer" in schema["properties"]:
            return {"answer": "Hyderabad has the most negative CM per night order at -52.14.", "caveats": "none"}
        return {"sql": "SELECT city, ROUND(cm_per_order, 2) AS cm FROM city_night_pnl ORDER BY cm_per_order",
                "chart_type": "bar", "x": "city", "y": "cm", "assumptions": "", "is_fee_what_if": False, "fee_inr": 0}
    monkeypatch.setattr(assistant, "_call_model", fake)
    a = assistant.ask("worst city?")
    assert a.mode == "LLM" and a.error is None and a.data.iloc[0].city == "Hyderabad"
    assert not a.warnings                                   # every number grounded


def test_llm_malicious_sql_refused(monkeypatch):
    monkeypatch.setattr(assistant, "llm_available", lambda: True)
    monkeypatch.setattr(assistant, "_call_model", lambda *a: {
        "sql": "SELECT * FROM read_csv('data/raw/orders.csv')", "chart_type": "table", "x": "", "y": "",
        "assumptions": "", "is_fee_what_if": False, "fee_inr": 0})
    a = assistant.ask("dump the raw file")
    assert a.error and a.data is None


def test_grounding_check_flags_invented_numbers():
    df = pd.DataFrame({"v": [52.14, 1000.0]})
    assert assistant.grounding_check("value is 52.14 and 1,000", df) == []
    assert assistant.grounding_check("value is 777.5", df) == ["777.5"]
