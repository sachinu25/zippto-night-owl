"""Unit economics: formula, discount/refund treatment, store-night allocation incl. zero-order nights."""
import numpy as np
import pandas as pd

from src.config import GROSS_MARGIN, NIGHT_STORE_COST, load_rider_cost
from src.economics.unit_economics import build_store_nights, compute_order_economics, period_summary


def test_order_formula_by_hand(econ):
    r = econ[(econ.hour_ist == 1) & (econ.discount > 0)].iloc[0]
    rider = load_rider_cost()[1]
    expect_rev = 0.22 * (r.gmv - r.discount) + r.delivery_fee
    assert np.isclose(r.net_revenue, expect_rev)
    assert np.isclose(r.variable_cm, expect_rev - rider - 7.0)
    assert np.isclose(r.cm, r.variable_cm - r.store_cost_alloc)


def test_discount_not_double_counted_and_refund_excluded(econ):
    assert np.allclose(econ.net_revenue, GROSS_MARGIN * (econ.gmv - econ.discount) + econ.delivery_fee)
    # official CM does not deduct refunds; sensitivity columns do
    assert np.allclose(econ.cm_refund_full, econ.cm - econ.refund_amount)


def test_store_cost_reconciles_exactly(econ, store_nights):
    assert len(store_nights) == 16 * 56
    total = econ.store_cost_alloc.sum() + store_nights.unabsorbed_cost.sum()
    assert np.isclose(total, 16 * 56 * NIGHT_STORE_COST, atol=1e-6)
    assert (econ.loc[~(econ.is_night & econ.is_post_launch), "store_cost_alloc"] == 0).all()
    per_sn = econ[econ.is_night & econ.is_post_launch].groupby(["store_id", "order_date"]).store_cost_alloc.sum()
    assert np.allclose(per_sn.values, NIGHT_STORE_COST)


def _toy():
    stores = pd.DataFrame({"store_id": ["S1", "S2"], "city": ["Mumbai", "Mumbai"], "night_enabled": [True, True]})
    o = pd.DataFrame({"order_id": ["a", "b"], "store_id": ["S1", "S1"], "city": "Mumbai",
                      "order_date": pd.Timestamp("2026-10-01"), "hour_ist": [1, 2], "is_night": True,
                      "is_post_launch": True, "night_enabled_store": True, "gmv": [500.0, 300.0],
                      "discount": [0.0, 45.0], "delivery_fee": [25.0, 0.0], "refund_amount": [0.0, 100.0],
                      "period": "Night", "week_num": 9})
    return o, stores


def test_zero_order_store_nights_are_charged():
    o, stores = _toy()
    sn = build_store_nights(o, stores)
    assert len(sn) == 2 * 56                         # every store x every night, even without orders
    assert (sn.n_orders == 0).sum() == 2 * 56 - 1
    e = compute_order_economics(o, sn)
    assert np.allclose(e.store_cost_alloc, [1150.0, 1150.0])
    s = period_summary(e, sn).set_index("period")
    assert np.isclose(s.loc["Night", "store_cost_total"], 2 * 56 * NIGHT_STORE_COST)
    vcm = 0.22 * 500 + 25 - 58 - 7 + 0.22 * 255 + 0 - 58 - 7
    assert np.isclose(s.loc["Night", "cm"], vcm - 2 * 56 * NIGHT_STORE_COST)


def test_q6_matches_economics(answers, econ, store_nights):
    s = period_summary(econ, store_nights).set_index("period")
    assert np.isclose(s.loc["Night", "cm_per_order"], answers["q06_cm_per_order_night"], atol=1e-6)
    assert np.isclose(s.loc["Day", "cm_per_order"], answers["q06_cm_per_order_day"], atol=1e-6)
