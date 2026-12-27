"""Decision risk engine: ties to the simulator, behaves as the economics says, and is reproducible."""
import json

import numpy as np
import pandas as pd
import pytest

from src.config import CITIES, TABLES_DIR


@pytest.fixture(scope="module")
def engine():
    pytest.importorskip("pyarrow")
    from src.config import PROCESSED_DIR
    if not (PROCESSED_DIR / "order_economics.parquet").exists():
        pytest.skip("needs the processed data (run `python run_all.py`)")
    from src.decision import risk
    inp = risk.city_inputs()
    return risk, inp, risk.bootstrap(inp, n_boot=200)


def _csv(name):
    return pd.read_csv(TABLES_DIR / name)


def test_point_estimate_equals_simulator(engine):
    risk, inp, boot = engine
    presets = _csv("whatif_presets.csv").set_index("scenario")
    assert risk.plan_total(boot) == pytest.approx(presets.loc["Base case", "cm"], abs=0.01)
    rec = _csv("city_recommendations.csv").set_index("city")
    for c in CITIES:
        assert risk.cm(boot[c]["point"], risk.PLAN[c], 0.9) == pytest.approx(rec.loc[c, "cm_recommended_base"], abs=0.01)


def test_plan_does_not_depend_on_free_delivery_lift(engine):
    from src.bonus.whatif import PRESET_PLAN, Scenario, baseline_inputs, simulate
    base = baseline_inputs()
    kw = {**PRESET_PLAN, "share_free": 0.0}
    out = [simulate(Scenario(**{**kw, "lift_basis": b}), base).set_index("city").cm.loc[CITIES].sum() for b in ("full", "steady")]
    assert out[0] == pytest.approx(out[1], abs=0.01)


def test_refund_treatments_are_ordered_and_match_the_economics(engine):
    risk, inp, boot = engine
    a, b, c = (float(risk.plan_total(boot, refund=r)) for r in ("none", "margin", "full"))
    assert a > b > c
    assert c < 0 < b            # the finding every document quotes


def test_retention_thresholds_are_indifference_points(engine):
    risk, inp, boot = engine
    for c in [c for c in CITIES if risk.PLAN[c] < 4]:
        u, k = boot[c]["point"], risk.PLAN[c]
        r = risk.retention_to_beat_waiting(u, k)
        assert risk.cm(u, k, r) == pytest.approx(float(risk.cm(u, 4)), abs=0.01)
        b = risk.break_even_retention(u, k)
        assert risk.cm(u, k, b) == pytest.approx(max(0.0, float(risk.cm(u, 4))), abs=0.01)


def test_recommendation_engine_and_risk_engine_share_thresholds():
    rec = _csv("city_recommendations.csv").set_index("city")
    w = _csv("decision_cost_of_waiting.csv").query("refund_treatment == 'none'").set_index("city")
    for c in w.index:
        assert rec.loc[c, "retention_to_beat_waiting"] == pytest.approx(w.loc[c, "retention_to_beat_waiting"], abs=1e-6)
        assert rec.loc[c, "retention_break_even"] == pytest.approx(w.loc[c, "retention_to_beat_closing"], abs=1e-6)


def test_never_recommends_a_load_nobody_has_observed():
    o = _csv("decision_city_options.csv")
    assert o.loc[o.recommended, "load_observed"].all()
    assert o.loc[o.best_point, "load_observed"].all()
    assert (o.loc[~o.load_observed, "orders_per_store_night"] > o.busiest_city_average_load.iloc[0]).all()


def test_plan_is_best_feasible_option_on_the_official_margin():
    o = _csv("decision_city_options.csv").query("refund_treatment == 'none'")
    assert (o[o.best_point].set_index("city").stores == o[o.recommended].set_index("city").stores).all()


def test_intervals_contain_point_and_probabilities_are_valid():
    o = _csv("decision_city_options.csv")
    assert ((o.cm_lo95 <= o.cm) & (o.cm <= o.cm_hi95)).all()
    for f, c in [("decision_monte_carlo.csv", "p_positive"), ("pilot_rules.csv", "p_wrong"), ("pilot_rules.csv", "p_stop")]:
        assert _csv(f)[c].between(0, 1).all()
    v = _csv("decision_value_of_information.csv")
    assert (v.evpi_8wk >= 0).all()


def test_cumulative_rule_stops_wrongly_less_often_than_two_bad_weeks():
    r = _csv("pilot_rules.csv").query("true_retention.str.startswith('as assumed')", engine="python")
    p = r.assign(rule=np.where(r.rule.str.startswith("Cumulative"), "cum", "two")).pivot(index="city", columns="rule", values="p_wrong")
    assert (p.cum <= p.two).all()


def test_bootstrap_is_reproducible(engine):
    risk, inp, boot = engine
    again = risk.bootstrap(inp, n_boot=200)
    for c in CITIES:
        assert np.array_equal(boot[c]["draws"]["orders"], again[c]["draws"]["orders"])


def test_summary_matches_tables():
    s = json.loads((TABLES_DIR / "decision_risk_summary.json").read_text())
    t = _csv("decision_plan_total.csv").set_index("refund_treatment")
    assert s["plan_cm"] == pytest.approx(t.loc["none", "cm"], abs=0.01)
    assert s["plan_cm_refund_full"] == pytest.approx(t.loc["full", "cm"], abs=0.01)
    assert _csv("decision_city_options.csv").query("recommended and refund_treatment == 'none'").cm.sum() == pytest.approx(s["plan_cm"], abs=0.01)
