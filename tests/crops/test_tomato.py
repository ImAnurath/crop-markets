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


def market(by_month, kind="DOMATES SALKIM"):
    """Six market days a month at the given price in TL."""
    return pd.DataFrame([(f"{m}-{day:02d}", "tomato", kind, "KG", price, price)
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
    assert list(chain.columns) == ["month", "farm_usd", "vine_usd", "export_usd"]
    assert chain[["farm_usd", "vine_usd", "export_usd"]].iloc[0].tolist() == pytest.approx([0.5, 1.0, 0.8])
    assert len(chain) == 18


def test_farm_shares_need_all_twelve_months(tables):
    shares = tomato.farm_shares(tables)
    assert shares["year"].tolist() == [2020]  # 2021 stops in June
    assert shares.iloc[0][["of_market", "of_export"]].tolist() == pytest.approx([0.5, 0.625])
    tables["farm"] = tables["farm"][tables["farm"]["date"] != "2020-08"]
    with pytest.raises(ValueError, match="every month"):
        tomato.farm_shares(tables)


def test_the_shares_compare_with_vine_tomatoes_only(tables):
    """İzmir's list of kinds changes over the years, so its average is not one product."""
    span = months("2020-01", "2021-06")
    others = [market(dict.fromkeys(span, 9.0), kind) for kind in ("DOMATES SERA", "DOMATES (DIGER)", "DOMATES SALKIM (IYI TARIM)")]
    tables["izmir"] = pd.concat([tables["izmir"], *others])
    assert tomato.farm_shares(tables).iloc[0]["of_market"] == pytest.approx(0.5)
    tables["izmir"] = tables["izmir"][~((tables["izmir"]["name"] == "DOMATES SALKIM") & (tables["izmir"]["date"] < "2020-02"))]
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

SHARES = pd.DataFrame({"year": [2011, 2021, 2024], "of_market": [0.75, 0.52, 0.69], "of_export": [1.09, 0.44, 0.71]})
BAN = pd.DataFrame({"year": [2015, 2016, 2025], "russia_t": [60.0, np.nan, 16.0], "others_t": [40.0, 90.0, 64.0],
                    "total_t": [100.0, 90.0, 80.0], "usd": [200.0, 130.0, 150.0]})
BUYERS = {"World": (100, 90), "Russian Federation": (60, None), "Belarus": (5, 25), "Iraq": (6, 20), "Georgia": (4, 12),
          "Romania": (10, 13), "Poland": (None, 9), "Other": (15, 11)}


def buyers(changed=None):
    rows = [(year, "export", "tomato_fresh", name, tonnes * 1000.0)
            for name, pair in (BUYERS | (changed or {})).items() for year, tonnes in zip((2015, 2016), pair) if tonnes]
    return pd.DataFrame(rows, columns=["year", "flow", "product", "partner", "net_kg"])


def test_farm_to_export_names_the_ends_and_the_lowest_year():
    text = own.farm_to_export_found(SHARES)
    assert "69% of the İzmir price of vine tomatoes in 2024 and 75% in 2011" in text
    assert "lowest was 52%, in 2021" in text and "71% and 109%" in text
    assert "lowest" not in own.farm_to_export_found(SHARES[SHARES["year"] != 2021])  # an end is the lowest


def test_russian_ban_gives_share_weight_and_dollars():
    text = own.russian_ban_found(BAN, buyers())
    assert "Russia bought 60%" in text and "fell 10% in weight, but 35% in dollars" in text
    assert "Belarus, Iraq and Georgia took the largest part of it." in text
    assert text.endswith("In 2025 Russia's share was 20%.")


def test_the_new_buyers_are_named_only_if_they_took_more_than_half():
    """Others bought 50 t more. Poland was not among the ten largest in 2015, so its rise is unknown."""
    assert own.new_buyers(buyers()) == ["Belarus", "Iraq", "Georgia"]
    assert own.new_buyers(buyers({"Belarus": (5, 6)})) is None
    assert "largest part" not in own.russian_ban_found(BAN, buyers({"Belarus": (5, 6)}))


def test_russian_ban_says_nothing_the_numbers_do_not_carry():
    assert own.russian_ban_found(BAN[BAN["year"] != 2015], buyers()) is None
    assert own.russian_ban_found(BAN.assign(russia_t=[60.0, 5.0, 16.0]), buyers()) is None  # still a large buyer
    assert own.russian_ban_found(BAN.assign(total_t=[100.0, 110.0, 80.0]), buyers()) is None  # no fall
    without = own.russian_ban_found(BAN.assign(russia_t=[60.0, np.nan, np.nan]), buyers())
    assert "2025" not in without


def test_turkish_puts_the_percent_sign_first(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert "%69" in own.farm_to_export_found(SHARES)
    text = own.russian_ban_found(BAN, buyers())
    assert "ihracatının %60'ını alıyordu" in text and "%35" in text
    assert "Bunun en büyük bölümünü Belarus, Irak ve Gürcistan aldı." in text


@pytest.mark.parametrize("n, ending", [(1, "ini"), (2, "sini"), (3, "ünü"), (4, "ünü"), (5, "ini"), (6, "sını"), (7, "sini"),
                                       (8, "ini"), (9, "unu"), (10, "unu"), (20, "sini"), (30, "unu"), (40, "ını"),
                                       (50, "sini"), (60, "ını"), (62, "sini"), (70, "ini"), (80, "ini"), (90, "ını"),
                                       (100, "ünü")])
def test_turkish_ending_of_a_part(n, ending, monkeypatch):
    assert own.part_of(n / 100) == f"{n}%"
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert own.part_of(n / 100) == f"%{n}'{ending}"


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


def _rates():
    path = DATA_DIR / "fx_daily.csv"
    if not path.exists():
        pytest.skip("exchange rates are not in git")
    return pd.read_csv(path)


@pytest.mark.committed_data
def test_farm_share_of_the_vine_price():
    shares = tomato.farm_shares(tomato.load_store("tomato") | {"fx_daily": _rates()}).set_index("year")
    assert shares.index.max() == 2024  # vine tomatoes were listed in 8 months of 2025
    assert shares.loc[[2011, 2021, 2023, 2024], "of_market"].tolist() == pytest.approx([0.75, 0.52, 0.77, 0.69], abs=0.005)


@pytest.mark.committed_data
def test_the_average_rose_about_10_percent_against_vine_tomatoes_in_2024():
    """The limits say so: no greenhouse tomatoes were listed that year."""
    rows = store.read("izmir", "tomato")
    rows = rows[rows["date"].str[:4].isin(["2023", "2024"])]
    assert not ((rows["name"] == "DOMATES SERA") & (rows["date"] >= "2024")).any()
    price = lambda df: izmir.monthly(df).set_index("month")["try_kg"]  # noqa: E731
    ratio = price(rows) / price(rows[rows["name"] == tomato.VINE])
    by_year = ratio.groupby(ratio.index.str[:4]).agg(["mean", "size"])
    assert by_year["size"].tolist() == [12, 12]
    assert by_year["mean"]["2024"] / by_year["mean"]["2023"] - 1 == pytest.approx(0.10, abs=0.015)


@pytest.mark.committed_data
def test_belarus_iraq_and_georgia_took_most_of_what_others_took():
    t = tomato.BUILDERS["trade_yearly"][0](tomato.load_store("tomato"))
    assert own.new_buyers(t) == ["Belarus", "Iraq", "Georgia"]
