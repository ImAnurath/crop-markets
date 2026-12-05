import numpy as np
import pandas as pd
import pytest

from hazelnut.forecast.dataset import (
    DATA_DIR,
    cpi_feature,
    crop_feature,
    exports_feature,
    fao_feature,
    frost_feature,
    fx_feature,
    load_dataset,
    national_crop_feature,
    target_series,
    volume_feature,
)


def M(s: str) -> pd.Period:
    return pd.Period(s, "M")


def months(start: str, end: str) -> pd.PeriodIndex:
    return pd.period_range(start, end, freq="M")


def test_crop_estimate_visible_from_august():
    crop = pd.DataFrame({"year": [2022, 2023], "estimate_t": [100.0, 50.0]})
    f = crop_feature(crop, months("2023-06", "2023-09"))
    assert f.loc[M("2023-07"), "crop_estimate_t"] == 100.0
    assert f.loc[M("2023-08"), "crop_estimate_t"] == 50.0
    assert f.loc[M("2023-08"), "crop_change"] == pytest.approx(np.log(0.5))


def test_national_crop_follows_visible_from():
    national = pd.DataFrame({
        "year": [2016, 2017, 2018],
        "estimate_t": [400.0, 800.0, 600.0],
        "visible_from": ["2016-08", "2017-08", "2018-11"],  # 2018 announced late
    })
    f = national_crop_feature(national, months("2016-07", "2018-12"))
    assert f[["nat_crop_estimate_t", "nat_crop_change"]].loc[M("2016-07")].isna().all()
    assert f.loc[M("2017-07"), "nat_crop_estimate_t"] == 400.0
    assert f.loc[M("2017-08"), "nat_crop_change"] == pytest.approx(np.log(2.0))
    # August-October 2018 still show the 2017 estimate; 2018 appears in November.
    assert (f.loc[M("2018-08"):M("2018-10"), "nat_crop_estimate_t"] == 800.0).all()
    assert f.loc[M("2018-11"), "nat_crop_estimate_t"] == 600.0
    assert f.loc[M("2018-11"), "nat_crop_change"] == pytest.approx(np.log(0.75))


def test_national_crop_rows_ignore_later_years():
    """No leak: a row never changes when a year that becomes visible later is edited."""
    base = pd.DataFrame({
        "year": [2016, 2017, 2018],
        "estimate_t": [400.0, 800.0, 600.0],
        "visible_from": ["2016-08", "2017-08", "2018-08"],
    })
    edited = base.assign(estimate_t=[400.0, 800.0, 9999.0])
    idx = months("2016-01", "2018-07")
    pd.testing.assert_frame_equal(
        national_crop_feature(base, idx), national_crop_feature(edited, idx)
    )


def test_frost_visible_from_may():
    # 2013: no frost anywhere. 2014: 2 frost days in March-April at "a", 0 at "b" -> mean 1.0.
    # A frost day in February 2014 must not count.
    rows = [
        ("2013-03-10", 2.0, "a"), ("2013-04-10", 1.0, "b"),
        ("2014-02-10", -5.0, "a"),
        ("2014-03-10", -1.0, "a"), ("2014-04-02", -0.5, "a"), ("2014-04-03", 3.0, "a"),
        ("2014-03-10", 4.0, "b"), ("2014-04-10", 0.0, "b"),
    ]
    weather = pd.DataFrame(rows, columns=["date", "temperature_2m_min", "location"])
    f = frost_feature(weather, months("2014-04", "2014-05"))
    assert f.name == "frost_days"
    assert f.loc[M("2014-04")] == 0.0
    assert f.loc[M("2014-05")] == 1.0


def test_fao_year_visible_from_december_next_year():
    fao = pd.DataFrame({
        "area": ["Türkiye", "Türkiye", "Türkiye", "Italy"],
        "element": ["Production", "Production", "Area harvested", "Production"],
        "year": [2019, 2020, 2020, 2020],
        "unit": ["t", "t", "ha", "t"],
        "value": [10.0, 20.0, 999.0, 555.0],
    })
    f = fao_feature(fao, months("2021-11", "2021-12"))
    assert f.name == "fao_production_t"
    assert f.loc[M("2021-11")] == 10.0
    assert f.loc[M("2021-12")] == 20.0


def test_exports_lag_three_months():
    comtrade = pd.DataFrame({
        "month": ["2020-03", "2020-03", "2020-03", "2020-04"],
        "hs_code": [80222, 80222, 80221, 80222],
        "product": ["shelled", "shelled", "in_shell", "shelled"],
        "partner": ["World", "Germany", "World", "World"],
        "net_kg": [7.0, 100.0, 50.0, 9.0],
    })
    f = exports_feature(comtrade, months("2020-05", "2020-07"))
    assert f.name == "exports_kg"
    assert np.isnan(f.loc[M("2020-05")])
    assert f.loc[M("2020-06")] == 7.0
    assert f.loc[M("2020-07")] == 9.0


