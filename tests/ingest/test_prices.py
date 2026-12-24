import numpy as np
import pandas as pd
import pytest

from hazelnut.ingest.prices import clean_daily, exchange_monthly, headline_monthly


def day(date, price, kg=1000.0, exchange="A"):
    return {"date": date, "exchange": exchange, "price_avg": price, "quantity_kg": kg}


def month(name, prices, **kwargs):
    return [day(f"{name}-{i + 1:02d}", p, **kwargs) for i, p in enumerate(prices)]


def monthly(clean):
    return exchange_monthly(clean).set_index("month")["try_kg"]


def test_per_tonne_row_becomes_per_kg():
    clean, q = clean_daily(pd.DataFrame(month("2024-06", [16.5, 16.8, 16623.0, 17.2, 17.0])))
    assert 16.623 in clean["price_avg"].tolist()
    assert (q.rows, q.unit_fixed, q.dropped) == (5, 1, 0)


def test_whole_month_per_tonne_is_still_fixed():
    rows = month("2026-05", [35.0, 35.2]) + month("2026-06", [35000.0] * 3) + month("2026-07", [35.1, 34.9])
    clean, q = clean_daily(pd.DataFrame(rows))
    assert monthly(clean)["2026-06"] == pytest.approx(35.0)
    assert (q.unit_fixed, q.dropped) == (3, 0)


def test_far_row_is_dropped():
    clean, q = clean_daily(pd.DataFrame(month("2024-06", [12.0, 12.5, 2202.86, 13.0, 0.5, 12.8])))
    assert q.dropped == 2 and clean["price_avg"].between(12, 13).all()
    assert q.dropped_kg_share == pytest.approx(2 / 6)


def test_fast_real_rise_is_kept():
    rows = month("2021-10", [100.0] * 3) + month("2021-11", [150.0] * 3) + month("2021-12", [210.0] * 3)
    _, q = clean_daily(pd.DataFrame(rows))
    assert (q.unit_fixed, q.dropped) == (0, 0)


def test_zero_quantity_rows_are_ignored():
    rows = month("2024-06", [12.0, 12.4]) + [day("2024-06-20", 19.0, kg=0.0)]
    clean, _ = clean_daily(pd.DataFrame(rows))
    assert monthly(clean)["2024-06"] == pytest.approx(12.2)


def test_exchange_month_is_weighted_by_volume():
    rows = [day("2024-06-01", 10.0, kg=3000.0), day("2024-06-02", 14.0, kg=1000.0)]
    ex = exchange_monthly(pd.DataFrame(rows)).iloc[0]
    assert (ex.try_kg, ex.quantity_kg, ex.trade_days) == (11.0, 4000.0, 2)


def test_headline_is_the_median_of_exchanges():
    rows = [day("2024-06-01", 10.0, exchange="A"), day("2024-06-01", 11.0, exchange="B"),
            day("2024-06-01", 20.0, kg=18000.0, exchange="C")]
    head = headline_monthly(exchange_monthly(pd.DataFrame(rows)), "2024-06", "2024-06")
    assert head.to_dict("records") == [{"month": "2024-06", "try_kg": 11.0, "exchanges": 3}]


def test_month_without_trades_is_an_empty_row():
    ex = exchange_monthly(pd.DataFrame(month("2024-05", [10.0]) + month("2024-07", [12.0])))
    head = headline_monthly(ex, "2024-05", "2024-07")
    assert head["month"].tolist() == ["2024-05", "2024-06", "2024-07"]
    assert np.isnan(head["try_kg"].iloc[1]) and head["exchanges"].iloc[1] == 0
