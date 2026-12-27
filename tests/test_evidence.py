"""Evidence engines: portability, margin drivers, churn, experiment robustness, forecast validation.

Synthetic tests plant a known truth and check that the method finds it (or correctly finds nothing). They need no data files.
Table tests check that published tables agree with each other and with the simulator.
"""
import json

import numpy as np
import pandas as pd
import pytest

from src.config import CITIES, PROCESSED_DIR, TABLES_DIR


def _csv(name):
    p = TABLES_DIR / f"{name}.csv"
    if not p.exists():
        pytest.skip(f"{p.name} missing: run `python run_all.py`")
    return pd.read_csv(p)


def _json(name):
    return json.loads((TABLES_DIR / f"{name}.json").read_text())


def need_processed():
    if not (PROCESSED_DIR / "order_economics.parquet").exists():
        pytest.skip("needs the processed data (run `python run_all.py`)")


# ------------------------------------------------------------------ planted truths
def _orders(sticky: float, seed=1, customers=3000, each=5):
    """Night orders where a customer goes back to the previous store with probability `sticky`, else picks at random."""
    rng = np.random.default_rng(seed)
    rows = []
    for c, city in enumerate(rng.choice(CITIES, customers)):
        s = rng.integers(4)
        for k in range(each):
            s = s if k and rng.random() < sticky else rng.integers(4)
            rows.append((c, f"{city}-{s}", city, k))
    d = pd.DataFrame(rows, columns=["customer_id", "store_id", "city", "k"])
    return d.assign(is_post_launch=True, is_night=True)


@pytest.mark.parametrize("sticky, low, high", [(0.0, -1.5, 1.5), (0.3, 20, 25)])
def test_routing_test_finds_loyalty_only_when_it_exists(sticky, low, high):
    from src.decision.portability import routing
    d = _orders(sticky)
    d = pd.concat([d, d.assign(is_night=False)])
    r = routing(d).query("period == 'Night' and city == 'All cities'").iloc[0]
    assert low < r.diff_pp < high                       # 30% loyalty = 0.3 x 75% = 22.5 points above chance
    assert (r.ci_low_pp <= 0 <= r.ci_high_pp) == (sticky == 0)


def _users(effect: float, seed=3, n=8000):
    rng = np.random.default_rng(seed)
    g = np.where(rng.random(n) < .5, "free_delivery", "control")
    return pd.DataFrame(dict(customer_id=np.arange(n), city=rng.choice(CITIES, n), experiment_group=g, night_orders=rng.poisson(np.where(g == "free_delivery", .7 * (1 + effect), .7))))


def test_shuffle_test_is_quiet_without_an_effect_and_loud_with_one():
    from src.experiments import robustness as R
    p = [R.randomisation_test(_users(0.0, seed=s))[0]["p_value"] for s in range(20)]
    assert sum(v < .05 for v in p) <= 4                 # about 1 in 20 expected
    assert R.randomisation_test(_users(0.30))[0]["p_value"] < 1e-4


def _panel_orders(churn: float, seed=5, n=20000):
    """Gamma-Poisson customers over 16 weeks; a share `churn` leaves for good after week 4 and again after week 12."""
    rng = np.random.default_rng(seed)
    rate = rng.gamma(2.0, 1 / 4.0, n)
    y = rng.poisson(rate[:, None], (n, 16))
    y[rng.random(n) < churn, 4:8] = 0
    y[rng.random(n) < churn, 12:] = 0
    c, w = np.nonzero(y)
    k = np.repeat(np.arange(len(c)), y[c, w])
    return pd.DataFrame(dict(customer_id=c[k], week_num=w[k] + 1, order_id=np.arange(len(k)), signup_date=pd.Timestamp("2026-01-01")))


def test_no_churn_benchmark_separates_infrequent_from_gone():
    from src.bonus.churn import memoryless
    none, some = memoryless(_panel_orders(0.0))[2], memoryless(_panel_orders(0.10))[2]
    assert abs(none["excess_pp"]) < 1.0
    assert some["excess_lo95"] > 5                      # 10% leavers, most of whom would otherwise have ordered


