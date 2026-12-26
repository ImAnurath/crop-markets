import numpy as np
import pandas as pd
import pytest

from hazelnut.crops.lemon import analyses as own
from hazelnut.crops.lemon import data as lemon
from hazelnut.ingest import comtrade, store
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0], "name": ["World"]})


def rates(first, last):
    days = pd.date_range(f"{first}-01", pd.Period(last, "M").end_time.normalize())
    return pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})


def market(by_month, name="LIMON"):
    """Six market days a month at the given price in TL."""
    return pd.DataFrame([(f"{m}-{day:02d}", "lemon", name, "KG", price, price)
                         for m, price in by_month.items() for day in range(1, 7)],
                        columns=["date", "product", "name", "unit", "low", "high"])


def months(first, last):
    return pd.period_range(first, last, freq="M").astype(str)


@pytest.fixture
def tables():
    """Seasons 2010/11 and 2011/12: 120 then 60 tonnes at 1 then 3 USD per kg, harvests of 400 and 300 tonnes,
    4 TL per kg at 2 TL a dollar. 2012/13 has one month only."""
    rows = [(m, "X", "080550", 0, 10e3, 10e3) for m in months("2010-09", "2011-08")]
    rows += [(m, "X", "080550", 0, 5e3, 15e3) for m in months("2011-09", "2012-08")]
    rows += [("2012-09", "X", "080550", 0, 9e6, 9e6), ("2011-01", "M", "080550", 0, 2e3, 4e3)]
    fao = pd.DataFrame({"area_code": 223, "area": "Türkiye", "item": "Lemons and limes", "element": "Production",
                        "year": [2010, 2011], "unit": "t", "value": [400.0, 300.0]})
    return {"comtrade": pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"]),
            "partners": PARTNERS, "faostat_crops": fao, "fx_daily": rates("2010-09", "2012-09"),
            "izmir": market({m: 4.0 for m in months("2010-09", "2012-09")})}


def test_season_values_add_up_full_seasons_only(tables):
    s = lemon.season_values(tables).set_index("year")
    assert list(s.index) == [2010, 2011]
    assert s["export_t"].tolist() == pytest.approx([120, 60])
    assert s["export_usd_kg"].tolist() == pytest.approx([1, 3])
    assert s["izmir_usd_kg"].tolist() == pytest.approx([2, 2])
    assert s.loc[2011, ["harvest_change", "export_change", "value_change"]].tolist() == pytest.approx([-0.25, -0.5, 2])
    assert np.isnan(s.loc[2010, "export_change"])


def test_a_season_with_an_unpriced_month_has_no_average(tables):
    tables["izmir"] = tables["izmir"][~tables["izmir"]["date"].str.startswith("2011-12")]
    s = lemon.season_values(tables).set_index("year")["izmir_usd_kg"]
    assert s[2010] == pytest.approx(2) and np.isnan(s[2011])


def test_months_without_trade_are_empty_not_zero(tables):
    f = lemon.flows_monthly(tables).set_index("month")
    assert f.loc["2011-01"].tolist() == pytest.approx([10, 2])
    assert np.isnan(f.loc["2011-02", "import_t"])


def test_lamas_mayer_and_the_first_years_stay_out_of_the_price(tmp_path):
    folder = tmp_path / "izmir" / "lemon"
    folder.mkdir(parents=True)
    pd.concat([market({"2007-07": 1.0, "2024-04": 10.0}, "LIMON DIGER"), market({"2024-04": 30.0}, "LIMON LAMAS"),
               market({"2024-04": 20.0}, "LIMON YENI (MAYER)")]).to_csv(folder / "2024.csv", index=False)
    assert lemon.load_store("lemon", tmp_path)["izmir"]["low"].unique().tolist() == [10.0]


def flows(rule_t, normal_t=100.0):
    """The same exports every month from September 2013 to 2020, but ``rule_t`` in the months of the rule."""
    m = list(months("2013-09", "2020-12"))
    return pd.DataFrame({"month": m, "import_t": 1.0,
                         "export_t": [rule_t if "2020-04" <= x <= "2020-07" else normal_t for x in m]})


