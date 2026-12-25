import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest

from hazelnut.ingest import izmir

FIXTURES = Path(__file__).parent / "fixtures"
TOMATO = {"tomato": ["DOMATES SALKIM", "DOMATES SERA", "DOMATES (DİĞER)"]}
COLUMNS = ["date", "product", "name", "unit", "low", "high"]


def row(date="2024-05-02", name="DOMATES SERA", unit="KG", low=10.0, high=20.0, product="tomato"):
    return dict(zip(COLUMNS, (date, product, name, unit, low, high), strict=True))


def month(*prices, **kwargs):
    """One row a day from 1 May 2024, low and high the same."""
    return [row(date=f"2024-05-{d:02d}", low=p, high=p, **kwargs) for d, p in enumerate(prices, 1)]


def test_a_days_reply():
    rows = izmir.parse_day(json.loads((FIXTURES / "izmir_day.json").read_text(encoding="utf-8")))
    cluster = rows[rows["name"] == "DOMATES SALKIM"]
    assert cluster.to_dict("records") == [
        {"date": "2026-12-24", "name": "DOMATES SALKIM", "unit": "KG", "low": 40.0, "high": 90.0}]
    assert rows.loc[rows["name"] == "ANANAS", "unit"].tolist() == ["ADET"]


@pytest.mark.parametrize("payload", [None, {}, {"HalFiyatListesi": []}, {"BultenTarihi": None, "HalFiyatListesi": None}])
def test_a_day_without_a_market_is_empty(payload):
    rows = izmir.parse_day(payload)
    assert rows.empty and list(rows.columns) == ["date", "name", "unit", "low", "high"]


def test_a_yearly_file():
    rows = izmir.parse_year((FIXTURES / "izmir_2006.csv").read_bytes())
    first = rows[(rows["date"] == "2006-01-02") & (rows["name"] == "DOMATES SERA")]
    assert first[["low", "high"]].values.tolist() == [[0.2, 0.8]]
    assert set(rows["unit"]) == {"KG", "KOLİ"}


def test_the_2025_file_is_a_printed_report():
    rows = izmir.parse_year((FIXTURES / "izmir_2025.csv").read_bytes())
    assert rows["date"].unique().tolist() == ["2025-01-01", "2025-01-02"]
    day = rows[rows["date"] == "2025-01-01"].set_index("name")
    assert day.loc["BAKLA", ["low", "high"]].tolist() == [30, 60]            # left half of the page
    assert day.loc["DOMATES SALKIM", ["low", "high"]].tolist() == [35, 65]   # right half
    assert day.loc["ANANAS", "unit"] == "ADET"


def test_an_unknown_file_layout_is_refused():
    with pytest.raises(ValueError, match="layout"):
        izmir.parse_year(b"<html>moved</html>")


@pytest.mark.parametrize("spelling", ["DOMATES  SALKIM  (İYİ TARIM)", "DOMATES SALKIM (İYİ TARIM)",
                                      "Domates Salkım(iyi tarım) "])
def test_one_name_for_every_spelling(spelling):
    assert izmir.market_name(spelling) == "DOMATES SALKIM (IYI TARIM)"


def test_pick_keeps_the_crops_names_in_the_store_layout():
    market = pd.DataFrame([row(), row(name="ELMA GOLDEN"), row(name="DOMATES (DIGER)")]).drop(columns="product")
    rows = izmir.pick(market, TOMATO)
    assert list(rows.columns) == COLUMNS
    assert rows["name"].tolist() == ["DOMATES (DIGER)", "DOMATES SERA"] and set(rows["product"]) == {"tomato"}


def test_a_name_listed_twice_on_a_day_is_averaged():
    market = pd.DataFrame([row(low=5, high=14), row(low=3, high=16)]).drop(columns="product")
    assert izmir.pick(market, TOMATO)[["low", "high"]].values.tolist() == [[4, 15]]


def test_an_unknown_name_is_an_error_that_names_it():
    with pytest.raises(ValueError, match=r"tomato.*DOMATES SERRA.*DOMATES SERA"):
        izmir.check_names({"tomato": ["DOMATES SERRA"]}, ["DOMATES SERA", "ELMA GOLDEN"])
    izmir.check_names({"tomato": ["DOMATES  SERA"]}, ["DOMATES SERA"])


def test_month_is_the_mean_of_the_midpoints():
    rows = [row(date=f"2024-05-0{d}", low=10, high=20 + d) for d in range(1, 6)]
    assert izmir.monthly(pd.DataFrame(rows)).to_dict("records") == [
        {"month": "2024-05", "product": "tomato", "try_kg": 16.5, "days": 5}]


def test_every_market_day_counts_once():
    """A day with two kinds on sale weighs as much as a day with one."""
    rows = month(10, 10, 10, 10, 10) + month(40, name="DOMATES SALKIM")
    assert izmir.monthly(pd.DataFrame(rows))[["try_kg", "days"]].values.tolist() == [[13.0, 5]]


def test_crates_pieces_and_bunches_are_dropped():
    rows = month(10, 10, 10, 10, 10) + month(300, 300, name="DOMATES SALKIM", unit="KOLİ")
    assert izmir.monthly(pd.DataFrame(rows))["try_kg"].tolist() == [10.0]
    assert izmir.monthly(pd.DataFrame(month(5, 5, 5, 5, 5, unit="ADET"))).empty