def test_auc_matches_the_pairwise_definition():
    from src.bonus.churn import auc
    rng = np.random.default_rng(0)
    y, p = rng.integers(0, 2, 200), np.round(rng.random(200), 1)      # rounding creates ties
    pos, neg = p[y == 1], p[y == 0]
    brute = np.mean([(a > b) + .5 * (a == b) for a in pos for b in neg])
    assert auc(y, p) == pytest.approx(brute)


def test_forecast_comparison_gives_zero_gain_against_itself():
    from src.forecasting import validation as V
    y = np.random.default_rng(2).poisson(500, 56).astype(float)
    r = V.rolling(y, ["mean_14", "seasonal_naive"])
    c = {d["simple_rule"]: d for d in V.compare(r, "mean_14", "x")}
    same = c[V.SIMPLE["mean_14"]]
    assert same["gain_pp"] == 0 and not same["clearly_better"]
    assert c[V.SIMPLE["seasonal_naive"]]["gain_pp"] > 0            # flat demand: averaging beats copying last week


def test_forecast_origins_never_see_the_future():
    from src.forecasting import validation as V
    y = np.random.default_rng(2).poisson(500, 56).astype(float)
    z = y.copy(); z[40:] = 9e6                                      # change only the future of origins <= 40
    a, b = V.rolling(y, ["ses", "mean_14"]), V.rolling(z, ["ses", "mean_14"])
    pd.testing.assert_series_equal(a[a.origin <= 40].forecast, b[b.origin <= 40].forecast)


# ------------------------------------------------------------------ simulator and risk engine
@pytest.fixture(scope="module")
def sim():
    need_processed()
    from src.bonus import whatif as w
    return w, w.baseline_inputs()


def test_simulator_and_risk_engine_agree_on_every_accounting_treatment(sim):
    w, base = sim
    for r in _csv("decision_accounting").itertuples():
        sc = w.Scenario(**w.PRESET_PLAN, refund_treatment=r.refund_treatment, discount_borne_pct=r.zippto_bears_pct)
        assert w.simulate(sc, base).set_index("city").loc["TOTAL", "cm"] == pytest.approx(r.plan_cm, abs=.01)


def test_new_levers_default_to_the_official_definition(sim):
    w, base = sim
    t = w.simulate(w.Scenario(), base).set_index("city").loc["TOTAL"]
    assert t.refund_cost == 0 and t.discount_extra == pytest.approx(0, abs=1e-6)
    assert t.cm == pytest.approx(_json("econ_summary")["overall"]["Night"]["cm"], abs=.01)


def test_break_even_values_really_give_zero_margin(sim):
    from dataclasses import replace
    w, base = sim
    sc = w.Scenario(**w.PRESET_PLAN)
    t = w.what_must_be_true(sc, base)
    assert t.break_even.notna().all()
    for r in t.itertuples():
        assert abs(w.simulate(replace(sc, **{r.lever: r.break_even}), base).set_index("city").loc["TOTAL", "cm"]) < 1


@pytest.mark.parametrize("kw", [dict(cities_open=[]), dict(customer_retention_pct=0.0), dict(demand_change_pct=-100.0), dict(stores={c: 0 for c in CITIES}),
                                dict(hours_open={"Mumbai": []}), dict(fee=500.0, share_free=0.0)])
def test_simulator_survives_extreme_settings(sim, kw):
    w, base = sim
    t = w.simulate(w.Scenario(**kw), base).set_index("city").loc["TOTAL"]
    assert np.isfinite(t.cm) and t.night_orders >= 0


def test_a_city_without_stores_is_closed(sim):
    w, base = sim
    none = w.simulate(w.Scenario(stores={"Hyderabad": 0}), base).set_index("city")
    closed = w.simulate(w.Scenario(cities_open=["Bengaluru", "Mumbai", "Gurugram"]), base).set_index("city")
    assert none.loc["Hyderabad", "night_orders"] == 0 and none.loc["TOTAL", "cm"] == pytest.approx(closed.loc["TOTAL", "cm"])


# ------------------------------------------------------------------ published tables
def test_sql_and_python_agree_on_the_evidence():
    d = _csv("evidence_crosscheck")
    assert len(d) >= 30 and d.match.all()


