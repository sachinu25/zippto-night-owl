"""Regression tests for the decision-intelligence upgrade: intelligence engine, recommendations,
advanced experiment, customer intelligence, forecasting, what-if levers and presets, validation
framework (incl. a negative test on corrupted data) and the Power BI measure emulation."""
import json

import numpy as np
import pandas as pd
import pytest

from tests.conftest import P, ROOT, _need

T = ROOT / "reports" / "tables"


def _csv(name):
    _need(T / name)
    return pd.read_csv(T / name)


# ----------------------------------------------------------------------------- intelligence engine
def test_store_breakeven_reconciles_to_q06(answers):
    sbe = _csv("intel_store_breakeven.csv")
    assert len(sbe) == 16
    assert sbe.night_cm.sum() == pytest.approx(answers["q06_cm_total_night"], abs=0.01)
    assert (sbe.night_cm < 0).sum() == 15
    # break-even orders = store cost / variable CM per order
    assert np.allclose(sbe.break_even_orders, 2300 / sbe.vcm_po)


def test_intel_summary_consistent():
    s = json.loads((T / "intel_summary.json").read_text())
    assert s["break_even_orders_paid"] < s["break_even_orders_blended"]
    assert 0 < s["night_fixed_share_of_cost"] < 1
    assert s["customer_value"]["top10_share_pct"] > 10


def test_city_hour_grid_complete():
    ch = _csv("intel_city_hour.csv")
    assert set(ch.city) == {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}
    # the service takes no orders 04:00-05:59 IST, so each city has the other 22 hours, all four night hours included
    assert ch.groupby("city").hour_ist.apply(set).apply(lambda h: h == set(range(24)) - {4, 5}).all()


# ----------------------------------------------------------------------------- recommendations and presets
def test_recommendations_valid():
    r = _csv("city_recommendations.csv")
    assert set(r.category) <= {"Expand", "Optimize", "Maintain", "Restrict"}
    assert set(r.confidence) <= {"High", "Medium", "Low"}
    opt = r[r.category == "Optimize"]
    # an Optimize plan must be profitable in the base case and needs a retention break-even below 100%
    assert (opt.cm_recommended_base > 0).all() and (opt.retention_break_even < 1).all()
    # thin retention margin -> Low confidence
    assert (r.loc[r.retention_break_even > 0.85, "confidence"] == "Low").all()


def test_presets_follow_recommendation_engine():
    from src.bonus.whatif import PRESET_PLAN
    r = _csv("city_recommendations.csv")
    rec = {c: int(n) for c, n in zip(r.city, r.recommended_night_stores) if int(n) != 4}
    assert PRESET_PLAN["stores"] == rec
    p = _csv("whatif_presets.csv").set_index("scenario")
    assert p.loc["Base case", "cm"] == pytest.approx(r.cm_recommended_base.sum(), abs=1)
    assert p.loc["Conservative", "cm"] < p.loc["Base case", "cm"] < p.loc["Optimistic", "cm"]
    assert (p.kind == "HYPOTHETICAL").sum() == 3 and (p.kind == "OBSERVED").sum() == 1


@pytest.fixture(scope="module")
def base():
    _need(P / "order_economics.parquet")
    from src.bonus.whatif import baseline_inputs
    return baseline_inputs()


def test_whatif_new_levers(base):
    from src.bonus.whatif import Scenario, simulate
    b = simulate(Scenario(share_free=0.0, lift_basis="steady"), base).set_index("city").loc["TOTAL"]
    p = simulate(Scenario(share_free=0.0, lift_basis="steady", packaging_cost=10.0), base).set_index("city").loc["TOTAL"]
    assert b.cm - p.cm == pytest.approx(3.0 * b.night_orders, rel=1e-9)        # +INR 3 packaging per order
    h = simulate(Scenario(share_free=0.0, lift_basis="steady", customer_retention_pct=50.0), base).set_index("city").loc["TOTAL"]
    assert h.night_orders == pytest.approx(b.night_orders / 2, rel=1e-9)
    d = simulate(Scenario(share_free=0.0, lift_basis="steady", discount_pct_of_gmv=10.0), base).set_index("city").loc["TOTAL"]
    assert d.cm < b.cm
    assert b.total_operating_cost == pytest.approx(b.rider_cost + b.packaging_cost + b.store_cost)


