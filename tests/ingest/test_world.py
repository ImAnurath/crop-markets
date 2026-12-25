import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
import requests

from hazelnut.crops import WorldSeries
from hazelnut.ingest import world

JAEN, EXTRA_VIRGIN = "Jaén (ES616)", "Extra virgin olive oil (up to 0.8%)"
CENTS_PER_LB = 45.359237


def week(price, begin, market="Jaén (ES616)", product="Extra virgin olive oil (up to 0.8%)"):
    return {"price": price, "beginDate": begin, "unit": "€/100kg", "market": market, "product": product}


def olive(*weeks):
    return world.parse_ec_olive(list(weeks), JAEN, EXTRA_VIRGIN)


def point(value, date, factor=0.001):
    return {"price_value": value, "date": date, "conversion_factor": factor}


@pytest.mark.parametrize("text, per_kg", [("€118.89", 1.1889), ("€1,050.00", 10.50)])
def test_ec_price_text(text, per_kg):
    assert olive(week(text, "02/12/2024"))["value"].tolist() == pytest.approx([per_kg])


def test_ec_week_belongs_to_the_month_it_begins_in():
    df = olive(week("€400.00", "25/11/2024"), week("€300.00", "02/12/2024"), week("€500.00", "09/12/2024"))
    assert df["date"].tolist() == ["2024-11", "2024-12"] and df["value"].tolist() == [4.0, 4.0]


def test_ec_keeps_one_market_and_product():
    df = olive(week("€400.00", "02/12/2024"), week("€900.00", "02/12/2024", market="Sevilla (ES618)"),
               week("€100.00", "02/12/2024", product="Lampante olive oil (2%)"))
    assert df["value"].tolist() == [4.0]


def test_fpma_tonnes_to_kg():
    df = world.parse_fpma({"datapoints": [point(210.0, "2026-09-01")]})
    assert df.to_dict("records") == [{"date": "2026-09", "value": pytest.approx(0.21)}]


def test_fpma_retail_price_is_left_as_it_is():
    assert world.parse_fpma({"datapoints": [point(110.38, "2026-11-01", None)]})["value"].tolist() == [110.38]


def test_fpma_missing_month_is_absent():
    df = world.parse_fpma({"datapoints": [point(190.67, "2026-11-01"), point(None, "2026-10-01"),
                                          point(210.0, "2026-09-01")]})
    assert df["date"].tolist() == ["2026-09", "2026-11"]


def test_imf_periods_line_up():
    payload = {"data": {
        "dataSets": [{"series": {"0:0:0:0": {"observations": {
            "0": ["3261.654", None, 0], "1": ["3198.402", None, 0], "10": ["2747.898", None, 0],
            "2": ["3104.064", None, 0]}}}}],
        "structures": [{"dimensions": {"observation": [{"id": "TIME_PERIOD", "values": [
            {"value": f"1992-M{m:02d}"} for m in range(1, 13)]}]}}]}}
    df = world.parse_imf(payload)
    assert df["date"].tolist() == ["1992-01", "1992-02", "1992-03", "1992-11"]
    assert df["value"].iloc[0] == pytest.approx(3.261654)


def test_fx_month_is_the_mean_of_its_days():
    fx = world.fx_monthly(pd.DataFrame({
        "date": ["2024-01-02", "2024-01-03", "2024-02-01"], "eur_try": [32.0, 34.0, 33.0],
        "eur_usd": [1.0, 1.2, 1.1], "usd_try": [30.0, 31.0, 30.0]}))
    assert list(fx.columns) == ["month", "usd_try", "eur_try", "eur_usd"]
    assert fx.iloc[0].tolist() == ["2024-01", 30.5, 33.0, pytest.approx(1.1)]


def test_china_aggregate_is_dropped():
    rows = pd.DataFrame({
        "Area Code": [351, 41, 223, 5000, 223], "Area": ["China", "China, mainland", "Türkiye", "World", "Türkiye"],
        "Item": ["Wheat"] * 4 + ["Rice"], "Element": "Production", "Year": 2024, "Unit": "t", "Value": 1.0})
    df = world.crop_production(rows, {"Wheat"})
    assert df["area_code"].tolist() == [41, 223]
    assert list(df.columns) == ["area_code", "area", "item", "element", "year", "unit", "value"]


def test_weather_is_one_call_per_year_for_every_place():
    calls = []

    class Session:
        def get(self, url, params=None, timeout=None):
            calls.append(params)

            class Reply:
                status_code = 200

                def raise_for_status(self):
                    pass

                def json(self):
                    return [{"daily": {"time": ["2024-10-01"], "precipitation_sum": [v]}} for v in (1.5, None)]
            return Reply()

    df = world.fetch_weather({"konya": (37.87, 32.48), "edirne": (41.68, 26.56)}, 2023, Session(),
                             today=dt.date(2024, 12, 24))
    assert len(calls) == 2 and calls[0]["latitude"] == "37.87,41.68"
    assert (calls[0]["start_date"], calls[0]["end_date"]) == ("2023-01-01", "2023-12-31")
    assert calls[1]["end_date"] == "2024-12-17"  # the archive lags a few days
    # A day without a reading is left out, not stored as zero rain.
    assert set(df["location"]) == {"konya"}