def test_cpi_lag_one_month():
    cpi = pd.DataFrame({"month": ["2020-05", "2020-06"], "cpi": [3.0, 4.0]})
    f = cpi_feature(cpi, months("2020-06", "2020-06"))
    assert f.name == "cpi"
    assert f.loc[M("2020-06")] == 3.0


def test_fx_old_lira_converted():
    price = pd.DataFrame({
        "year": [1995, 2010], "month": [1, 1],
        "usd_try": [40000.0, 1.5], "old_lira": [True, False],
    })
    f = fx_feature(price, pd.PeriodIndex([M("1995-01"), M("2010-01")]))
    assert f.name == "usd_try"
    assert f.loc[M("1995-01")] == pytest.approx(0.04)
    assert f.loc[M("2010-01")] == 1.5


def test_volume_sums_buyers_and_duplicate_august():
    volume = pd.DataFrame({
        "season": [2019, 2019, 2020, 2020],
        "year": [2020, 2020, 2020, 2020],
        "month": [8, 8, 8, 9],
        "buyer": ["trader", "tmo", "trader", "trader"],
        "quantity_kg": [10, 20, 5, 1],
    })
    f = volume_feature(volume, months("2020-08", "2020-08"))
    assert f.name == "volume_kg"
    assert f.loc[M("2020-08")] == 35


def test_target_keeps_missing_months_as_nan():
    price = pd.DataFrame({
        "year": [1994, 1995, 1995, 1995], "month": [12, 1, 2, 4],
        "price_avg_usd": [9.0, 1.0, 2.0, 4.0],
    })
    t = target_series(price)
    assert t.name == "price_usd"
    assert list(t.index) == list(months("1995-01", "1995-04"))
    assert np.isnan(t.loc[M("1995-03")])
    assert t.loc[M("1995-04")] == 4.0


@pytest.mark.skipif(not (DATA_DIR / "giresun_monthly_price.csv").exists(), reason="data/interim not built")
def test_real_data_shapes():
    target, inputs = load_dataset()
    assert target.index[0] == M("1995-01")
    assert not target.isna().any()
    assert inputs.index.equals(target.index)
    assert np.isfinite(inputs.loc[M("2015-08"), "crop_change"])
    assert np.isfinite(inputs.loc[M("2015-08"), "nat_crop_change"])
    assert inputs.loc[M("2018-10"), "nat_crop_estimate_t"] == inputs.loc[M("2018-07"), "nat_crop_estimate_t"]


def test_periods_are_fixed_dates():
    from hazelnut.forecast import dataset as d

    M = lambda s: pd.Period(s, "M")  # noqa: E731
    assert (d.SELECTION_START, d.SELECTION_END) == (M("2005-02"), M("2014-12"))
    assert (d.CONFIRMATION_START, d.CONFIRMATION_END) == (M("2015-01"), M("2024-09"))
    assert (d.SEEN_START, d.SEEN_END) == (M("2024-10"), M("2026-09"))
    assert d.FIRST_ORIGIN + 1 == d.SELECTION_START
    assert not hasattr(d, "HOLDOUT_MONTHS")


_REAL = pytest.mark.skipif(not (DATA_DIR / "giresun_monthly_price.csv").exists(),
                           reason="data/interim not built")


def _interim_without(tmp_path, *missing):
    import shutil

    tmp_path.mkdir(exist_ok=True)
    for f in DATA_DIR.glob("*.csv"):
        if f.name not in missing:
            shutil.copy(f, tmp_path / f.name)
    return tmp_path


@_REAL
def test_a_missing_input_table_becomes_empty_columns_when_not_strict(tmp_path):
    from hazelnut.forecast.dataset import load_dataset_try

    data = _interim_without(tmp_path, "comtrade_monthly.csv", "fx_daily.csv")
    full_target, full_inputs = load_dataset()
    target, inputs = load_dataset(data, strict=False)
    assert target.equals(full_target) and list(inputs.columns) == list(full_inputs.columns)
    assert inputs["exports_kg"].isna().all()
    assert inputs["usd_try"].equals(full_inputs["usd_try"])
    _, lira_inputs = load_dataset_try(data, strict=False)
    assert lira_inputs["usd_try_eom"].isna().all()


