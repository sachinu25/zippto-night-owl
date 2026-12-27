import json

import numpy as np
from scipy import stats

from src.config import TABLES_DIR
from src.experiments.analysis import compare_means, holm


def test_compare_means_matches_scipy_welch():
    rng = np.random.default_rng(0)
    a, b = rng.poisson(0.75, 5000), rng.poisson(0.65, 5000)
    r = compare_means(a, b, "x")
    assert np.isclose(r["p_value"], stats.ttest_ind(a, b, equal_var=False).pvalue)
    assert r["ci_low"] < r["abs_diff"] < r["ci_high"]


def test_holm_monotone():
    import pandas as pd
    p = pd.Series([0.01, 0.04, 0.03, 0.5])
    adj = holm(p)
    assert (adj >= p).all() and adj.max() <= 1


def test_readout_consistent_with_q12(answers):
    ex = json.loads((TABLES_DIR / "experiment_summary.json").read_text())
    prim = ex["outcomes"][0]
    assert np.isclose(prim["rel_lift_pct"], answers["q12_lift_pct"], atol=1e-6)
    assert prim["n_t"] + prim["n_c"] == 42000
    assert ex["srm"]["p_value"] > 0.01
    lo, hi = ex["bootstrap_lift_ci_pct"]
    assert lo < answers["q12_lift_pct"] < hi