def test_the_permit_sentence_follows_the_numbers():
    assert own.permit_found(flows(10_000, 100_000)).startswith("They almost stopped")
    assert "90% below" in own.permit_found(flows(10_000, 100_000))
    assert "the five Septembers before averaged 100,000 t" in own.permit_found(flows(10_000, 100_000))
    assert own.permit_found(flows(200_000, 100_000)).startswith("They did not fall")
    lower_once = flows(50_000, 100_000)
    lower_once.loc[lower_once["month"].between("2014-04", "2014-07"), "export_t"] = 10_000
    assert own.permit_found(lower_once).startswith("They fell")
    assert own.permit_found(flows(10_000).query("month >= '2016-01'")) is None


def test_weak_before_is_silent_when_the_season_was_not_weak():
    assert own.weak_before(flows(1.0)) is None
    f = flows(1.0)
    f.loc[f["month"].between("2019-09", "2020-03"), "export_t"] = 75.0
    assert "25% below the average of the five seasons before" in own.weak_before(f)
    f.loc[f["month"].between("2018-09", "2019-03"), "export_t"] = 600.0  # one record season: the average is 200
    assert "62% below" in own.weak_before(f)


def seasons(rows):
    """(year, harvest change, export change, value change)"""
    d = pd.DataFrame(rows, columns=["year", "harvest_change", "export_change", "value_change"])
    return d.assign(usd=100.0, export_usd_kg=1.0)


def test_shrunk_names_the_seasons_that_do_not_fit():
    d = seasons([(2006, -0.1, -0.1, 0.1), (2007, -0.2, 0.1, 0.1), (2008, 0.1, 0.1, -0.1), (2009, 0.1, 0.1, -0.1)])
    assert own.shrunk(d) == ([2006, 2007], [2006], pytest.approx(0.5))
    assert "The exception: 2007/08, when the harvest changed by −20.0%." in own.shrunk_text(d)
    assert "exception" not in own.shrunk_text(d[d["year"] != 2007])


def test_the_frost_sentence_says_whether_the_season_earned_more():
    d = seasons([(2024, 0.0, 0.0, 0.0), (2025, -0.3, -0.4, 0.5)])
    d.loc[1, "usd"] = 120.0
    assert "20% more dollars" in own.frost_found(d)
    d.loc[1, "usd"] = 80.0
    assert "20% fewer dollars" in own.frost_found(d)
    assert own.frost_found(d.assign(export_change=0.1)) is None


@pytest.fixture(scope="module")
def raw():
    """The market's own rows, all kinds."""
    return store.read("izmir", "lemon").sort_values("date")


@pytest.fixture(scope="module")
def plain(raw):
    return raw[raw["name"].isin(lemon.ORDINARY)]


@pytest.mark.committed_data
def test_joining_the_names_makes_no_jump(plain):
    """One name a day, three changes of name, and the quoted range is the same on both sides of each."""
    assert not plain["date"].duplicated().any()
    change = plain["name"] != plain["name"].shift()
    change.iloc[0] = False
    assert plain.loc[change, ["date", "name"]].values.tolist() == [
        ["2006-01-02", "LIMON DOKME"], ["2022-01-03", "LIMON"], ["2024-01-02", "LIMON DIGER"]]
    before = plain[["low", "high"]].shift()[change]
    assert (plain.loc[change, ["low", "high"]] == before).all(axis=None)


@pytest.mark.committed_data
def test_the_quotes_before_september_2007_stood_at_half_the_farm_price(plain):
    farm = store.read("farm", "lemon")
    farm = farm.assign(month=farm["date"].str[:7]).set_index("month")["try_kg"]
    mid = ((plain["low"] + plain["high"]) / 2).groupby(plain["date"].str[:7]).mean()
    ratio = (mid / farm).dropna()
    assert ratio[:"2007-07"].median() == pytest.approx(0.5, abs=0.05)
    assert ratio["2007-09":"2008-12"].median() == pytest.approx(1.0, abs=0.1)


