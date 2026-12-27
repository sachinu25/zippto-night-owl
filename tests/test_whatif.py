import numpy as np

from src.bonus.whatif import Scenario, baseline_inputs, simulate


def test_baseline_reproduces_observed(answers):
    b = baseline_inputs()
    r = simulate(Scenario(), b).set_index("city")
    assert round(r.loc["TOTAL", "night_orders"]) == 29343
    assert np.isclose(r.loc["TOTAL", "cm"], answers["q06_cm_total_night"], atol=1.0)


def test_closing_everything_costs_nothing():
    r = simulate(Scenario(cities_open=[])).set_index("city")
    assert r.loc["TOTAL", "cm"] == 0