def test_retention_break_even_gives_zero_cm(base):
    from src.bonus.whatif import Scenario, retention_break_even, simulate
    r = retention_break_even("Hyderabad", base, stores=2)
    cm = simulate(Scenario(share_free=0.0, lift_basis="steady", stores={"Hyderabad": 2}, demand_retention=r),
                  base).set_index("city").loc["Hyderabad", "cm"]
    assert abs(cm) < 1.0


# ----------------------------------------------------------------------------- advanced experiment
def test_hte_holm_and_labels():
    h = _csv("experiment_hte.csv")
    assert {"city", "tenure_cohort"} <= set(h.dimension)
    assert (h.p_holm_within_metric >= h.p_value - 1e-12).all()
    assert h.evidence.str.contains("Exploratory").all()


def test_evidence_ledger_separates_causal_from_descriptive():
    e = _csv("experiment_evidence.csv")
    assert e.evidence_type.str.contains("Causal").any()
    assert e.evidence_type.str.contains("Descriptive|Observational|Correlation", case=False).any()


def test_experiment_integrity():
    c = _csv("experiment_contamination.csv")
    assert len(c) > 0
    adv = json.loads((T / "experiment_advanced.json").read_text())
    assert adv  # written and parseable


# ----------------------------------------------------------------------------- customers
def test_segments_validated_on_holdout():
    s = json.loads((T / "cust_summary.json").read_text())
    v = _csv("cust_segment_validation.csv")
    assert set(s["validated_segments"]) <= set(v.segment)
    assert not set(s["validated_segments"]) & set(s["not_validated"])
    # only segments whose hold-out test passed after Holm can be called validated
    ok = v[v.validated.astype(str) == "True"]
    assert (ok.p_holm < 0.05).all()
    assert s["best_silhouette"] < 0.5   # weak cluster structure -> rules, not clusters


# ----------------------------------------------------------------------------- forecasting
def test_forecast_no_leakage_and_labelled():
    f = _csv("forecast_28d.csv")
    h = _csv("forecast_history.csv")
    assert pd.to_datetime(f.date).min() > pd.to_datetime(h.date).max()
    assert (f.label == "FORECAST").all()
    assert (f.lo95 >= 0).all() and (f.lo95 <= f.forecast).all() and (f.forecast <= f.hi95).all()


def test_forecast_backtest_quality():
    s = json.loads((T / "forecast_summary.json").read_text())
    tot = s["Total"]
    best = tot["scores"][tot["best_model"]]
    assert best["WAPE"] <= tot["scores"]["seasonal_naive"]["WAPE"]
    cov = best.get("interval_coverage")
    if cov:
        assert 0.7 <= cov["coverage95"] <= 1.0
    assert abs(best["bias_pct"]) < 5


def test_hourly_forecast_coherent_with_daily():
    hf = _csv("forecast_hourly_28d.csv")
    f = _csv("forecast_28d.csv")
    daily = f[f.series == "Total"].set_index("date").forecast
    hourly = hf.groupby("date").forecast.sum()
    assert np.allclose(hourly.reindex(daily.index), daily, rtol=1e-6)
    assert set(hf.hour) == {0, 1, 2, 3}


# ----------------------------------------------------------------------------- validation framework
def test_validation_framework_catches_corruption():
    _need(P / "orders_clean.parquet")
    from src.validation.checks import _load, evaluate
    d = _load()
    clean = {r["check"]: r["passed"] for r in evaluate(d)}
    assert all(v for k, v in clean.items() if "thin" not in k)
    bad = dict(d)
    o = d["orders"].copy()
    o = pd.concat([o, o.head(1)], ignore_index=True)                        # duplicate order_id
    first_night = o.index[o.is_night].min()
    o.loc[first_night, "is_night"] = False                                  # inconsistent night flag
    bad["orders"] = o
    res = {r["check"]: r["passed"] for r in evaluate(bad)}
    assert res["order_id is unique"] is False
    assert res["is_night == IST hour < 4"] is False


# ----------------------------------------------------------------------------- Power BI
def test_powerbi_measures_match_sql_and_python():
    _need(ROOT / "powerbi" / "data" / "FactOrders.parquet")
    from src.config import PROCESSED_DIR
    _need(PROCESSED_DIR / "order_economics.parquet")   # independent re-computation needs the cleaned data
    _need(T / "answers.json")
    from powerbi.validate_measures import run
    df = run(write=False)
    assert len(df) >= 60
    assert (df.status == "PASS").all(), df[df.status != "PASS"].to_dict("records")
