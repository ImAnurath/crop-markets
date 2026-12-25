"""The grouped small countries (9001, 9002) are shown as "Other", never as a country."""

import csv

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from hazelnut.crops.hazelnut import data as hazelnut_data
from hazelnut.crops.sunflower import data as sunflower_data
from hazelnut.ingest import comtrade
from hazelnut.site import crop_tables as ct
from hazelnut.site import i18n, outlook_tables
from hazelnut.site import page_helpers as ph

NAMES = pd.DataFrame({"partner": [0, *range(1, 41)], "name": ["World", *(f"P{i}" for i in range(1, 41))]})
OIL = {"151211": "oil", "151219": "oil"}
# Small countries add up to more than any one country, so a ranking that counts them is wrong.
MONTHS = [f"2024-{m:02d}" for m in range(1, 13)]


def full(no_weight=(), codes=tuple(OIL), flow="M"):
    rows = []
    for date in MONTHS:
        for code in codes:
            kg = {p: 0.0 if p in no_weight else 100.0 - p for p in range(1, 41)}
            rows += [(date, flow, code, 0, sum(kg.values()), sum(200.0 - p for p in kg))]
            rows += [(date, flow, code, p, kg[p], 200.0 - p) for p in kg]
    return pd.DataFrame(rows, columns=comtrade.COLUMNS)


def kept(codes=tuple(OIL), flow="M", count=12):
    return pd.DataFrame([(flow, c, p) for c in codes for p in range(1, count + 1)],
                        columns=["flow", "hs_code", "partner"])


def tables(rows):
    return {"comtrade": rows, "partners": NAMES}


@pytest.fixture(params=[(), (30, 31)], ids=["all weights known", "two weights unknown"])
def both(request):
    rows = full(no_weight=request.param)
    return rows, comtrade.trim(rows, kept())


def test_the_ten_largest_and_other_are_the_same_as_with_every_country(both):
    top = [ct.top_partners(ct.trade_monthly(tables(r), OIL), "import", "oil") for r in both]
    assert_frame_equal(*top)
    assert top[1]["partner"].tolist() == [*(f"P{i}" for i in range(1, 11)), "Other"]


def test_yearly_and_quarterly_shares_never_rank_other(both):
    yearly = [ph.yearly_shares(ct.trade_monthly(tables(r), OIL), "oil") for r in both]
    assert_frame_equal(*yearly)
    assert list(yearly[1]) == ["P1", "P2", "P3", "P4", "P5"]
    quarterly = [sunflower_data.supplier_shares(tables(r)) for r in both]
    assert_frame_equal(*quarterly)
    assert set(quarterly[1]["partner"]) == {"P1", "P2", "P3", "P4", "P5", "Other"}


def test_an_unknown_weight_does_not_hide_the_known_ones(both):
    trade = [ct.trade_monthly(tables(r), OIL) for r in both]
    kg = [t[t["partner"] != "World"]["net_kg"].sum() for t in trade]
    assert kg[0] == kg[1] and trade[0]["usd"].sum() == trade[1]["usd"].sum()
    world = [outlook_tables.world_tonnes(t, "import", "oil") for t in trade]
    pd.testing.assert_series_equal(*world)


def test_hazelnut_ranking_and_months_without_a_world_weight():
    rows = full(no_weight=(40,), codes=("080222",), flow="X")
    rows.loc[rows["partner"] == 40, "usd"] = 1.0  # so the others cover 99% of the value
    rows.loc[rows["partner"] == 0, ["net_kg", "usd"]] = [0.0, sum(200.0 - p for p in range(1, 40)) + 1]
    names = dict(NAMES.itertuples(index=False))
    made = [comtrade.hazelnut_monthly(r, names) for r in (rows, comtrade.trim(rows, kept(("080222",), "X")))]
    top = [hazelnut_data.exports_top({"comtrade": m}) for m in made]
    assert_frame_equal(*top)
    assert top[1]["partner"].tolist().count("Other") == 1 and top[1]["partner"].iloc[-1] == "Other"
    pd.testing.assert_series_equal(*[outlook_tables.world_tonnes(m) for m in made])
    assert outlook_tables.world_tonnes(made[1]).notna().all()


def test_other_is_not_reported_as_a_country_without_a_name(tmp_path):
    (tmp_path / "wheat").mkdir()
    with (tmp_path / "wheat" / "trade_monthly.csv").open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([["partner"], ["World"], ["Other"], ["Atlantis"]])
    assert i18n.missing_countries(tmp_path) == ["Atlantis"]


@pytest.mark.parametrize("lang, word", [("en", "Other"), ("tr", "Diğer")])
def test_the_workbook_shows_other_in_both_languages(monkeypatch, lang, word):
    monkeypatch.setattr(i18n, "LANG", lang)
    assert word in ct.partner_label("Other")
