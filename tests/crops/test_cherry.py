import numpy as np
import pandas as pd
import pytest

from hazelnut.crops.cherry import analyses as own
from hazelnut.crops.cherry import data as cherry
from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0], "name": ["World"]})


def rates(first, last):
    days = pd.date_range(f"{first}-01", pd.Period(last, "M").end_time.normalize())
    return pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})


def market(by_month):
    """Six market days a month at the given price in TL."""
    return pd.DataFrame([(f"{m}-{day:02d}", "cherry", "KIRAZ", "KG", price, price)
                         for m, price in by_month.items() for day in range(1, 7)],
                        columns=["date", "product", "name", "unit", "low", "high"])


@pytest.fixture
def tables():
    """Two seasons: 100 then 50 tonnes at 2 USD per kg, harvests of 1,000 and 500 tonnes."""
    rows = [(f"{year}-{m:02d}", "X", code, 0, kg / 5, 2 * kg / 5)
            for year, code, kg in ((2011, "080920", 100e3), (2012, "080929", 50e3)) for m in range(4, 9)]
    rows += [("2011-12", "X", "080920", 0, 9e6, 9e6), ("2012-12", "X", "080929", 0, 9e6, 9e6)]  # out of season
    fao = pd.DataFrame({"area_code": 223, "area": "Türkiye", "item": "Cherries", "element": "Production",
                        "year": [2011, 2012], "unit": "t", "value": [1000.0, 500.0]})
    prices = {f"{y}-{m:02d}": p for y in (2011, 2012) for m, p in ((5, 6.0), (6, 4.0), (7, 2.0))}
    return {"comtrade": pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"]),
            "partners": PARTNERS, "faostat_crops": fao, "izmir": market(prices), "fx_daily": rates("2011-01", "2012-12")}


def years(rows):
    """(year, harvest change, export change) as a harvest_exports table; the levels do not matter."""
    d = pd.DataFrame(rows, columns=["year", "harvest_change", "export_change"])
    return d.assign(production_t=1000.0, export_t=100.0, share=0.1, estimate=False)


def test_season_values_join_both_codes_and_leave_out_other_months(tables):
    s = cherry.season_values(tables).set_index("year")
    assert s["export_t"].tolist() == pytest.approx([100, 50])
    assert s["export_usd_kg"].tolist() == pytest.approx([2, 2])
    assert s["izmir_usd_kg"].tolist() == pytest.approx([2, 2])  # 4 TL on average, at 2 TL a dollar


def test_a_market_season_without_june_has_no_average(tables):
    tables["izmir"] = tables["izmir"][~tables["izmir"]["date"].str.startswith("2012-06")]
    s = cherry.season_values(tables).set_index("year")["izmir_usd_kg"]
    assert s[2011] == pytest.approx(2) and np.isnan(s[2012])


def test_unit_values_leave_out_a_few_parcels(tables):
    tables["comtrade"].loc[0, ["net_kg", "usd"]] = [100.0, 900.0]
    months = cherry.unit_values(tables)["month"]
    assert "2011-04" not in set(months) and "2011-05" in set(months)
    assert "2011-12" not in set(months)  # real trade, but out of season


def test_harvest_exports_gives_share_and_changes(tables):
    d = cherry.harvest_exports(tables).set_index("year")
    assert d["share"].tolist() == pytest.approx([0.1, 0.1])
    assert np.isnan(d.loc[2011, "export_change"])
    assert d.loc[2012, ["harvest_change", "export_change"]].tolist() == pytest.approx([-0.5, -0.5])


def test_months_outside_the_market_season_are_left_out(tmp_path):
    folder = tmp_path / "izmir" / "cherry"
    folder.mkdir(parents=True)
    market({"2024-04": 200.0, "2024-05": 100.0, "2024-09": 90.0}).to_csv(folder / "2024.csv", index=False)
    kept = cherry.load_store("cherry", tmp_path)["izmir"]
    assert kept["date"].str[:7].unique().tolist() == ["2024-05"]


def test_the_frost_year_and_the_jump_after_it_do_not_draw_the_line():
    d = years([(y, 0.1, 0.1) for y in range(2010, 2015)] + [(2025, -0.7, -0.9), (2026, 3.0, 10.0)])
    assert own.ordinary_changes(d)["year"].max() == 2014


