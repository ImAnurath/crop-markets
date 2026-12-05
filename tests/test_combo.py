"""Combination candidates: mean point forecasts and quantile averages (sprint Wave 2)."""

import numpy as np
import pandas as pd

from hazelnut.forecast.methods import QUANTILE_REGISTRY, REGISTRY, TRY_REGISTRY
from hazelnut.forecast.methods.combo import MeanForecast, MeanQuantiles


class Fixed:
    def __init__(self, values, name="fixed"):
        self.values, self.name = values, name

    def forecast(self, history, inputs, horizons):
        return {h: self.values.get(h) for h in horizons}

    def quantiles(self, history, inputs, horizons, levels):
        return {h: self.values.get(h) for h in horizons}


def _data():
    idx = pd.period_range("2010-01", periods=40, freq="M")
    return pd.Series(np.linspace(2, 3, 40), index=idx), pd.DataFrame(index=idx)


def test_mean_forecast_averages_members():
    combo = MeanForecast("c", [lambda: Fixed({1: 2.0, 3: 4.0}), lambda: Fixed({1: 4.0, 3: 8.0})])
    got = combo.forecast(*_data(), [1, 3])
    assert got == {1: 3.0, 3: 6.0}
    assert combo.name == "c"


def test_member_none_gives_none():
    combo = MeanForecast("c", [lambda: Fixed({1: 2.0, 3: 4.0}), lambda: Fixed({1: None, 3: np.nan})])
    got = combo.forecast(*_data(), [1, 3])
    assert got[1] is None and got[3] is None
    q = MeanQuantiles("q", [lambda: Fixed({1: [1.0, 2.0, 3.0]}), lambda: Fixed({1: None})])
    assert q.quantiles(*_data(), [1], [0.1, 0.5, 0.9])[1] is None


def test_member_that_raises_gives_none_for_that_horizon_only():
    class Raises(Fixed):
        def forecast(self, history, inputs, horizons):
            if 3 in horizons:
                raise RuntimeError("no")
            return {h: 2.0 for h in horizons}

    combo = MeanForecast("c", [lambda: Fixed({1: 4.0, 3: 4.0}), lambda: Raises({})])
    got = combo.forecast(*_data(), [1, 3])
    assert got[1] == 3.0 and got[3] is None


def test_mean_quantiles_average_per_level():
    q = MeanQuantiles("q", [lambda: Fixed({1: [1.0, 2.0, 3.0]}), lambda: Fixed({1: [3.0, 4.0, 7.0]})])
    got = q.quantiles(*_data(), [1], [0.1, 0.5, 0.9])
    assert list(got[1]) == [2.0, 3.0, 5.0]


def test_registered_names_match():
    assert REGISTRY["combo_mean"]().name == "combo_mean"
    assert TRY_REGISTRY["composed_fx_combo"]().name == "composed_fx_combo"
    assert QUANTILE_REGISTRY["emp_sarima_avg"]().name == "emp_sarima_avg"
