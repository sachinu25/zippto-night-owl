"""Risk monitor: control limits stay quiet on noise, react to a planted change, and trip-wires follow the closure rule."""
import numpy as np
import pandas as pd
import pytest

from src.config import CITIES, PROCESSED_DIR, TABLES_DIR
from src.decision import monitor, risk


def _world(seed=0, drop_city=None):
    """Eight weeks of night orders, 4 stores per city, 160 orders a night; `drop_city` loses 40% of its orders in week 16."""
    rng = np.random.default_rng(seed)
    days = pd.date_range("2026-09-28", periods=56)
    rows, sn, k = [], [], 0
    for c in CITIES:
        for i, d in enumerate(days):
            w = 9 + i // 7
            n = rng.poisson(160 * (.6 if c == drop_city and w == 16 else 1))
            rows.append(pd.DataFrame(dict(order_id=np.arange(k, k + n), city=c, week_num=w, order_date=d, is_post_launch=True, is_night=True,
                                          on_time=rng.random(n) < .8, is_refunded=rng.random(n) < .05, variable_cm=rng.normal(60, 50, n))))
            sn += [dict(city=c, week_num=w)] * 4
            k += n
    return pd.concat(rows, ignore_index=True), pd.DataFrame(sn)


def test_limits_stay_quiet_on_pure_noise():
    signals = [int((monitor.weekly(*_world(seed)).status == "signal").sum()) for seed in range(6)]
    assert sum(signals) / (6 * 128) < .02                                      # 3-sigma limits: about 0.3% false alarms expected


def test_planted_drop_is_flagged_in_the_right_place():
    t = monitor.weekly(*_world(3, drop_city="Mumbai"))
    hit = t[(t.status == "signal") & (t.measure == "orders_per_store_night")]
    assert ("Mumbai", 16) in set(zip(hit.city, hit.week_num))
    assert set(hit.city) == {"Mumbai"}
    s = monitor.status(t, {c: 35.0 for c in CITIES}).set_index(["city", "measure"]).status
    assert s["Mumbai", "orders_per_store_night"] == "Action" and s["Hyderabad", "orders_per_store_night"] == "OK"


@pytest.fixture(scope="module")
def tables():
    if not (TABLES_DIR / "monitor_status.csv").exists():
        pytest.skip("monitor tables missing: run `python run_all.py`")
    return {n: pd.read_csv(TABLES_DIR / f"monitor_{n}.csv") for n in ("weekly", "status", "tripwires")}


def test_published_tables_are_complete_and_consistent(tables):
    t, s = tables["weekly"], tables["status"]
    assert len(t) == 4 * 8 * 4 and len(s) == 16 and not t.isna().any().any()
    last = t[t.week_num == 16].set_index(["city", "measure"]).value
    got = s.set_index(["city", "measure"]).latest
    pd.testing.assert_series_equal(last.sort_index(), got.sort_index(), check_names=False)
    assert ((s.status == "Action") == s.breached).all()


def test_weekly_orders_add_up_to_the_night_total(tables):
    if not (PROCESSED_DIR / "order_economics.parquet").exists():
        pytest.skip("needs the processed data")
    e = pd.read_parquet(PROCESSED_DIR / "order_economics.parquet", columns=["is_post_launch", "is_night"])
    t = tables["weekly"]
    assert t[t.measure == "cm_per_order"].orders.sum() == (e.is_post_launch & e.is_night).sum()


def test_tripwires_only_for_cities_that_lose_stores_and_never_stop_at_the_expected_level(tables):
    w = tables["tripwires"]
    assert set(w.city) == {c for c in CITIES if risk.PLAN[c] < risk.STORES_NOW}
    assert w[w.week == 1].stop_below.isna().all()                               # one week is too noisy to act on
    w = w[w.week > 1]
    assert (w.stop_below <= w.break_even_orders + 1e-9).all()                   # interim looks leave room for noise
    assert (w.stop_below < w.orders_if_90_follow).all()                         # the plan's own forecast must not trigger a stop
    final = w[w.week == 8]
    np.testing.assert_allclose(final.stop_below, final.break_even_orders)