@pytest.mark.committed_data
def test_the_kinds_left_out_would_make_a_jump(raw, plain):
    """The price source says Lamas sold at 2.7 times the ordinary price in 2020."""
    lamas = raw[raw["name"] == "LIMON LAMAS"].set_index("date")
    ordinary = plain.set_index("date")
    ratio = ((lamas["low"] + lamas["high"]) / (ordinary["low"] + ordinary["high"])).dropna()
    assert ratio[ratio.index.str.startswith("2020")].median() == pytest.approx(2.7, abs=0.05)


@pytest.mark.committed_data
def test_the_quote_stood_still_under_the_rule(plain):
    p = plain[plain["date"].between("2020-02-10", "2020-05-22")]
    assert len(p) > 80 and set(zip(p["low"], p["high"])) == {(0.8, 2.5)}


@pytest.mark.committed_data
def test_the_years_in_which_the_price_rose_fivefold():
    """The overview and the frost page name them: the year's highest month against the December before, in lira."""
    p = pd.read_csv(SITE_DIR / "data" / "lemon" / "prices_monthly.csv").set_index("month")["try_kg"]
    rise = {y: p[f"{y}-01":f"{y}-12"].max() / p[f"{y - 1}-12"] for y in range(2008, 2027)}
    assert {y for y, r in rise.items() if r > 5} == {2022, 2024, 2025}
    assert rise[2022] > 10 and rise[2024] < 6 and rise[2025] < 6


@pytest.fixture(scope="module")
def committed():
    return {f: pd.read_csv(SITE_DIR / "data" / "lemon" / f"{f}.csv")
            for f in ("season_values", "flows_monthly", "production_by_year")}


@pytest.mark.committed_data
def test_published_figures(committed):
    """The agriculture ministry's harvests of 2020 to 2025, and USDA's exports from October to September
    (GAIN report of December 2025, from Trade Data Monitor)."""
    h = committed["production_by_year"].set_index("year")["production_t"] / 1e6
    assert h[[2020, 2021, 2022, 2023, 2024, 2025]].tolist() == pytest.approx([1.189, 1.55, 1.323, 2.326, 1.73, 1.135], abs=1e-3)
    sold = committed["flows_monthly"].set_index("month")["export_t"]
    for year, tonnes in {2020: 629_894, 2021: 648_254, 2022: 594_719, 2023: 612_043, 2024: 444_069}.items():
        assert sold[f"{year}-10":f"{year + 1}-09"].sum() == pytest.approx(tonnes, rel=0.001)


@pytest.mark.committed_data
def test_the_ministry_counts_a_little_more(committed):
    """The trade source says 2% to 5% (lemon report of July 2026)."""
    sold = committed["flows_monthly"].set_index("month")["export_t"]
    for year, kt in {2020: 642, 2021: 664, 2022: 607, 2023: 626, 2024: 465}.items():
        assert 1.015 < kt * 1000 / sold[f"{year}-10":f"{year + 1}-09"].sum() < 1.05


@pytest.mark.committed_data
def test_other_fresh_exports_went_on_in_2020():
    """The permit page: tomatoes 6% below 2019 from April to July, cherries 9% above."""
    for slug, code, change in (("tomato", "070200", -0.06), ("cherry", "080929", 0.09)):
        c = comtrade.read_corrected(slug)
        c = c[(c["flow"] == "X") & (c["partner"] == 0) & (c["hs_code"] == code) & c["date"].str[5:].isin(own.RULE_MONTHS)]
        by_year = c.groupby(c["date"].str[:4])["net_kg"].sum()
        assert by_year["2020"] / by_year["2019"] - 1 == pytest.approx(change, abs=0.005)


@pytest.mark.committed_data
def test_what_the_pages_say_today(committed):
    f, s = committed["flows_monthly"], committed["season_values"]
    assert "89% below" in own.permit_found(f) and "the least in these months since 2005" in own.permit_found(f)
    assert "14% below" in own.weak_before(f)
    assert "34% smaller" in own.frost_found(s) and "fell 36%" in own.frost_found(s) and "16% more" in own.frost_found(s)
    assert "in 7 seasons. In 6 of them" in own.shrunk_text(s) and "2014/15" in own.shrunk_text(s)
    assert "740 t" in own.imports_text(f)
