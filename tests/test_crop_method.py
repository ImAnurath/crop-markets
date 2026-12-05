"""T1 candidate: the Jul-Sep crop-surprise adjustment (sprint Wave 2)."""

import numpy as np
import pandas as pd

from hazelnut.forecast.methods import REGISTRY
from hazelnut.forecast.methods.crop import CropSurprise


def _data(years=12, b=0.5, seed=0):
    """Monthly prices whose Jul-Sep h-month change follows b * surprise of that season."""
    rng = np.random.default_rng(seed)
    idx = pd.period_range("2000-01", periods=12 * years, freq="M")
    surprise = pd.Series(np.nan, index=idx)
    season = pd.Series(np.nan, index=idx)
    for y in range(2000, 2000 + years):
        s = rng.normal(0, 0.3)
        for m in idx[(idx.year == y) & (idx.month >= 7)]:
            surprise[m], season[m] = s, y
        for m in idx[(idx.year == y + 1) & (idx.month < 7)]:
            surprise[m], season[m] = s, y
    step = rng.normal(0, 0.01, len(idx))
    for i, m in enumerate(idx):
        if m.month == 7:
            step[i + 1] += b * surprise[m]  # the price reacts the month after a July origin
    price = pd.Series(5 * np.exp(np.cumsum(step)), index=idx)
    inputs = pd.DataFrame({"crop_surprise": surprise, "crop_season": season}, index=idx)
    return price, inputs


def test_crop_surprise_is_naive_outside_jul_sep():
    price, inputs = _data()
    o = pd.Period("2010-05", "M")
    got = CropSurprise().forecast(price[:o], inputs[:o], [1, 3])
    assert got == {1: float(price[o]), 3: float(price[o])}


def test_crop_surprise_moves_with_the_surprise_in_july():
    price, inputs = _data()
    o = pd.Period("2010-07", "M")
    got = CropSurprise().forecast(price[:o], inputs[:o], [1])
    expected_sign = np.sign(inputs.loc[o, "crop_surprise"])
    assert np.sign(got[1] - float(price[o])) == expected_sign


def test_crop_surprise_fits_past_seasons_only():
    price, inputs = _data()
    o = pd.Period("2009-08", "M")
    a = CropSurprise().forecast(price[:o], inputs[:o], [1, 3])
    later = price.copy()
    later[o + 1:] *= 3.0
    b = CropSurprise().forecast(later[:o], inputs[:o], [1, 3])
    assert a == b


def test_crop_surprise_needs_eight_pairs():
    price, inputs = _data(years=4)  # by 2002-07, h=6 pairs start <= 2002-01: 2 seasons x 3 = 6
    o = pd.Period("2002-07", "M")
    got = CropSurprise().forecast(price[:o], inputs[:o], [6])
    assert got == {6: float(price[o])}


def test_stale_surprise_from_last_season_is_not_used():
    price, inputs = _data()
    o = pd.Period("2010-07", "M")
    stale = inputs.copy()
    stale.loc[o, "crop_season"] = 2009  # this season's estimate not out yet
    got = CropSurprise().forecast(price[:o], stale[:o], [1])
    assert got == {1: float(price[o])}


def test_registered():
    assert REGISTRY["crop_surprise"]().name == "crop_surprise"
