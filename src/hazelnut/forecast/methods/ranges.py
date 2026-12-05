"""T4 range candidates (sprint Wave 2): two corrections to ``naive_emp``.

- ``ConformalEmp`` (conformal_emp): rescales today's ``naive_emp`` range by how well the
  ``naive_emp`` 80% range covered in the last 36 origins whose outcome is known.
- ``RegimeEmp`` (regime_emp): builds the ``naive_emp`` range only from past changes that
  started in the same volatility regime (calm or shock) as today.

Settings are fixed here, not tuned: W=36, 80% band, 24 scores minimum; a 6-month volatility
above 1.5 times its expanding median is a shock.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import pandas as pd

from hazelnut.forecast.methods.baselines import MIN_CHANGES, EmpiricalNaive, last_price

WINDOW = 36  # past origins whose coverage sets the scale
COVERAGE = 0.8  # the band the scale is fitted to (q10..q90)
MIN_SCORES = 24
BAND = (0.1, 0.5, 0.9)
VOL_MONTHS = 6
SHOCK_RATIO = 1.5


def conformal_scale(scores: np.ndarray, coverage: float = COVERAGE) -> float:
    """The ceil(coverage * (n + 1))-th smallest score (split-conformal order statistic),
    capped at the largest."""
    e = np.sort(np.asarray(scores, dtype=float))
    n = len(e)
    k = min(n, math.ceil(coverage * (n + 1)))
    return float(e[k - 1])


class ConformalEmp:
    name = "conformal_emp"

    def _scale(self, history: pd.Series, h: int) -> float | None:
        """k for horizon h: scores e_j = |r_j - l50(j)| / ((l90(j) - l10(j)) / 2) over the
        last WINDOW origins j with j + h <= origin; None with fewer than MIN_SCORES."""
        log_p = np.log(history.astype(float))
        origins = history.index[: len(history) - h][-WINDOW:]
        base = EmpiricalNaive()
        scores = []
        for j in origins:
            past = history.loc[:j]
            if pd.isna(history[j]) or pd.isna(history[j + h]):
                continue
            q = base.quantiles(past, None, [h], list(BAND))[h]
            if q is None:
                continue
            ell = np.log(np.asarray(q, dtype=float) / last_price(past))
            half = (ell[2] - ell[0]) / 2
            if not half > 0:
                continue
            r = log_p[j + h] - log_p[j]
            scores.append(abs(r - ell[1]) / half)
        if len(scores) < MIN_SCORES:
            return None
        return conformal_scale(np.asarray(scores))

    def quantiles(self, history, inputs, horizons: Sequence[int], levels: Sequence[float]):
        p = last_price(history)
        today = EmpiricalNaive().quantiles(history, inputs, horizons, list(levels))
        mid = EmpiricalNaive().quantiles(history, inputs, horizons, [0.5])
        out = {}
        for h in horizons:
            k = self._scale(history, h)
            if today[h] is None or k is None:
                out[h] = None
                continue
            ell = np.log(np.asarray(today[h], dtype=float) / p)
            ell50 = math.log(mid[h][0] / p)
            out[h] = list(p * np.exp(ell50 + k * (ell - ell50)))
        return out


def regimes(log_p: pd.Series) -> pd.Series:
    """True where month s is a shock: the std of the 1-month log changes in the VOL_MONTHS
    months up to s is above SHOCK_RATIO times the expanding median of that std (up to s).
    NaN-free boolean; months without a volatility yet are calm."""
    vol = log_p.diff().rolling(VOL_MONTHS, min_periods=VOL_MONTHS).std()
    median = vol.expanding().median()
    return (vol > SHOCK_RATIO * median).fillna(False).astype(bool)


class RegimeEmp:
    name = "regime_emp"

    def quantiles(self, history, inputs, horizons: Sequence[int], levels: Sequence[float]):
        p = last_price(history)
        log_p = np.log(history.astype(float))
        shock = regimes(log_p)
        now = bool(shock.iloc[-1])
        fallback = EmpiricalNaive().quantiles(history, inputs, horizons, list(levels))
        out = {}
        for h in horizons:
            change = (log_p.shift(-h) - log_p).replace([np.inf, -np.inf], np.nan)
            change = change[shock == now].dropna()
            if len(change) < MIN_CHANGES:
                out[h] = fallback[h]
                continue
            out[h] = list(p * np.exp(np.quantile(change.to_numpy(), list(levels))))
        return out