def test_four_market_days_are_too_few():
    assert izmir.monthly(pd.DataFrame(month(10, 10, 10, 10))).empty


def test_impossible_rows_do_not_count():
    good = month(2, 2, 2, 2, 2)
    bad = [row(date="2024-05-10", low=0.6, high=30.0),   # 0.6-3.0 typed without the point
           row(date="2024-05-11", low=10.0, high=1.7), row(date="2024-05-12", low=0.0, high=2.0)]
    assert izmir.monthly(pd.DataFrame(good + bad)).to_dict("records") == [
        {"month": "2024-05", "product": "tomato", "try_kg": 2.0, "days": 5}]


def test_old_lira():
    old = [row(date=f"2003-05-0{d}", low=300_000, high=500_000) for d in range(1, 6)]
    already_new = [row(date=f"2004-05-0{d}", low=0.3, high=0.5) for d in range(1, 6)]
    assert izmir.monthly(pd.DataFrame(old + already_new))["try_kg"].tolist() == [0.4, 0.4]


def test_nothing_stored_gives_an_empty_table():
    assert list(izmir.monthly(pd.DataFrame()).columns) == ["month", "product", "try_kg", "days"]


class Reply:
    def __init__(self, status, payload=None, content=b""):
        self.status_code, self.payload = status, payload
        self.content = content or (json.dumps(payload).encode() if payload else b"")

    def raise_for_status(self):
        assert self.status_code < 400

    def json(self):
        return self.payload


class Market:
    """Closed on 2 January; a yearly file for 2006 only."""
    def __init__(self):
        self.asked = []

    def get(self, url, **kwargs):
        self.asked.append(url)
        if url == izmir.FILES_URL:
            return Reply(200, {"result": {"resources": [
                {"name": "Güncel Fiyatlar", "format": "API", "url": "x"},
                {"name": "2006 Yılı Günlük Fiyatlar", "format": "CSV", "url": "https://files/2006.csv"}]}})
        if url.endswith("2006.csv"):
            return Reply(200, content=(FIXTURES / "izmir_2006.csv").read_bytes())
        day = url[-10:]
        if day.endswith("01-02"):
            return Reply(204)
        return Reply(200, {"BultenTarihi": f"{day}T00:00:00", "HalFiyatListesi": [
            {"MalAdi": "DOMATES SERA", "Birim": "KG", "AsgariUcret": 1, "AzamiUcret": 2}]})


@pytest.fixture
def market(monkeypatch):
    monkeypatch.setattr(izmir, "PAUSE", 0)
    return Market()


def test_a_day_already_saved_is_not_asked_again(market, tmp_path):
    days = [dt.date(2005, 1, 1), dt.date(2005, 1, 2), dt.date(2005, 1, 3)]
    first = izmir.fetch_days(days, market, tmp_path)
    assert first["date"].tolist() == ["2005-01-01", "2005-01-03"] and len(market.asked) == 3
    assert izmir.fetch_days(days, market, tmp_path).equals(first) and len(market.asked) == 3


def test_a_year_comes_from_its_file_when_there_is_one(market, tmp_path):
    files = izmir.year_files(market)
    assert files == {2006: "https://files/2006.csv"}
    rows = izmir.fetch_year(2006, files, market, tmp_path, today=dt.date(2026, 12, 26))
    assert rows["date"].min() == "2006-01-02" and len(market.asked) == 2


def test_a_year_without_a_file_is_asked_day_by_day_without_sundays(market, tmp_path):
    izmir.fetch_year(2026, {}, market, tmp_path, today=dt.date(2026, 1, 12))
    asked = [url[-10:] for url in market.asked]
    assert len(asked) == 10 and "2026-01-04" not in asked and "2026-01-11" not in asked
    # A bulletin can still change or appear late, so the newest days are never kept as raw copies.
    assert not (tmp_path / "2026-01-12.json").exists()


START = dt.date(2025, 9, 1)
CLUSTER = {"tomato": ["DOMATES SALKIM", "DOMATES SERA"]}


def listed(name, *days):
    return pd.DataFrame([row(date=d, name=name) for d in days])


def test_a_renamed_kind_is_reported_with_the_new_names():
    stored = pd.concat([listed("DOMATES SALKIM", "2024-09-05", "2025-08-20"), listed("DOMATES SERA", "2025-08-20")])
    market = pd.concat([listed("DOMATES SERA", "2025-09-02"), listed("DOMATES SALKIM (IYI TARIM)", "2025-09-02"),
                        listed("ELMA GOLDEN", "2025-09-02")])
    (line,) = izmir.gone_names(market, stored, CLUSTER, START)
    assert "DOMATES SALKIM is no longer listed" in line and line.endswith("in use: DOMATES SALKIM (IYI TARIM)")


@pytest.mark.parametrize("days, on_sale", [
    (["2025-08-20"], "DOMATES SERA"),                  # not there a year ago: the season ended
    (["2024-09-05"], "DOMATES SERA"),                  # gone for longer: already reported, or out of season
    (["2024-09-05", "2025-08-20"], "ELMA GOLDEN"),     # no tomatoes at all
    (["2024-09-05", "2025-08-20"], "DOMATES SALKIM")])
def test_the_end_of_a_season_is_not_reported(days, on_sale):
    assert izmir.gone_names(listed(on_sale, "2025-09-02"), listed("DOMATES SALKIM", *days), CLUSTER, START) == []
