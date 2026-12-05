"""Combination candidates (sprint Wave 2): the plain mean of fixed member methods.

A combination is only what its name says: if any member cannot forecast a horizon (``None``,
a non-finite value, or an error), the combination returns ``None`` for that horizon and the
harness falls back to the baseline. Averaging the members that remain would quietly change
what is being tested.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd

from hazelnut.forecast import backtest, intervals


def _finite_point(value) -> bool:
    return value is not None and math.isfinite(value)


class MeanForecast:
    """Point forecast = mean of the members' point forecasts, per horizon."""

    def __init__(self, name: str, members: Sequence[Callable[[], object]]):
        self.name = name
        self.members = list(members)

    def forecast(self, history: pd.Series, inputs: pd.DataFrame, horizons: Sequence[int]):
        got = [backtest._call(make(), history, inputs, horizons) for make in self.members]
        out: dict[int, float | None] = {}
        for h in horizons:
            values = [g.get(h) for g in got]
            out[h] = (float(np.mean(values)) if all(_finite_point(v) for v in values)
                      else None)
        return out


class MeanQuantiles:
    """Quantiles = mean of the members' quantiles per level (Vincentization), per horizon."""

    def __init__(self, name: str, members: Sequence[Callable[[], object]]):
        self.name = name
        self.members = list(members)

    def quantiles(self, history, inputs, horizons: Sequence[int], levels: Sequence[float]):
        got = [intervals._call(make(), history, inputs, horizons, levels)
               for make in self.members]
        out = {}
        for h in horizons:
            values = [g.get(h) for g in got]
            if all(intervals._valid(v, len(levels)) for v in values):
                stacked = np.sort(np.asarray(values, dtype=float), axis=1)
                out[h] = stacked.mean(axis=0)
            else:
                out[h] = None
        return out
