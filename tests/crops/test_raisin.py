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


MONTHS = pd.period_range("2014-01", "2017-05", freq="M").astype(str)
PRICES = pd.DataFrame({"month": MONTHS, "of_exchange": [1.1] * 24 + [1.56] * 12 + [1.52] * 5})
SALES = pd.DataFrame({"year": [2014, 2015, 2016, 2017], "days": [150, 120, 80, 30],
                      "last_sale": ["2014-12-30", "2015-12-30", "2016-12-30", "2017-08-02"]})


def test_exchange_sentence_names_the_last_sale_and_the_break():
    text = own.exchange_found(PRICES, SALES)
    assert "is of 2 August 2017" in text and "typically 110%" in text
    assert text.endswith("In 2016 and 2017, with few sales left, it was over 150%.")
    assert own.exchange_found(PRICES[:5], SALES) is None


@pytest.mark.parametrize("prices, sales", [
    (PRICES.assign(of_exchange=1.2), SALES), (PRICES, SALES.assign(days=[150, 70, 80, 30]))])
def test_no_break_is_claimed_without_one(prices, sales):
    assert own.late_break(prices, sales) is None and "few sales" not in own.exchange_found(prices, sales)


def test_exchange_sentence_in_turkish(turkish):
    text = own.exchange_found(PRICES, SALES)
    assert "%110'una denk geliyordu" in text and "2016 ve 2017 yıllarında ise %150'sinden fazlaydı" in text


def test_the_note_says_why_the_line_ends_before_the_last_sale():
    assert own.line_end(PRICES, SALES) == "The line ends in May 2017: later months had fewer than three trading days."
    assert own.line_end(PRICES, SALES.assign(last_sale="2017-05-30")) == ""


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
    assert d["exported_t"].last_valid_index() == 2025  # the headline names the newest whole season
    assert 1 - d.loc[2025, "exported_t"] / d.loc[2022, "exported_t"] == pytest.approx(0.39, abs=0.005)
    assert d.loc[2025, "harvest_t"] / d.loc[2022, "harvest_t"] < 0.5
    assert raisin.load_store("raisin")["drying_grapes"].set_index("year")["fresh_t"].idxmax() == 2022
    for lang in ("en", "tr"):
        assert all(part in i18n.strings(lang)["raisin.overview.h1_em"] for part in ("2025/26", "2022/23", "39"))


@pytest.mark.committed_data
def test_the_exchange_page_on_the_stored_prices():
    text = own.exchange_found(table("exchange_and_export"), table("exchange_sales"))
    assert "22 August 2017" in text and "typically 120%" in text and "2016 and 2017" in text and "over 150%" in text


@pytest.mark.parametrize("weight, missing", [(None, True), (5.0, False)])
def test_the_gap_note_goes_when_the_weight_arrives(weight, missing):
    assert own.weight_missing(pd.DataFrame({"year": [2022, 2023], "exported_t": [1.0, weight]})) == missing
