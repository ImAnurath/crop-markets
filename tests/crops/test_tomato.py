import numpy as np
import pandas as pd
import pytest

from hazelnut import crops
from hazelnut.crops.tomato import analyses as own
from hazelnut.crops.tomato import data as tomato
from hazelnut.forecast.dataset import DATA_DIR
from hazelnut.ingest import izmir, store
from hazelnut.site import i18n

PARTNERS = pd.DataFrame({"partner": [0, 643, 368], "name": ["World", "Russian Federation", "Iraq"]})
FRESH, PASTE = "070200", "200290"


def months(first, last):
    return list(pd.period_range(first, last, freq="M").astype(str))


def rates(first, last):
    days = pd.date_range(f"{first}-01", pd.Period(last, "M").end_time.normalize())
    return pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})


def market(by_month):
    """Six market days a month at the given price in TL."""
    return pd.DataFrame([(f"{m}-{day:02d}", "tomato", "DOMATES SERA", "KG", price, price)
                         for m, price in by_month.items() for day in range(1, 7)],
                        columns=["date", "product", "name", "unit", "low", "high"])


def farm(by_month, product="tomato"):
    return pd.DataFrame({"date": list(by_month), "product": product, "try_kg": list(by_month.values())})


def trade(rows):
    return pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])


@pytest.fixture
def tables():
    """2020 and the first half of 2021: farm 1 TL, market 2 TL, exported at 0.80 USD (1.60 TL)."""
    span = months("2020-01", "2021-06")
    sold = [(m, "X", FRESH, 0, 100_000.0, 80_000.0) for m in span] + [(m, "X", PASTE, 0, 9e5, 9e5) for m in span]
    return {"farm": pd.concat([farm(dict.fromkeys(span, 1.0)), farm(dict.fromkeys(span, 0.1), "tomato_paste")]),
            "izmir": market(dict.fromkeys(span, 2.0)), "comtrade": trade(sold), "partners": PARTNERS,
            "fx_daily": rates("2020-01", "2021-06")}


def test_price_chain_is_table_tomatoes_and_fresh_exports_only(tables):
    chain = tomato.price_chain(tables)
    assert list(chain.columns) == ["month", "farm_usd", "market_usd", "export_usd"]
    assert chain[["farm_usd", "market_usd", "export_usd"]].iloc[0].tolist() == pytest.approx([0.5, 1.0, 0.8])
    assert len(chain) == 18


def test_farm_shares_need_all_twelve_months(tables):
    shares = tomato.farm_shares(tables)
    assert shares["year"].tolist() == [2020]  # 2021 stops in June
    assert shares.iloc[0][["of_market", "of_export"]].tolist() == pytest.approx([0.5, 0.625])
    tables["farm"] = tables["farm"][tables["farm"]["date"] != "2020-08"]
    with pytest.raises(ValueError, match="every month"):
        tomato.farm_shares(tables)


def test_a_year_without_russia_among_the_buyers_is_unknown_not_zero():
    rows = [("2015", "X", FRESH, 0, 500e3, 400.0), ("2015", "X", FRESH, 643, 300e3, 250.0), ("2015", "X", FRESH, 368, 200e3, 150.0),
            ("2016", "X", FRESH, 0, 450e3, 300.0), ("2016", "X", FRESH, 368, 450e3, 300.0),
            ("2016", "X", PASTE, 0, 9e6, 9e6), ("2016", "X", PASTE, 643, 9e6, 9e6)]
    r = tomato.russia_yearly({"trade_yearly": trade(rows), "partners": PARTNERS}).set_index("year")
    assert r.loc[2015, ["russia_t", "others_t", "total_t", "usd"]].tolist() == [300, 200, 500, 400]
    assert np.isnan(r.loc[2016, "russia_t"]) and r.loc[2016, "others_t"] == 450


# --- what the analysis pages say ---

SHARES = pd.DataFrame({"year": [2011, 2025], "of_market": [0.92, 0.62], "of_export": [1.09, 0.6]})
BAN = pd.DataFrame({"year": [2015, 2016, 2025], "russia_t": [60.0, np.nan, 16.0], "others_t": [40.0, 90.0, 64.0],
                    "total_t": [100.0, 90.0, 80.0], "usd": [200.0, 130.0, 150.0]})


def test_farm_to_export_names_the_first_and_last_year():
    text = own.farm_to_export_found(SHARES)
    assert "In 2025 the farm price was 62%" in text and "60% of the export value" in text
    assert "In 2011 it was 92% and 109%" in text


def test_russian_ban_gives_share_weight_and_dollars():
    text = own.russian_ban_found(BAN)
    assert "Russia bought 60%" in text and "fell 10% in weight, but 35% in dollars" in text
    assert text.endswith("In 2025 Russia's share was 20%.")


def test_russian_ban_says_nothing_the_numbers_do_not_carry():
    assert own.russian_ban_found(BAN[BAN["year"] != 2015]) is None
    assert own.russian_ban_found(BAN.assign(russia_t=[60.0, 5.0, 16.0])) is None  # still a large buyer
    assert own.russian_ban_found(BAN.assign(total_t=[100.0, 110.0, 80.0])) is None  # no fall
    without = own.russian_ban_found(BAN.assign(russia_t=[60.0, np.nan, np.nan]))
    assert "2025" not in without


def test_turkish_puts_the_percent_sign_first(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert "%62" in own.farm_to_export_found(SHARES) and "%35" in own.russian_ban_found(BAN)


# --- the committed data ---

@pytest.mark.committed_data
def test_russia_took_most_fresh_tomatoes_before_the_ban():
    """The UN's yearly totals for HS 0702: 541,089 t in 2015 and 530,108 t in 2018."""
    r = tomato.russia_yearly(tomato.load_store("tomato")).set_index("year")
    assert r.loc[2015, "total_t"] == pytest.approx(541_089, rel=1e-3)
    assert r.loc[2018, "total_t"] == pytest.approx(530_108, rel=1e-3)
    assert r.loc[2015, "russia_t"] / r.loc[2015, "total_t"] == pytest.approx(0.62, abs=0.01)


@pytest.mark.committed_data
def test_december_2018_is_not_counted_twice():
    """The monthly figures add up to the UN's yearly total only after the correction."""
    t = tomato.BUILDERS["trade_monthly"][0](tomato.load_store("tomato"))
    t = t[(t["flow"] == "export") & (t["product"] == "tomato_fresh") & (t["partner"] == "World")]
    assert t.loc[t["month"].str.startswith("2018"), "net_kg"].sum() / 1000 == pytest.approx(530_108, rel=1e-3)


@pytest.mark.committed_data
def test_harvest_matches_the_published_figures():
    """TÜİK: 14,617,000 t in 2024, the same as FAOSTAT, and 13,500,000 t in 2025 (-7.6%)."""
    copied = crops.table("production", "tomato").set_index("year")["production_t"]
    assert copied[2025] / 14_617_000 - 1 == pytest.approx(-0.0764, abs=1e-4)
    path = DATA_DIR / "faostat_crops.csv"
    if not path.exists():
        pytest.skip("FAOSTAT data is not in git")
    f = pd.read_csv(path)
    f = f[(f["item"] == "Tomatoes") & (f["area_code"] == 223) & (f["element"] == "Production")]
    assert f.set_index("year")["value"][2024] == 14_617_000


@pytest.mark.committed_data
def test_the_known_gaps_of_the_market_price_stay_gaps():
    have = set(izmir.monthly(store.read("izmir", "tomato"))["month"])
    assert set(months("2005-01", "2025-12")) - have == {"2007-09", "2007-10", "2008-08", "2008-09"}
