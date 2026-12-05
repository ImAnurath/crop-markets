"""T1 candidate (sprint Wave 2): the crop-estimate surprise in July to September.

Hypothesis: when the season's first crop estimate comes out (July-September), the price moves
against the surprise (a smaller crop than last season pushes it up). At an origin in July,
August or September whose own season's ``crop_surprise`` is already known:

    forecast = last price * exp(b_h * surprise)

where b_h is a no-intercept least-squares slope of log(price[s+h] / price[s]) on surprise_s
over past Jul-Sep origins s (s + h <= origin) whose season's surprise was known at s. With
fewer than 8 such pairs, or at any other origin, the forecast is naive.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from hazelnut.forecast.methods.baselines import last_price

MONTHS = (7, 8, 9)
MIN_PAIRS = 8


def _fresh(inputs: pd.DataFrame) -> pd.Series:
    """True where the row's crop_surprise belongs to that calendar year's season, in Jul-Sep."""
    idx = inputs.index
    season = inputs["crop_season"]
    return (pd.Series(np.isin(idx.month, MONTHS), index=idx)
            & (season == np.asarray(idx.year)) & inputs["crop_surprise"].notna())


class CropSurprise:
    name = "crop_surprise"

    def forecast(self, history: pd.Series, inputs: pd.DataFrame, horizons: Sequence[int]):
        p = last_price(history)
        naive = {h: p for h in horizons}
        inp = inputs.reindex(history.index)
        fresh = _fresh(inp)
        origin = history.index[-1]
        if not fresh.get(origin, False):
            return naive
        surprise_now = float(inp.loc[origin, "crop_surprise"])
        log_p = np.log(history.astype(float))
        out = {}
        for h in horizons:
            change = log_p.shift(-h) - log_p  # NaN where s + h is past the origin
            ok = fresh & change.notna()
            x, y = inp.loc[ok, "crop_surprise"].to_numpy(float), change[ok].to_numpy(float)
            if len(x) < MIN_PAIRS or not np.any(x != 0):
                out[h] = p
                continue
            b = float(np.dot(x, y) / np.dot(x, x))
            out[h] = p * float(np.exp(b * surprise_now))
        return out
