import pandas as pd
import pytest

from hazelnut.crops.raisin import analyses as own
from hazelnut.crops.raisin import data as raisin
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0], "name": ["World"]})
DAYS = pd.date_range("2016-01-01", "2017-12-31").strftime("%Y-%m-%d")
FX = pd.DataFrame({"date": DAYS, "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})


def trade(first, last, tonnes=100.0, usd=200_000.0):
    months = pd.period_range(first, last, freq="M").astype(str)
    return pd.DataFrame([(m, "X", "080620", 0, tonnes * 1000, usd) for m in months],
                        columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])


def sale(day, exchange="IZMIR", product="seedless", price=3.0):
    return {"date": day, "exchange": exchange, "price_min": price, "price_max": price, "price_avg": price,
            "quantity_kg": 1000.0, "trades": 1.0, "value_try": price * 1000, "product": product, "code": 912, "n": 1}


def test_only_seedless_raisins_at_izmir_are_kept():
    tobb = pd.DataFrame([sale("2016-01-05"), sale("2016-01-05", exchange="MANISA"),
                         sale("2025-01-05", exchange="GAZIANTEP", product="seeded")])
    assert raisin.seedless_at_izmir(tobb)["exchange"].tolist() == ["IZMIR"]


def test_a_harvest_is_set_beside_the_season_after_it():
    t = pd.concat([trade("2016-08", "2017-08"), trade("2017-09", "2018-08", tonnes=50.0), trade("2018-09", "2018-12")])
    grapes = pd.DataFrame({"year": [2015, 2016, 2017], "fresh_t": [1.0, 1000.0, 400.0]})
    d = raisin.harvest_and_exports({"comtrade": t, "partners": PARTNERS, "drying_grapes": grapes}).set_index("year")
    assert d.index.tolist() == [2016, 2017]  # neither August 2016 nor the four months of 2018 are a season
    assert d.loc[2017, ["exported_t", "usd_kg", "harvest_t"]].tolist() == [600, 4, 400]
    assert d.loc[2017, ["export_change", "value_change", "harvest_change"]].tolist() == pytest.approx([-0.5, 1.0, -0.6])
    assert pd.isna(d.loc[2016, "harvest_change"])  # the season before is not whole


def test_a_season_with_an_unknown_weight_has_no_weight_and_no_change():
    t = trade("2016-09", "2018-08")
    t.loc[3, "net_kg"] = None
    grapes = pd.DataFrame({"year": [2016, 2017], "fresh_t": [1000.0, 400.0]})
    d = raisin.harvest_and_exports({"comtrade": t, "partners": PARTNERS, "drying_grapes": grapes}).set_index("year")
    assert d.loc[2016, ["exported_t", "usd_kg"]].isna().all() and pd.isna(d.loc[2017, "export_change"])


def test_the_exchange_price_needs_three_days_and_ends_without_being_carried_on():
    tobb = pd.DataFrame([sale(f"2016-01-{d:02d}") for d in (4, 5, 6)] + [sale("2016-02-01"), sale("2016-02-02")])
    tables = {"comtrade": trade("2016-01", "2016-06"), "partners": PARTNERS, "fx_daily": FX, "tobb": tobb}
    d = raisin.exchange_and_export(tables).set_index("month")
    assert d.loc["2016-01", ["exchange_usd_kg", "usd_kg", "of_exchange"]].tolist() == pytest.approx([1.5, 2, 4 / 3])
    assert len(d) == 6 and d.loc["2016-02":, "exchange_usd_kg"].isna().all()
    assert raisin.exchange_sales(tables).iloc[0].tolist() == [2016, 5.0, 5, "2016-02-02"]


# --- what the analysis pages say ---

def seasons(*changes):
    return pd.DataFrame([(2010 + i, h, e) for i, (h, e) in enumerate(changes)],
                        columns=["year", "harvest_change", "export_change"])


def test_luck():
    assert own.by_luck(5, 5) == 1 / 32 and own.by_luck(0, 5) == 1


def test_harvest_sentence_says_usually_only_when_luck_is_unlikely():
    good = seasons(*[(0.1, 0.2)] * 8, (-0.2, 0.1), (-0.3, -0.1))
    assert own.harvest_found(good) == (
        "Usually: in 9 of 10 seasons (90%) exports rose or fell with the harvest just before. "
        "The 2019 harvest changed by −30.0%, and exports in 2019/20 by −10.0%.")
    assert own.harvest_found(seasons(*[(0.1, 0.2)] * 6, *[(-0.2, 0.1)] * 4)).startswith("Not reliably:")
    assert own.harvest_found(good[:7]) is None


def test_harvest_sentence_in_turkish(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert "10 sezonun 9'unda (%90)" in own.harvest_found(seasons(*[(0.1, 0.2)] * 9, (-0.3, 0.1)))


def test_exchange_sentence():
    prices = pd.DataFrame({"month": pd.period_range("2015-01", "2017-02", freq="M").astype(str),
                           "of_exchange": [1.1] * 12 + [1.3] * 12 + [None] * 2})
    sales = pd.DataFrame({"year": [2016, 2017], "last_sale": ["2016-12-30", "2017-01-02"]})
    text = own.exchange_found(prices, sales)
    assert "January 2017" in text and "typically 120%" in text and text.endswith("between 110% and 130%.")
    assert own.exchange_found(prices[:5], sales) is None


# --- the committed data ---

def table(name):
    return pd.read_csv(SITE_DIR / "data" / "raisin" / f"{name}.csv")


@pytest.mark.committed_data
def test_published_figures():
    d = table("harvest_and_exports").set_index("year")
    assert d.loc[2025, "harvest_t"] == 640_122 and d.loc[2022, "harvest_t"] == 1_334_283  # TÜİK
    assert pd.isna(d.loc[2023, "exported_t"])  # no weight for August 2024
    prices = table("exchange_and_export")
    assert table("exchange_sales")["last_sale"].max() == "2017-08-22"
    assert prices.dropna(subset=["exchange_usd_kg"])["month"].max() == "2017-05"
    assert pd.isna(prices.set_index("month").loc["2024-08", "usd_kg"])


@pytest.mark.committed_data
def test_the_headline_is_true():
    d = table("harvest_and_exports").set_index("year")
    assert own.harvest_found(d.reset_index()).startswith("Usually: in 16 of 18 seasons")
    assert d.loc[2024, "exported_t"] / d.loc[2022, "exported_t"] == pytest.approx(2 / 3, abs=0.01)
    assert 1.9 < d.loc[2024, "usd_kg"] / d.loc[2022, "usd_kg"] < 2


@pytest.mark.parametrize("weight, missing", [(None, True), (5.0, False)])
def test_the_gap_note_goes_when_the_weight_arrives(weight, missing):
    assert own.weight_missing(pd.DataFrame({"year": [2022, 2023], "exported_t": [1.0, weight]})) == missing
