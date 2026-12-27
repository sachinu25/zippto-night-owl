"""Forecast leakage: a model's forecast must depend only on its training window."""
import numpy as np

from src.forecasting.forecast import MODELS, backtest


def test_no_future_leakage():
    rng = np.random.default_rng(1)
    y = 500 + rng.normal(0, 20, 56)
    for name, m in MODELS.items():
        y2 = y.copy(); y2[30:] = 10_000          # corrupt the future
        bt1, bt2 = backtest(y, m), backtest(y2, m)
        f1 = bt1[bt1.origin == 28].forecast.values
        f2 = bt2[bt2.origin == 28].forecast.values
        assert np.allclose(f1, f2) or name in (), name      # origin 28 sees only y[:28]


def test_backtest_horizon():
    y = np.arange(56, dtype=float)
    bt = backtest(y, MODELS["naive"])
    assert bt.groupby("origin").horizon.max().to_dict() == {28: 28, 35: 21, 42: 14, 49: 7}
