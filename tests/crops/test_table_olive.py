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


def test_only_green_and_black_at_edremit_are_kept():
    tobb = pd.DataFrame(days("2024-01", "green", 60.0) + days("2024-01", "green", 40.0, exchange="AYDIN")
                        + days("2024-01", "black", 80.0) + days("2024-01", "black_large", 150.0))
    kept = olive_data.one_exchange(tobb).groupby("product")["price_avg"].mean()
    assert kept.to_dict() == {"green_table_olive": 60.0, "black_table_olive": 80.0}


def test_a_month_with_two_trading_days_has_no_price():
    tobb = pd.DataFrame(days("2024-01", "green", 60.0) + days("2024-02", "green", 90.0, n=2) + days("2024-02", "black", 80.0))
    kept = olive_data.one_exchange(tobb)
    assert set(zip(kept["product"], kept["date"].str[:7])) == {("green_table_olive", "2024-01"), ("black_table_olive", "2024-02")}


def test_black_is_set_against_green_in_the_same_month():
    tobb = pd.DataFrame(days("2023-01", "green", 40.0) + days("2023-01", "black", 50.0) + days("2023-02", "black", 44.0))
    d = olive_data.green_black({"tobb": olive_data.one_exchange(tobb), "fx_daily": FX}).set_index("month")
    assert d.loc["2023-01", ["green_usd_kg", "black_usd_kg", "black_eur_kg", "gap_pct"]].tolist() == pytest.approx([2.0, 2.5, 50 / 22, 0.25])
    assert d.loc["2023-02", "black_usd_kg"] == pytest.approx(2.2) and d.loc["2023-02", ["green_usd_kg", "gap_pct"]].isna().all()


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
    assert d.loc[2023, "harvest_t"] == 400 and d.loc[2023, ["export_t", "export_usd_kg", "farm_usd_kg"]].isna().all()


# --- what the analysis pages say ---

SEASONS = pd.DataFrame({"year": [2021, 2022, 2023, 2024], "harvest_t": [500.0, 1000.0, 600.0, 1100.0],
                        "export_t": [90.0, 100.0, 80.0, 110.0], "export_usd_kg": [1.0, 2.0, 3.0, 2.5],
                        "farm_usd_kg": [1.0, 1.0, 1.8, 1.2]})


def test_harvest_sentence_gives_signed_changes():
    text = own.harvest_2023_found(SEASONS)
    assert "from 1,000 t to 600 t (−40.0%)" in text
    assert "farm price +80.0% and export value +50.0% in dollars, exported tonnes −20.0%" in text
    assert "against 2022/23: export value +25.0%, exported tonnes +10.0%" in text
    assert own.against_usual(SEASONS) == "+20.0%"


def test_harvest_sentence_without_the_later_season():
    text = own.harvest_2023_found(SEASONS[SEASONS["year"] < 2024])
    assert "−40.0%" in text and "2024" not in text
    assert own.harvest_2023_found(SEASONS[SEASONS["year"] < 2023]) is None


@pytest.mark.parametrize("since, first, share", [(0.2, "Black,", "120%"), (-0.1, "Green,", "90%")])
def test_the_dearer_colour_answers_the_question(since, first, share):
    d = pd.DataFrame({"month": ["2016-01", "2017-09", "2017-10", "2024-01"], "gap_pct": [-0.2, -0.2, since, since]})
    text = own.green_black_found(d)
    assert own.usual_gap(d) == since
    assert text.startswith(first) and f"cost {share}" in text and "it was 80%" in text and "the 2 months" in text
    assert own.green_black_found(d[d["month"] < "2017-10"]) is None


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
def test_black_changed_sides_in_2017():
    d = pd.read_csv(SITE_DIR / "data" / "table-olive" / "green_black.csv").dropna(subset=["gap_pct"])
    before, since = d[d["month"] < own.BLACK_DEARER]["gap_pct"], d[d["month"] >= own.BLACK_DEARER]["gap_pct"]
    assert len(before) >= 60 and (before < 0).mean() > 0.7
    assert len(since) >= 20 and (since > 0).mean() > 0.7
