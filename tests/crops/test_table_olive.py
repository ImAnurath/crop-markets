import pandas as pd
import pytest

from hazelnut.crops.table_olive import analyses as own
from hazelnut.crops.table_olive import data as olive_data
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0, 1], "name": ["World", "Iraq"]})
MONTHS = pd.period_range("2022-10", "2024-08", freq="M").astype(str)
FX = pd.DataFrame({"date": [f"{m}-10" for m in MONTHS], "usd_try": 20.0, "eur_try": 22.0, "eur_usd": 1.1})


def sale(day, product, price, exchange="EDREMIT"):
    return {"date": day, "exchange": exchange, "price_min": price, "price_max": price, "price_avg": price,
            "quantity_kg": 1000.0, "trades": 1.0, "value_try": price * 1000, "product": product, "code": "1", "n": 1}


def trade(month, code, kg, usd):
    return {"date": month, "flow": "X", "hs_code": code, "partner": 0, "net_kg": kg, "usd": usd}


def days(month, product, price, n=3, exchange="EDREMIT"):
    return [sale(f"{month}-{d + 5:02d}", product, price, exchange) for d in range(n)]


def test_only_green_at_edremit_is_kept():
    tobb = pd.DataFrame(days("2024-01", "green", 60.0) + days("2024-01", "green", 40.0, exchange="AYDIN")
                        + days("2024-01", "black", 80.0))
    kept = olive_data.one_exchange(tobb)
    assert set(kept["product"]) == {"green_table_olive"} and set(kept["price_avg"]) == {60.0}


def test_a_month_with_two_trading_days_has_no_price():
    tobb = pd.DataFrame(days("2024-01", "green", 60.0) + days("2024-02", "green", 90.0, n=2))
    assert set(olive_data.one_exchange(tobb)["date"].str[:7]) == {"2024-01"}


def test_the_change_of_the_harvest_is_not_shown():
    assert olive_data.adjust_stats({"crop_yoy": -0.4, "crop_year": 2025}, pd.DataFrame()) == {"crop_yoy": None, "crop_year": 2025}


def season_tables():
    """October 2022 to August 2024: the second season has 11 months only."""
    return {
        "comtrade": pd.DataFrame([trade(m, code, 5000.0, 10000.0) for m in MONTHS for code in ("200570", "071120")]),
        "partners": PARTNERS, "fx_daily": FX,
        "farm": pd.DataFrame({"date": MONTHS, "product": "table_olive", "try_kg": 30.0}),
        "faostat_crops": pd.DataFrame(columns=["item", "element", "area_code", "year", "value"]),
        "recent_production": pd.DataFrame({"crop": "table-olive", "year": [2022, 2023], "production_t": [900.0, 400.0],
                                           "stage": "final"})}


def test_a_harvest_is_followed_by_its_full_october_to_september_season():
    d = olive_data.harvest_seasons(season_tables()).set_index("year")
    assert d.loc[2022, "season"] == "2022/23"
    # Both trade codes add up: 12 months of 2 x 5 t, sold for 2 USD per kg.
    assert d.loc[2022, ["harvest_t", "export_t", "export_usd_kg", "farm_usd_kg"]].tolist() == pytest.approx([900, 120, 2, 1.5])
    assert d.loc[2022, "farm_try_kg"] == pytest.approx(30)
    assert d.loc[2023, "harvest_t"] == 400 and d.loc[2023, ["export_t", "export_usd_kg", "farm_usd_kg"]].isna().all()


def test_june_stands_beside_the_november_before_and_after_it():
    tables = season_tables()
    tables["comtrade"].loc[tables["comtrade"]["date"] == "2023-06", "usd"] = 15000.0
    d = olive_data.june_november(tables)
    assert d["year"].tolist() == [2022, 2023]
    assert d.iloc[0].tolist() == pytest.approx([2022, 2.0, 3.0, 2.0])
    assert pd.isna(d.iloc[1]["next_november_usd"])  # November 2024 is still to come


# --- what the analysis pages say ---

SEASONS = pd.DataFrame({"year": [2021, 2022, 2023, 2024], "harvest_t": [500.0, 1000.0, 600.0, 1100.0],
                        "export_t": [90.0, 100.0, 80.0, 110.0], "export_usd_kg": [1.0, 2.0, 3.0, 2.5],
                        "farm_usd_kg": [1.0, 1.0, 1.8, 1.2], "farm_try_kg": [10.0, 20.0, 50.0, 45.0]})


def test_harvest_sentence_gives_signed_changes():
    text = own.harvest_2023_found(SEASONS)
    assert "from 1,000 t to 600 t (−40.0%)" in text
    assert "farm price +80.0% in dollars and +150.0% in lira, export value +50.0% in dollars, exported tonnes −20.0%" in text
    assert "against 2022/23: export value +25.0%, exported tonnes +10.0%" in text
    assert own.against_usual(SEASONS) == "+20.0%"


def test_harvest_sentence_without_the_later_season():
    text = own.harvest_2023_found(SEASONS[SEASONS["year"] < 2024])
    assert "−40.0%" in text and "2024" not in text
    assert own.harvest_2023_found(SEASONS[SEASONS["year"] < 2023]) is None


def june(wins, losses):
    return pd.DataFrame({"year": range(wins + losses), "november_usd": 1.0, "june_usd": [1.1] * wins + [0.9] * losses,
                         "next_november_usd": 1.0})


def test_june_is_called_higher_only_when_it_usually_was():
    text = own.june_november_found(june(8, 2))
    assert text.startswith("Usually. In 80% of 10 seasons") and "+10.0%" in text
    assert own.june_november_found(june(6, 4)).startswith("Not reliably.")
    assert own.june_november_found(june(0, 0)) is None and own.june_above_next(june(3, 1)) == "75%"


# --- the committed data ---

@pytest.mark.committed_data
def test_the_exporters_union_reported_the_same_season():
    """Aegean exporters, October 2024: 2023/24 exports 78,000 t (-22%) at 2.70 USD per kg (+46%).
    https://www.ekonomigazetesi.com/sektor-haberleri/turkiye-sofralik-zeytin-ihracatinda-210-milyon-dolara-ulasti-34189"""
    d = pd.read_csv(SITE_DIR / "data" / "table-olive" / "harvest_seasons.csv").set_index("year")
    assert d.loc[2023, "export_t"] / d.loc[2022, "export_t"] - 1 == pytest.approx(-0.22, abs=0.02)
    assert d.loc[2023, "export_usd_kg"] / d.loc[2022, "export_usd_kg"] - 1 == pytest.approx(0.46, abs=0.03)
    assert d.loc[2023, "export_usd_kg"] == pytest.approx(2.70, abs=0.1)


@pytest.mark.committed_data
def test_june_beats_november_whichever_season_is_left_out():
    d = pd.read_csv(SITE_DIR / "data" / "table-olive" / "june_november.csv")
    up = d["june_usd"] > d["november_usd"]
    assert up.sum() >= 17 and all(up.drop(i).mean() >= own.USUALLY for i in d.index)
