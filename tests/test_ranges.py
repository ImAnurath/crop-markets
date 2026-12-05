"""T4 range candidates: conformal and volatility-regime empirical ranges (sprint Wave 2)."""

import numpy as np
import pandas as pd

from hazelnut.forecast.intervals import LEVELS
from hazelnut.forecast.methods import QUANTILE_REGISTRY
from hazelnut.forecast.methods.baselines import EmpiricalNaive
from hazelnut.forecast.methods.ranges import ConformalEmp, RegimeEmp, conformal_scale, regimes


def _series(n=240, seed=0, calm=0.02, wild=None, wild_from=None):
    rng = np.random.default_rng(seed)
    steps = rng.normal(0, calm, n)
    if wild is not None:
        steps[wild_from:] = rng.normal(0, wild, n - wild_from)
    idx = pd.period_range("1995-01", periods=n, freq="M")
    return pd.Series(5 * np.exp(np.cumsum(steps)), index=idx)


def test_conformal_scale_is_the_finite_sample_order_statistic():
    # n = 36: the ceil(0.8 * 37) = 30th smallest score.
    scores = np.r_[np.linspace(0.1, 0.9, 29), 1.0, np.linspace(2, 3, 6)]
    assert conformal_scale(np.random.default_rng(1).permutation(scores)) == 1.0


def test_conformal_k_is_one_when_past_coverage_is_exact():
    class Exact(ConformalEmp):
        def _scale(self, history, h):
            return 1.0

    s = _series()
    got = Exact().quantiles(s, pd.DataFrame(index=s.index), [1, 3], list(LEVELS))
    base = EmpiricalNaive().quantiles(s, pd.DataFrame(index=s.index), [1, 3], list(LEVELS))
    for h in (1, 3):
        np.testing.assert_allclose(got[h], base[h], rtol=1e-12)


def test_conformal_widens_after_misses():
    s = _series(n=240, calm=0.01, wild=0.08, wild_from=200)
    x = pd.DataFrame(index=s.index)
    got = ConformalEmp().quantiles(s, x, [1], list(LEVELS))[1]
    base = EmpiricalNaive().quantiles(s, x, [1], list(LEVELS))[1]
    assert got[-1] - got[0] > 1.5 * (base[-1] - base[0])


def test_conformal_needs_24_scores():
    s = _series(n=60)  # only 59 one-month changes; after the 24 naive_emp needs, < 24 scores
    got = ConformalEmp().quantiles(s.iloc[:40], pd.DataFrame(index=s.index[:40]), [6], list(LEVELS))
    assert got[6] is None


def test_regime_uses_past_only():
    s = _series(n=200, seed=3)
    later = s.copy()
    later.iloc[150:] *= np.exp(np.random.default_rng(9).normal(0, 0.3, 50))
    a, b = regimes(np.log(s)), regimes(np.log(later))
    pd.testing.assert_series_equal(a.iloc[:150], b.iloc[:150])


def test_regime_falls_back_with_few_changes():
    # A calm history whose last months are a shock: few past changes started in a shock.
    s = _series(n=200, calm=0.01, wild=0.1, wild_from=195)
    x = pd.DataFrame(index=s.index)
    got = RegimeEmp().quantiles(s, x, [3], list(LEVELS))[3]
    base = EmpiricalNaive().quantiles(s, x, [3], list(LEVELS))[3]
    np.testing.assert_allclose(got, base)


def test_quantiles_sorted():
    s = _series(n=240, seed=5, calm=0.03)
    x = pd.DataFrame(index=s.index)
    for method in (ConformalEmp(), RegimeEmp()):
        for h, q in method.quantiles(s, x, [1, 3, 6], list(LEVELS)).items():
            assert q is not None and np.all(np.diff(q) >= 0), (method.name, h)


def test_registry_names():
    assert QUANTILE_REGISTRY["conformal_emp"]().name == "conformal_emp"
    assert QUANTILE_REGISTRY["regime_emp"]().name == "regime_emp"