def test_plan_does_not_lean_on_the_new_evidence():
    """Portability evidence supports the 90% assumption; it must not have been used to raise it."""
    from src.decision import risk
    assert risk.BASE_RETENTION == .90
    imp = _csv("port_implied_retention")
    assert (imp.base_case_pct == 90).all() and (imp.lo95_pct > imp.needed_to_beat_closing_pct).all()


def test_accounting_table_gets_worse_with_every_extra_cost():
    p = _csv("decision_accounting").pivot(index="refund_treatment", columns="discount_share", values="plan_cm").loc[["none", "margin", "full"]]
    assert (p.diff(axis=1).iloc[:, 1:] < 0).all().all() and (p.diff().iloc[1:] < 0).all().all()
    s = _json("decision_risk_summary")
    assert s["plan_cm_discount_full"] < 0 < s["plan_cm"] and 22 < s["discount_break_even_pct"] < 100


def test_headline_lift_is_the_same_everywhere():
    lift = _json("experiment_summary")["outcomes"][0]["rel_lift_pct"]
    assert _csv("robust_specifications").query("reported").lift_pct.iloc[0] == pytest.approx(lift)
    assert _csv("robust_peeking").cumulative_lift_pct.iloc[-1] == pytest.approx(lift, abs=1e-3)
    assert _csv("robust_power").lift_pct.iloc[0] == pytest.approx(lift)


def test_no_specification_makes_free_delivery_pay():
    s = _json("robust_summary")
    assert _csv("robust_specifications").hi95.max() < s["lift_needed_to_pay_pct"] and not s["any_spec_reaches_break_even"]


def test_break_even_basket_matches_the_order_table():
    b = _csv("margin_break_even_basket").set_index("fee_status").break_even_basket
    assert b["Free delivery"] == pytest.approx((58 + 7) / .22) and b["Pays INR 25"] == pytest.approx((58 + 7 - 25) / .22)
    t = _csv("margin_order_size")
    assert int(t.orders.sum()) == _json("econ_summary")["overall"]["Night"]["orders"]
    assert t.variable_cm.sum() == pytest.approx(_json("econ_summary")["overall"]["Night"]["variable_cm"], abs=.01)


def test_forecast_totals_and_capacity_are_coherent():
    t = _csv("fcval_totals")
    assert ((t.lo95 < t.lo80) & (t.lo80 < t.forecast_28d) & (t.forecast_28d < t.hi80) & (t.hi80 < t.hi95)).all()
    f = _csv("forecast_28d").groupby("series").forecast.sum()
    for r in t.itertuples():
        assert r.forecast_28d == pytest.approx(f[r.series], abs=.01)
    c = _csv("fcval_capacity")
    assert (c.peak_per_store <= c.peak_per_store_p95).all() and (c.most_handled_so_far == _json("port_summary")["load"]["max_store_hour"]).all()


def test_evidence_tables_contain_no_customer_level_rows():
    for p in TABLES_DIR.glob("*.csv"):
        if p.name.startswith(("port_", "margin_", "churn_", "robust_", "fcval_", "evidence_")):
            cols = set(pd.read_csv(p, nrows=1).columns)
            assert not cols & {"customer_id", "order_id", "rider_id"}, p.name


def test_city_accounting_table_adds_up_and_agrees_with_the_simulator(sim):
    w, base = sim
    d, tot = _csv("decision_accounting_city"), _csv("decision_accounting").set_index(["refund_treatment", "zippto_bears_pct"]).plan_cm
    for (ref, share), q in d.groupby(["refund_treatment", "zippto_bears_pct"]):
        assert q.plan_cm.sum() == pytest.approx(tot[(ref, share)], abs=.01)
        got = w.simulate(w.Scenario(**w.PRESET_PLAN, refund_treatment=ref, discount_borne_pct=share), base).set_index("city").cm
        for r in q.itertuples():
            assert got[r.city] == pytest.approx(r.plan_cm, abs=.01)
            assert r.best_cm >= max(r.plan_cm, 0) - 1e-9 and (r.best_stores > 0 or r.best_cm == 0)
