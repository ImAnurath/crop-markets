"""Scout additions (sprint Wave 2): vol_normal and calendar_rate (T3)."""

import numpy as np
import pandas as pd
from scipy.stats import norm

from hazelnut.forecast.methods import MOVE_REGISTRY
from hazelnut.forecast.methods.scout import CalendarRate, VolNormal


def _price(n=120, sd=0.05, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.period_range("2000-01", periods=n, freq="M")
    return pd.Series(5 * np.exp(np.cumsum(rng.normal(0, sd, n))), index=idx)


def _later_changed(p, cut):
    q = p.copy()
    q.iloc[cut:] *= 2.5
    return q


def test_vol_normal_past_only():
    p = _price()
    a = VolNormal().probabilities(p.iloc[:80], None, [1, 3, 6])
    b = VolNormal().probabilities(_later_changed(p, 80).iloc[:80], None, [1, 3, 6])
    assert a == b


def test_vol_normal_shape():
    got = VolNormal().probabilities(_price(), None, [1, 3, 6])
    assert sorted(got) == [1, 3, 6]
    assert all(len(v) == 2 and all(0 < x < 1 for x in v) for v in got.values())
    assert VolNormal().probabilities(_price(n=20), None, [3]) == {3: None}


def test_vol_normal_rises_with_volatility():
    calm = VolNormal().probabilities(_price(sd=0.02), None, [3])[3]
    wild = VolNormal().probabilities(_price(sd=0.08), None, [3])[3]
    assert wild[0] > calm[0] and wild[1] > calm[1]
    p = _price()
    sigma = np.log(p).diff().iloc[-24:].std()
    assert VolNormal().probabilities(p, None, [3])[3][0] == 1 - norm.cdf(np.log(1.1) / (sigma * np.sqrt(3)))


def test_calendar_rate_past_only():
    p = _price()
    a = CalendarRate().probabilities(p.iloc[:90], None, [3])
    b = CalendarRate().probabilities(_later_changed(p, 90).iloc[:90], None, [3])
    assert a == b


def test_calendar_rate_shape():
    got = CalendarRate().probabilities(_price(), None, [1, 3, 6])
    assert sorted(got) == [1, 3, 6]
    assert all(len(v) == 2 and all(0 <= x <= 1 for x in v) for v in got.values())
    assert CalendarRate().probabilities(_price(n=20), None, [3]) == {3: None}


def test_calendar_rate_shrinks_toward_the_pooled_rate():
    # Every July origin is followed by a +20% jump, nothing else moves.
    idx = pd.period_range("2000-01", periods=12 * 12, freq="M")
    steps = np.where(idx.month == 8, np.log(1.2), 0.0)
    p = pd.Series(5 * np.exp(np.cumsum(steps)), index=idx).iloc[:-5]  # origin: a July
    assert p.index[-1].month == 7
    up, down = CalendarRate().probabilities(p, None, [1])[1]
    ratio = p.shift(-1) / p
    pooled = float((ratio.dropna() > 1.1).mean())
    n_july = int(((ratio.notna()) & (p.index.month == 7)).sum())
    assert up == (n_july + 12 * pooled) / (n_july + 12)
    assert pooled < up < 1 and down == 0


def test_registry_names():
    assert MOVE_REGISTRY["vol_normal"]().name == "vol_normal"
    assert MOVE_REGISTRY["calendar_rate"]().name == "calendar_rate"
