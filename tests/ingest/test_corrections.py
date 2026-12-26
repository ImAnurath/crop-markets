"""Months the UN's monthly figures count twice: found with the yearly totals, halved on reading."""

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from hazelnut import crops
from hazelnut.ingest import comtrade, store

# Every crop on the site; data still being loaded for a crop without a folder does not count.
SLUGS = sorted(slug for slug, spec in crops.fetch_specs().items() if spec.comtrade)


def year_of(values, code="1001", flow="X", year=2016, kg=2.0):
    """World rows for the months 1, 2, ... of a year, and one country with half of each."""
    rows = [(f"{year}-{m:02d}", flow, code, partner, kg * usd * part, usd * part)
            for m, usd in enumerate(values, 1) if usd is not None for partner, part in ((0, 1.0), (276, 0.5))]
    return pd.DataFrame(rows, columns=comtrade.COLUMNS)


def total(usd, code="1001", flow="X", year=2016, kg=2.0):
    return pd.DataFrame([(str(year), flow, code, 0, kg * usd, usd)], columns=comtrade.COLUMNS)


REAL = [100.0, 110, 90, 120, 105, 95, 130, 80, 115, 125, 85, 140]
DOUBLED = [v * 2 if m == 6 else v for m, v in enumerate(REAL, 1)]


def test_a_doubled_month_is_found_and_halved():
    stored = year_of(DOUBLED)
    found = comtrade.find_doubled(stored, total(sum(REAL)))
    assert found[["date", "flow", "hs_code", "factor"]].values.tolist() == [["2016-06", "X", "1001", 0.5]]
    assert found[["month_usd", "monthly_sum", "yearly_total"]].values.tolist() == [[190, sum(DOUBLED), sum(REAL)]]
    assert_frame_equal(comtrade.corrected(stored, found), year_of(REAL))


def test_a_real_peak_the_yearly_total_confirms_is_left_alone():
    assert comtrade.find_doubled(year_of(DOUBLED), total(sum(DOUBLED))).empty


def test_a_difference_no_month_explains_gives_no_correction():
    assert comtrade.find_doubled(year_of(DOUBLED), total(sum(REAL) - 20)).empty


def test_the_month_that_fits_best_is_the_one_corrected():
    # Half of 190 is 95, and so nearly is half of 191: only the exact one is doubled.
    values = [191.0 if m == 1 else v for m, v in enumerate(DOUBLED, 1)]
    found = comtrade.find_doubled(year_of(values), total(sum(values) - 95))
    assert found["date"].tolist() == ["2016-06"]


def test_two_months_that_fit_equally_well_give_no_correction():
    values = [190.0 if m == 1 else v for m, v in enumerate(DOUBLED, 1)]
    assert comtrade.find_doubled(year_of(values), total(sum(values) - 95)).empty


def test_an_incomplete_year_or_a_missing_yearly_total_gives_no_correction():
    assert comtrade.find_doubled(year_of(DOUBLED[:11]), total(sum(REAL[:11]))).empty
    assert comtrade.find_doubled(year_of(DOUBLED), total(sum(REAL), year=2015)).empty
    assert comtrade.find_doubled(year_of(DOUBLED), total(sum(REAL), flow="M")).empty


def test_a_month_without_trade_in_one_product_does_not_make_the_year_incomplete():
    """The UN sends no row for it; the other products show that the month was fetched."""
    no_march = [None if m == 3 else v for m, v in enumerate(DOUBLED, 1)]
    stored = pd.concat([year_of(no_march), year_of(REAL, code="1101")], ignore_index=True)
    yearly = pd.concat([total(sum(REAL) - REAL[2]), total(sum(REAL), code="1101")])
    assert comtrade.find_doubled(stored, yearly)[["date", "hs_code"]].values.tolist() == [["2016-06", "1001"]]


def test_only_the_listed_month_product_and_direction_change():
    stored = pd.concat([year_of(DOUBLED), year_of(DOUBLED, flow="M"), year_of(DOUBLED, code="1101")],
                       ignore_index=True)
    before = stored.copy()
    fixed = comtrade.corrected(stored, comtrade.find_doubled(year_of(DOUBLED), total(sum(REAL))))
    assert_frame_equal(stored, before)  # the input is not changed
    changed = stored[(fixed[["usd", "net_kg"]] != stored[["usd", "net_kg"]]).any(axis=1)]
    assert changed[["date", "flow", "hs_code"]].drop_duplicates().values.tolist() == [["2016-06", "X", "1001"]]
    assert set(changed["partner"]) == {0, 276}


def test_reading_corrects_and_the_store_keeps_what_the_un_sent(tmp_path):
    store.upsert("comtrade", "wheat", year_of(DOUBLED), comtrade.KEYS, tmp_path)
    corrections = comtrade.find_doubled(year_of(DOUBLED), total(sum(REAL)))
    assert_frame_equal(comtrade.read_corrected("wheat", tmp_path, corrections),
                       comtrade.corrected(store.read("comtrade", "wheat", tmp_path), corrections))
    assert store.read("comtrade", "wheat", tmp_path)["usd"].max() == 190
    assert comtrade.read_corrected("no-such-crop", tmp_path, corrections).empty


@pytest.mark.parametrize("slug", SLUGS)
def test_committed_corrections_still_match_the_store(slug):
    """If the UN repairs a month and it is fetched again, halving it would be wrong."""
    corrections, stored = comtrade.corrections(), store.read("comtrade", slug)
    assert not corrections.duplicated(["date", "flow", "hs_code"]).any()
    world = stored[stored["partner"] == 0].merge(corrections, on=["date", "flow", "hs_code"])
    assert len(world) and (world["usd"] == world["month_usd"]).all()
    # What is left after halving is the UN's own yearly total.
    left = world["monthly_sum"] - world["usd"] * (1 - world["factor"])
    assert (left - world["yearly_total"]).abs().max() < 0.001 * world["yearly_total"].min()


def test_a_crop_sold_only_in_summer_is_checked_too():
    def rows(year, sales):
        return pd.DataFrame([(f"{year}-{m:02d}", "X", "080929", 0, usd * 2.0, float(usd)) for m, usd in sales.items()],
                            columns=comtrade.COLUMNS)
    total = pd.DataFrame([(str(y), "X", "080929", 0, 360.0, 180.0) for y in (2016, 2017)], columns=comtrade.COLUMNS)
    months = pd.concat([rows(2016, {5: 30, 6: 200, 7: 50}), rows(2017, {5: 30, 6: 200, 7: 50})])
    # 2017 may not be loaded to its end yet, 2016 is: there are months after it.
    assert comtrade.find_doubled(months, total)["date"].tolist() == ["2016-06"]