def test_a_passing_server_error_is_retried(monkeypatch):
    monkeypatch.setattr(world.time, "sleep", lambda s: None)
    codes = [502, 429, 200]

    class Session:
        def get(self, url, params=None, timeout=None):
            reply = requests.Response()
            reply.status_code, reply._content = codes.pop(0), b'{"ok": 1}'
            return reply

    assert world._get_json(Session(), "https://x") == {"ok": 1} and codes == []


FIXTURES = Path(__file__).parent / "fixtures"


def saved(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


ROUEN = "Rouen|Feed barley|Rendu Port - Delivered"


def test_barley_from_the_commission():
    """One zero price is no price, and the week that is listed twice counts once."""
    weeks = saved("ec_cereal.json")
    rouen = [w for w in weeks if w["marketName"] == "Rouen" and w["productName"] == "Feed barley"]
    zero = [w["beginDate"] for w in rouen if w["price"] == "€,00"]
    june = {w["beginDate"]: float(w["price"][1:].replace(",", ".")) for w in rouen if w["beginDate"].endswith("06/2025")}
    df = world.parse_ec_cereal(weeks, *ROUEN.split("|")).set_index("date")["value"]
    assert len(zero) == 1 and df.min() > 0.1
    assert sum(w["beginDate"] == "30/06/2025" for w in rouen) == 2
    assert df["2025-06"] == pytest.approx(sum(june.values()) / len(june) / 1000)


def test_a_series_without_prices_is_an_error(monkeypatch):
    monkeypatch.setattr(world, "_get_json", lambda *args: saved("ec_cereal.json"))
    with pytest.raises(ValueError, match="Ruen"):
        world.fetch_series({"b": WorldSeries("ec_cereal", "FR|Ruen|Feed barley|x")}, session=None)


def test_barley_from_the_fao():
    df = world.parse_fpma(saved("fpma_barley.json"))
    assert df.iloc[-1].to_dict() == {"date": "2026-11", "value": pytest.approx(0.19886)}


def test_imf_cents_per_pound():
    df = world.parse_imf(saved("imf_cotton.json"), per_kg=CENTS_PER_LB)
    assert df.iloc[-1].to_dict() == {"date": "2026-11", "value": pytest.approx(1.983, abs=0.001)}


def test_series_from_every_source(monkeypatch):
    """Each entry names its source, and comes back in the store's layout."""
    replies = {world.FPMA_URL.format("abc"): saved("fpma_barley.json"),
               world.IMF_URL.format("PCOTTIND"): saved("imf_cotton.json"),
               world.EC_URL: [week("€400.00", "02/12/2024")], world.CEREAL_URL: saved("ec_cereal.json")}
    monkeypatch.setattr(world, "_get_json", lambda session, url, params=None: replies[url])
    asked = []
    book = (FIXTURES / "worldbank_monthly.xlsx").read_bytes()
    monkeypatch.setattr(world.worldbank, "download", lambda session: asked.append(1) or book)
    out = world.fetch_series({
        "barley": WorldSeries("fpma", "abc"),
        "cotton_imf": WorldSeries("imf", "PCOTTIND", per_kg=CENTS_PER_LB),
        "jaen": WorldSeries("ec_olive", f"{JAEN}|{EXTRA_VIRGIN}", currency="EUR"),
        "rouen": WorldSeries("ec_cereal", f"FR|{ROUEN}", currency="EUR"),
        "maize": WorldSeries("worldbank", "Maize"),
        "rice": WorldSeries("worldbank", "Rice, Thai 5%")}, session=None)
    last = out.groupby("series").tail(1).set_index("series")
    assert list(out.columns) == ["date", "series", "currency", "value", "unit"]
    assert last["value"].round(3).to_dict() == {
        "barley": 0.199, "cotton_imf": 1.983, "jaen": 4.0, "maize": 0.212, "rice": 0.512, "rouen": 0.221}
    assert last["currency"].to_dict()["jaen"] == "EUR" and len(asked) == 1


def test_an_unknown_source_is_named():
    with pytest.raises(ValueError, match="cotton.*usda"):
        world.fetch_series({"cotton": WorldSeries("usda", "x")}, session=None)


def test_the_commissions_addresses():
    """The olive oil address on ec.europa.eu is only a forward and will be switched off."""
    assert world.EC_URL == "https://api.tech.ec.europa.eu/agrifood/api/oliveOil/prices"
    assert world.CEREAL_URL == "https://api.tech.ec.europa.eu/agrifood/api/cereal/prices"
