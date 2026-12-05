"""Scout additions (sprint Wave 2), from reports/experiments/ideas.md. Both are T3 (big-move)
methods with no fitted parameters beyond fixed settings.

- ``VolNormal`` (vol_normal, card "Volatility-implied big-move probability"): a zero-drift
  normal for the h-month log change with sigma = std of the last 24 one-month log changes
  (times sqrt(h)). P(up) = 1 - Phi(log 1.1 / (sigma sqrt h)), P(down) = Phi(log 0.9 /
  (sigma sqrt h)).
- ``CalendarRate`` (calendar_rate, card "Calendar base rate with shrinkage"): the base rate of
  past origins in the same calendar month, shrunk toward the pooled base rate with 12
  pseudo-observations: (k_m + 12 p_all) / (n_m + 12).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pandas as pd
from scipy.stats import norm

from hazelnut.forecast.moves import MIN_CHANGES, THRESHOLD

VOL_MONTHS = 24
PSEUDO = 12


class VolNormal:
    name = "vol_normal"

    def probabilities(self, history: pd.Series, inputs, horizons: Sequence[int]):
        steps = np.log(history.astype(float)).diff().dropna()
        if len(steps) < VOL_MONTHS:
            return {h: None for h in horizons}
        sigma = float(steps.iloc[-VOL_MONTHS:].std())
        out = {}
        for h in horizons:
            if not sigma > 0:
                out[h] = None
                continue
            s = sigma * math.sqrt(h)
            out[h] = (float(1 - norm.cdf(math.log(1 + THRESHOLD) / s)),
                      float(norm.cdf(math.log(1 - THRESHOLD) / s)))
        return out


class CalendarRate:
    name = "calendar_rate"

    def probabilities(self, history: pd.Series, inputs, horizons: Sequence[int]):
        price = history.astype(float)
        month_now = history.index[-1].month
        out = {}
        for h in horizons:
            ratio = price.shift(-h) / price  # NaN where the outcome is after the origin
            known = ratio.notna()
            if int(known.sum()) < MIN_CHANGES:
                out[h] = None
                continue
            same = known & (np.asarray(history.index.month) == month_now)
            n_m = int(same.sum())
            pair = []
            for big in (ratio > 1 + THRESHOLD, ratio < 1 - THRESHOLD):
                pooled = float(big[known].mean())
                pair.append((int(big[same].sum()) + PSEUDO * pooled) / (n_m + PSEUDO))
            out[h] = tuple(pair)
        return out
