"""Dashboard KPIs (src.metrics.core on the published group totals) == validated answers, and == the order rows where these exist."""
import itertools

import numpy as np
import pandas as pd
import pytest

from src.config import BUNDLE_DIR, PROCESSED_DIR
from src.metrics import core, totals
from src.metrics.core import Filters, customers, kpis, pnl_by, view

SN = pd.read_parquet(BUNDLE_DIR / "store_nights.parquet")


def test_dashboard_matches_answers(answers):
    assert view(Filters(), "period").orders.sum() == answers["q01_delivered_orders"]
    f = Filters(post_launch_only=True)
    k = kpis(view(f, "period"), SN, f)
    assert np.isclose(100 * k["night_share"], answers["q03_night_share_pct"])
    assert np.isclose(100 * k["repeat_rate"], answers["q08_night_repeat_rate_pct"])
    fn = Filters(post_launch_only=True, periods=["Night"])
    kn = kpis(view(fn, "period"), SN, fn)
    assert np.isclose(kn["cm_per_order"], answers["q06_cm_per_order_night"])
    assert np.isclose(kn["aov"], answers["q04_aov_night"])
    assert np.isclose(100 * kn["on_time"], answers["q05_on_time_night_pct"])
    assert np.isclose(100 * kn["refund_rate"], answers["q09_refund_rate_night_pct"])
    fd = Filters(post_launch_only=True, periods=["Day"])
    assert np.isclose(kpis(view(fd, "period"), SN, fd)["cm_per_order"], answers["q06_cm_per_order_day"])
    for city, v in answers["q07_night_cm_per_order_by_city"].items():
        fc = Filters(post_launch_only=True, periods=["Night"], cities=[city])
        assert np.isclose(kpis(view(fc, "period"), SN, fc)["cm_per_order"], v)
    for city, v in answers["q02_net_gmv_by_city"].items():
        fc = Filters(post_launch_only=True, cities=[city])
        assert np.isclose(kpis(view(fc, "period"), SN, fc)["net_gmv"], v, atol=0.01)


def test_every_table_adds_up_to_the_same_totals():
    t = pd.read_parquet(BUNDLE_DIR / totals.TOTALS_FILE)
    assert t.orders.min() >= totals.MIN_ORDERS and set(t.grouping) == set(totals.NAMES)
    s = t.groupby("grouping")[totals.MEASURES].sum()
    assert np.allclose(s, s.iloc[[0]].to_numpy(), rtol=1e-9, atol=.02)
    assert pd.read_parquet(BUNDLE_DIR / totals.CUSTOMERS_FILE).customers.min() >= totals.MIN_CUSTOMERS


CHOICES = dict(cities=["Mumbai", "Gurugram"], weeks=[10, 11, 12], hour_bands=["00-04 Night"], periods=["Night"], groups=["control"], stores=["SBEN00"], cohorts=["<3m"], date_from=pd.Timestamp("2026-10-05"))


def test_filters_equal_a_recount_of_the_order_rows():
    """Every single filter and every pair, on each split the pages use: same figure as the rows, or an explicit 'not published'."""
    p = PROCESSED_DIR / "order_economics.parquet"
    if not p.exists():
        pytest.skip("needs the order rows, which are not published")
    from src.metrics.dashboard_bundle import cohort
    e = pd.read_parquet(p)
    e = totals.with_dimensions(e, cohort(e.signup_date))
    done = refused = counted = 0
    for n in (0, 1, 2):
        for names in itertools.combinations(CHOICES, n):
            f = Filters(post_launch_only=True, **{k: CHOICES[k] for k in names})
            rows = core.apply_filters(e, f)
            for by in (["period"], ["city", "period"], ["hour_ist"], ["week_num", "period"], ["city", "hour_ist"]):
                try:
                    got = pnl_by(view(f, *by), by)
                except totals.NotPublished:
                    refused += 1
                    continue
                want = rows.groupby(by).agg(orders=("order_id", "size"), cm=("cm", "sum"), gmv=("gmv", "sum"), on_time=("on_time_orders", "mean")).reset_index()
                assert np.allclose(got[["orders", "cm", "gmv", "on_time"]].to_numpy(float), want[["orders", "cm", "gmv", "on_time"]].to_numpy(float), atol=.02), (names, by)
                done += 1
            for period in ("All", "Night"):
                c = customers(f, period)
                if c is not None:
                    x = (rows if period == "All" else rows[rows.period == period]).groupby("customer_id").size()
                    assert c == (len(x), int((x >= 2).sum()), int(x.sum())), (names, period, c)
                    counted += 1
    print(done, "splits equal,", refused, "not published,", counted, "customer counts equal")
    assert done > 120 and counted > 30
