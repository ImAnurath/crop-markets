import pandas as pd
import pytest

from hazelnut.crops.walnut import analyses as own
from hazelnut.crops.walnut import data as walnut
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0, 156, 842], "name": ["World", "China", "USA"]})
DATA = SITE_DIR / "data" / "walnut"
FX = pd.DataFrame({"date": pd.date_range("2005-01-01", "2026-12-31").strftime("%Y-%m-%d"),
                   "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})


def trade(first, last, code="080231", flow="M", tonnes=100.0, value=2.0):
    months = pd.period_range(first, last, freq="M").astype(str)
    return pd.DataFrame([(m, flow, code, 0, tonnes * 1000, tonnes * 1000 * value) for m in months],
                        columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])


def tables(*parts, harvest=((2011, 1000.0), (2012, 500.0)), usda=((2012, 100.0),)):
    fao = pd.DataFrame([("Walnuts, in shell", "Production", 223, y, v) for y, v in harvest],
                       columns=["item", "element", "area_code", "year", "value"])
    return {"comtrade": pd.concat(parts), "partners": PARTNERS, "fx_daily": FX, "faostat_crops": fao,
            "usda_harvest": pd.DataFrame(list(usda), columns=["year", "usda_t"]),
            "duty_steps": pd.read_csv(walnut.FOLDER / "duty_steps.csv")}


def supply(*rows):
    s = pd.DataFrame(rows, columns=["year", "harvest_t", "imported_t", "usda_t"])
    return s.assign(harvest_change=s["harvest_t"].pct_change(), import_change=s["imported_t"].pct_change())


def test_a_kilo_of_kernels_counts_as_two_in_shell_and_only_whole_seasons_count():
    d = walnut.season_supply(tables(trade("2011-08", "2013-07"), trade("2011-09", "2012-08", code="080232", tonnes=10.0),
                                    trade("2012-01", "2012-02", flow="X", tonnes=5.0)))
    assert d["year"].tolist() == [2011]  # August 2011 alone and the 11 months from September 2012 are no season
    row = d.iloc[0]
    assert (row["inshell_t"], row["kernel_t"], row["imported_t"], row["exported_t"]) == (1200, 120, 1440, 10)


def test_the_fixed_customs_values_are_not_shown_but_their_weight_still_counts():
    t = tables(trade("2010-09", "2011-08", value=1.84))
    assert walnut.headline(t)["month"].min() == "2011-03"
    assert walnut.season_supply(tables(trade("2010-09", "2011-08"), harvest=((2010, 1.0),)))["inshell_t"].tolist() == [1200]


def test_duty_is_rate_times_value_plus_levy():
    d = walnut.duty_monthly(tables(trade("2021-01", "2026-10"))).set_index("month")
    assert d.index.min() == "2021-08"
    assert d["with_duty_usd_kg"][["2021-08", "2023-10", "2023-11", "2026-01", "2026-02", "2026-08", "2026-09"]].tolist() == pytest.approx(
        [2.387, 2.387, 2.716, 2.716, 2.851, 2.851, 3.138])
    assert own.charge(0.2, 738, 2.0) == pytest.approx(0.569)


def test_the_share_is_given_by_both_counts():
    text = own.home_found(supply((2024, 300, 100, 100), (2025, 100, 100, 25)))
    assert all(p in text for p in ("50%", "80%", "25%"))
    assert "USDA" not in own.home_found(supply((2024, 300, 100, 100), (2025, 100, 100, None)))


def test_the_frost_page_names_the_counter_examples():
    s = supply((2013, 200, 100, None), (2014, 150, 90, None), (2015, 160, 180, None), (2024, 200, 100, None), (2025, 100, 150, None))
    text = own.frost_found(s)
    assert "made up for 50%" in text and "2014/15: harvest −25%, imports −10%" in text
    assert "+100% in 2015/16" in text
    down = own.frost_found(supply((2024, 200, 100, None), (2025, 100, 50, None)))
    assert down.startswith("No.") and "50% lower" in down


def test_a_levy_in_euros_gets_no_share_of_a_dollar_value():
    steps = pd.read_csv(walnut.FOLDER / "duty_steps.csv")
    duty = pd.DataFrame({"month": ["2026-08"], "usd_kg": [2.0]})
    html = own.steps_html(duty, steps)
    euro = next(r for r in html.split("<tr>") if "€300" in r)
    assert euro.count("–") == 1 and "57%" in html and html.count("<a href=") == len(steps)


@pytest.mark.committed_data
def test_the_published_figures():
    s = pd.read_csv(DATA / "season_supply.csv").set_index("year")
    assert s.loc[2024, "harvest_t"] == 426_000 and round(s.loc[2025, "harvest_t"]) == 263_430  # TÜİK
    y = pd.read_csv(DATA / "trade_yearly.csv")
    y = y[(y["year"] == 2025) & (y["flow"] == "import") & (y["product"] == walnut.INSHELL)].set_index("partner")["net_kg"]
    assert (y["World"], y["China"], y["USA"]) == (83_300_061, 42_519_487, 17_920_461)  # UN Comtrade, 27 December 2026


@pytest.mark.committed_data
def test_what_the_fixed_words_say_holds_in_the_data():
    p = pd.read_csv(DATA / "trade_monthly.csv")
    p = p[(p["flow"] == "import") & (p["product"] == walnut.INSHELL) & (p["partner"] == "World") & p["month"].between("2007-01", "2010-12")]
    value = p["usd"] / p["net_kg"]
    assert value.median() == pytest.approx(1.84, abs=0.01) and value.between(1.75, 1.93).mean() > 0.85
    s = pd.read_csv(DATA / "season_supply.csv")
    assert own.poor_years(s) == [2006, 2014, 2025]
    assert s.set_index("year")["usda_t"].pct_change(fill_method=None)[2025] < 0
    e = pd.read_csv(DATA / "export_test.csv")
    assert (e["error"].min(), e["error"].max()) == pytest.approx((0.54, 0.66), abs=0.006)


@pytest.mark.committed_data
def test_the_overview_line_that_imports_keep_rising():
    s = pd.read_csv(DATA / "season_supply.csv").set_index("year")["imported_t"]
    assert s.loc[2021:2025].is_monotonic_increasing and s.idxmax() == 2025


def test_the_share_without_exports_lies_between_all_imported_and_none():
    assert own.share_range(100, 100, 50) == pytest.approx((50 / 150, 100 / 150))
    s = supply((2024, 300, 100, 100), (2025, 100, 100, 50)).assign(exported_t=50.0)
    text = own.exports_note(s)
    assert "33% to 67%" in text and "50% to 100%" in text
    assert "USDA" not in own.exports_note(s.assign(usda_t=float("nan")))


def test_the_duty_with_a_lowest_customs_value():
    assert own.charge(0.2, 738, 2.0, 3.5) == pytest.approx((0.2 * 3.5 + 0.738) / 2.0)
    assert own.charge(0.2, 738, 4.0, 3.5) == own.charge(0.2, 738, 4.0)
    steps = pd.read_csv(walnut.FOLDER / "duty_steps.csv")
    duty = lambda value: pd.DataFrame({"month": ["2026-08"], "usd_kg": [value]})  # noqa: E731
    assert "at least $3.50" in own.duty_found(duty(2.0), steps) and "at least" not in own.duty_found(duty(4.0), steps)


@pytest.mark.committed_data
def test_a_factor_of_2_5_adds_one_to_two_points_to_the_shares():
    last = pd.read_csv(DATA / "season_supply.csv").sort_values("year").iloc[-1]
    for count in ("harvest_t", "usda_t"):
        more = own.import_share(last[count], last["inshell_t"] + 2.5 * last["kernel_t"]) - own.import_share(last[count], last["imported_t"])
        assert 0.01 <= more <= 0.02


@pytest.mark.committed_data
def test_cheap_origins_stayed_near_the_customs_value_until_2016():
    y = pd.concat([pd.read_csv(p) for p in sorted((SITE_DIR.parent / "data/store/trade_yearly/walnut").glob("*.csv"))])
    y = y[(y["flow"] == "M") & (y["hs_code"].astype(str).str.zfill(6) == "080231") & y["partner"].isin([860, 100])]
    value, year = y["usd"] / y["net_kg"], y["date"].astype(str).str[:4].astype(int)
    assert value[year.between(2012, 2016)].between(1.7, 1.95).all()