@_REAL
def test_missing_tables_still_fail_by_default_and_prices_are_always_required(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_dataset(_interim_without(tmp_path / "a", "comtrade_monthly.csv"))
    with pytest.raises(FileNotFoundError):
        load_dataset(_interim_without(tmp_path / "b", "giresun_monthly_price.csv"), strict=False)


# --- Wave 2 inputs: crop-estimate surprise and TMO gap ---

from hazelnut.forecast.dataset import (  # noqa: E402
    build_inputs,
    crop_surprise_feature,
    load_tables,
    tmo_feature,
)

ANN_COLS = ["year", "scope", "source", "estimate_t", "announced", "date_precision",
            "source_url", "note"]


def _ann(rows):
    return pd.DataFrame([dict(zip(ANN_COLS, r)) for r in rows], columns=ANN_COLS)


def _national(rows):
    return pd.DataFrame(rows, columns=["year", "estimate_t", "visible_from"])


def test_crop_surprise_waits_for_the_announcement():
    national = _national([(2015, 600.0, "2015-08"), (2016, 470.0, "2016-08")])
    ann = _ann([(2016, "national", "Ministry", 480.0, "2016-07-12", "day", "http://x", "")])
    f = crop_surprise_feature(ann, national, months("2016-05", "2016-08"))
    assert f.loc[M("2016-06"), "crop_surprise"] != pytest.approx(np.log(480 / 600))
    assert f.loc[M("2016-07"), "crop_surprise"] == pytest.approx(np.log(480 / 600))
    assert f.loc[M("2016-08"), "crop_surprise"] == pytest.approx(np.log(480 / 600))


def test_unverified_estimate_known_a_month_after_visible_from():
    national = _national([(2018, 500.0, "2018-08"), (2019, 770.0, "2019-08")])
    ann = _ann([(2019, "national", "Ministry", 776.0, "", "unverified", "http://x", "")])
    f = crop_surprise_feature(ann, national, months("2019-07", "2019-10"))
    assert f.loc[M("2019-08"), "crop_surprise"] != pytest.approx(np.log(776 / 500))
    assert f.loc[M("2019-09"), "crop_surprise"] == pytest.approx(np.log(776 / 500))
    # A year with no Ministry row uses the national file, also from visible_from + 1.
    assert np.isnan(f.loc[M("2019-07"), "crop_surprise"])  # 2017 is absent: no 2018 change


def test_crop_vs_kfmib_from_the_later_announcement():
    national = _national([(2025, 450.0, "2025-08"), (2026, 700.0, "2026-08")])
    ann = _ann([
        (2026, "national", "Ministry", 705.0, "2026-07-28", "day", "http://x", ""),
        (2026, "national", "KFMİB expert panel", 805.0, "2026-08-02", "day", "http://x", ""),
    ])
    f = crop_surprise_feature(ann, national, months("2026-06", "2026-09"))
    assert np.isnan(f.loc[M("2026-07"), "crop_vs_kfmib"])
    assert f.loc[M("2026-08"), "crop_vs_kfmib"] == pytest.approx(np.log(705 / 805))
    assert f.loc[M("2026-07"), "crop_surprise"] == pytest.approx(np.log(705 / 450))


def test_tmo_gap_first_announcement_only_and_nan_without_purchase():
    tmo = pd.DataFrame({
        "season": [2017, 2017, 2018, 2019],
        "announced": ["2017-08-17", "2017-10-01", "", "2019-08-05"],
        "date_precision": ["day", "day", "none", "day"],
        "price_try_per_kg": [10.0, 12.0, np.nan, 20.0],
        "source_url": ["http://x"] * 4, "note": [""] * 4,
    })
    idx = months("2017-07", "2019-09")
    price = pd.Series(8.0, index=idx)
    g = tmo_feature(tmo, price, idx)
    assert g.name == "tmo_gap"
    assert np.isnan(g[M("2017-07")])
    assert g[M("2017-08")] == pytest.approx(np.log(10 / 8))
    assert g[M("2017-11")] == pytest.approx(np.log(10 / 8))  # the revision is ignored
    assert g[M("2018-07")] == pytest.approx(np.log(10 / 8))  # 11 months after
    assert np.isnan(g[M("2018-08")])  # 12 months after: dropped (2018 had no purchase)
    assert np.isnan(g[M("2018-09")])  # 13 months after
    assert g[M("2019-08")] == pytest.approx(np.log(20 / 8))


@_REAL
def test_new_inputs_leave_existing_columns_unchanged():
    tables = load_tables()
    old = {k: v for k, v in tables.items() if k not in ("crop_announcements", "tmo")}
    with_new, without = build_inputs(tables), build_inputs(old)
    pd.testing.assert_frame_equal(with_new[without.columns], without)
    for col in ("crop_surprise", "crop_vs_kfmib", "tmo_gap"):
        assert col in with_new.columns
