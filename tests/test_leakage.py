"""The future-shuffle leakage check (sprint Wave 2)."""

import numpy as np
import pandas as pd
import pytest

from hazelnut.forecast.dataset import DATA_DIR, build_inputs, load_tables
from hazelnut.forecast.leakage import CUTOFFS, KNOWN_FROM, future_shuffle_check


def _price_table(n=48):
    idx = pd.period_range("2010-01", periods=n, freq="M")
    return pd.DataFrame({"year": idx.year, "month": idx.month,
                         "price_avg_usd": np.linspace(3, 6, n), "usd_try": 1.5,
                         "price_avg_try": np.linspace(4, 9, n), "old_lira": False})


def _toy_build(tables):
    p = tables["giresun_price"]
    idx = pd.PeriodIndex([pd.Period(year=y, month=m, freq="M")
                          for y, m in zip(p["year"], p["month"])])
    s = pd.Series(p["price_avg_usd"].to_numpy(), index=idx).sort_index()
    return pd.DataFrame({"now": s, "next_month": s.shift(-1)})


def test_future_shuffle_catches_a_leak():
    tables = {"giresun_price": _price_table()}
    found = future_shuffle_check(tables, [pd.Period("2011-06", "M")], build=_toy_build)
    assert found == ["giresun_price @ 2011-06: next_month"]


def test_future_shuffle_passes_an_honest_feature():
    tables = {"giresun_price": _price_table()}
    honest = lambda t: _toy_build(t)[["now"]]  # noqa: E731
    assert future_shuffle_check(tables, [pd.Period("2011-06", "M")], build=honest) == []


def test_every_loaded_table_has_a_known_from_rule():
    assert {"giresun_price", "giresun_crop", "giresun_volume", "weather", "comtrade",
            "faostat", "cpi", "national_crop", "crop_announcements", "tmo"} <= set(KNOWN_FROM)
    assert len(CUTOFFS) == 12


@pytest.mark.skipif(not (DATA_DIR / "giresun_monthly_price.csv").exists(),
                    reason="data/interim not built")
def test_future_shuffle_passes_on_real_tables():
    assert future_shuffle_check(load_tables(), CUTOFFS, build=build_inputs) == []