def test_weakest_link_leaves_out_the_year_that_carries_it():
    d = years([(2006, 0.1, -0.1), (2007, -0.1, 0.1), (2008, 0.05, -0.05), (2009, 5.0, 5.0)])
    assert d["harvest_change"].corr(d["export_change"]) > 0.9
    assert own.weakest_link(d) == pytest.approx(-1.0)
    assert own.harvest_found(d).startswith("Not clearly")


def test_together_counts_the_same_direction_and_what_chance_gives():
    d = years([(2006, 0.1, 0.2), (2007, 0.1, -0.2), (2008, -0.1, -0.2), (2009, -0.1, 0.2)])
    assert own.together(d) == (2, 2.0)


def test_the_frost_sentence_says_whether_exports_came_back():
    d = years([(2024, 0.0, 0.0), (2025, -0.7, -0.9), (2026, 3.0, 10.0)])
    d["export_t"] = [100.0, 10.0, 110.0]
    assert "above the 100 tonnes" in own.frost_found(d)
    d["export_t"] = [100.0, 10.0, 90.0]
    assert "still below the 100 tonnes" in own.frost_found(d)
    assert own.frost_found(d.assign(export_change=0.1)) is None


def test_earlier_frosts_are_called_usual_only_within_the_other_years():
    d = years([(2013, 0.1, 0.3), (2014, 0.1, -0.1), (2015, 0.1, -0.2), (2016, 0.1, 0.2), (2021, 0.1, -0.25)])
    assert "common" in own.local_frosts(d)[1] and "no clear mark" in own.local_frosts(d)[0]
    d.loc[d["year"] == 2021, "export_change"] = -0.6
    assert "common" not in own.local_frosts(d)[1] and "no clear mark" not in own.local_frosts(d)[0]


@pytest.fixture(scope="module")
def committed():
    return pd.read_csv(SITE_DIR / "data" / "cherry" / "harvest_exports.csv")


@pytest.mark.committed_data
def test_published_figures(committed):
    """TÜİK's harvests of 2024 and 2025; the exporters' union counted 68,737 t to 10 August 2026."""
    y = committed.set_index("year")
    assert y.loc[2024, "production_t"] == 726_500 and y.loc[2025, "production_t"] == 213_300
    assert 68_737 < y.loc[2026, "export_t"] < 68_737 * 1.05


@pytest.mark.committed_data
def test_the_typed_claims_hold(committed):
    """The overview says "about 10%" and "four months, May to August"; crop.yml says 99% of each year."""
    ordinary = committed[committed["year"].between(2015, 2024) | (committed["year"] == 2026)]
    assert ordinary["share"].mean() == pytest.approx(0.10, abs=0.015)
    trade = ct.trade_monthly(cherry.load_store("cherry", store.STORE), cherry.SPEC.products)
    t = trade[(trade["flow"] == "export") & (trade["partner"] == "World")]
    month = t["month"].str[5:7].astype(int)
    assert t.loc[month.between(5, 8), "net_kg"].sum() / t["net_kg"].sum() > 0.99
    by_year = t.assign(year=t["month"].str[:4], inside=t["net_kg"].where(month.between(4, 8), 0)).groupby("year")
    assert (by_year["inside"].sum() / by_year["net_kg"].sum()).min() > 0.985


@pytest.mark.committed_data
def test_the_market_listed_no_salihli_cherries_apart_in_2025():
    """The price source and the frost page say so."""
    names = {y: set(pd.read_csv(store.STORE / "izmir" / "cherry" / f"{y}.csv")["product"]) for y in (2024, 2025, 2026)}
    assert "salihli" not in names[2025] and "salihli" in names[2024] & names[2026]


@pytest.mark.committed_data
def test_what_the_pages_say_today(committed):
    assert "fell 91%" in own.frost_found(committed) and "above the" in own.frost_found(committed)
    assert own.harvest_found(committed).startswith("Usually")
    assert own.share_text(committed) == "Between 8% and 17% in all years but 2025, when it was 3%."
    assert "no clear mark" in own.local_frosts(committed)[0]
