import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest
import requests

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


def test_a_day_without_a_market_is_empty():
    rows = izmir.parse_day(None)
    assert rows.empty and list(rows.columns) == ["date", "name", "unit", "low", "high"]


@pytest.mark.parametrize("payload", [{}, {"message": "error"}, {"BultenTarihi": None, "HalFiyatListesi": []}])
def test_a_reply_without_its_date_is_refused(payload):
    with pytest.raises(ValueError, match="BultenTarihi"):
        izmir.parse_day(payload)


def test_units_in_small_letters():
    payload = {"BultenTarihi": "2022-01-03T00:00:00", "HalFiyatListesi": [
        {"MalAdi": "DOMATES SERA", "Birim": "kg", "AsgariUcret": 5, "AzamiUcret": 9}]}
    assert izmir.parse_day(payload)["unit"].tolist() == ["KG"]
    file = b"TARIH;MAL_TURU;MAL_ADI;BIRIM;ASGARI_UCRET;AZAMI_UCRET;ORTALAMA_UCRET\r\n2022-01-03;MEYVE;AYVA;kg;2;7;4.5\r\n"
    assert izmir.parse_year(file)["unit"].tolist() == ["KG"]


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
    assert {"BIBER CARLISTON", "HAVUC BEYPAZARI", "KAVUN KIRKAGAC"} <= set(day.index)  # Çarliston, Kırkağaç


def test_an_unknown_file_layout_is_refused():
    with pytest.raises(ValueError, match="layout"):
        izmir.parse_year(b"<html>moved</html>")
    with pytest.raises(ValueError, match="layout"):  # the two price columns the other way round
        izmir.parse_year(b"TARIH;MAL_TURU;MAL_ADI;BIRIM;AZAMI_UCRET;ASGARI_UCRET\r\n2022-01-03;MEYVE;AYVA;kg;7;2\r\n")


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


def test_rows_with_a_low_above_the_high_or_no_price_do_not_count():
    good = month(2, 2, 2, 2, 2)
    bad = [row(date="2024-05-11", low=10.0, high=1.7), row(date="2024-05-12", low=0.0, high=2.0)]
    assert izmir.monthly(pd.DataFrame(good + bad)).to_dict("records") == [
        {"month": "2024-05", "product": "tomato", "try_kg": 2.0, "days": 5}]


def kept_days(rows):
    return izmir.monthly(pd.DataFrame(rows))["days"].sum()


def test_a_typing_error_goes():
    """Carrots, May 2020: 30.0 typed for 3.0 on two days running."""
    prices = [("15", 0.6, 3.8), ("20", 0.6, 3.8), ("21", 0.6, 30.0), ("22", 0.6, 30.0), ("23", 0.7, 2.2),
              ("27", 0.6, 3.0), ("28", 0.6, 3.0), ("29", 0.6, 3.0)]
    rows = [row(date=f"2020-05-{d}", name="HAVUC", low=low, high=high) for d, low, high in prices]
    out = izmir.monthly(pd.DataFrame(rows))
    assert out["days"].tolist() == [6] and out["try_kg"].iloc[0] == pytest.approx(1.875)


def test_the_first_dear_days_of_a_season_stay():
    """Green plums, April 2014: 30 TL on the first day, 2.25 at the end of the month."""
    prices = [("02", 25, 35), ("03", 20, 30), ("04", 15, 25), ("07", 7.5, 15), ("08", 5, 12), ("09", 4, 8),
              ("10", 4, 8), ("11", 4, 8), ("14", 4, 7), ("15", 2.5, 6), ("16", 2.5, 6), ("17", 2.5, 5),
              ("18", 2.5, 5), ("21", 2, 4), ("22", 2, 5), ("24", 2, 4), ("25", 2, 4), ("28", 1.5, 3)]
    assert kept_days([row(date=f"2014-04-{d}", name="ERIK CAN", low=a, high=b) for d, a, b in prices]) == len(prices)


@pytest.mark.parametrize("price, days", [(50, 9), (51, 8), (2, 9), (1.9, 8)])
def test_the_limit_is_five_times_the_days_around(price, days):
    assert kept_days(month(10, 10, 10, 10, price, 10, 10, 10, 10)) == days


def test_each_kind_is_compared_with_itself():
    """Cluster tomatoes at six times the others are dear, not wrong."""
    assert izmir.monthly(pd.DataFrame(month(*[10] * 7) + month(*[60] * 7, name="DOMATES SALKIM")))[
        ["try_kg", "days"]].values.tolist() == [[35.0, 7]]


def test_too_few_days_around_means_no_check():
    thin = [row(date=f"2024-05-{d}", low=p, high=p) for d, p in (("02", 100), ("03", 10), ("06", 10), ("07", 10),
                                                                 ("08", 10))]
    assert kept_days(thin) == 5  # nothing before the first day to compare it with


def test_nothing_stored_gives_an_empty_table():
    assert list(izmir.monthly(pd.DataFrame()).columns) == ["month", "product", "try_kg", "days"]


class Reply:
    def __init__(self, status, payload=None, content=b""):
        self.status_code, self.payload = status, payload
        self.content = content or (json.dumps(payload).encode() if payload else b"")
        self.text = self.content.decode("utf-8", "replace")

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


class Broken:
    """Answers 200 with a web page `times` times before the real reply."""
    def __init__(self, times, reply):
        self.replies = [Reply(200, content=b"<html>maintenance</html>")] * times + [reply]

    def get(self, url, **kwargs):
        return self.replies.pop(0)


DAY = {"BultenTarihi": "2005-01-03T00:00:00", "HalFiyatListesi": [
    {"MalAdi": "DOMATES SERA", "Birim": "KG", "AsgariUcret": 1, "AzamiUcret": 2}]}


@pytest.fixture
def no_waits(monkeypatch):
    monkeypatch.setattr(izmir, "PAUSE", 0)
    monkeypatch.setattr(izmir, "WAITS", (0, 0))


def test_a_web_page_instead_of_prices_is_asked_again(no_waits, tmp_path):
    rows = izmir.fetch_days([dt.date(2005, 1, 3)], Broken(1, Reply(200, DAY)), tmp_path)
    assert len(rows) == 1 and json.loads((tmp_path / "2005-01-03.json").read_bytes()) == DAY


def test_a_broken_reply_is_never_saved(no_waits, tmp_path):
    with pytest.raises(ValueError):
        izmir.fetch_days([dt.date(2005, 1, 3)], Broken(3, None), tmp_path)
    with pytest.raises(ValueError, match="layout"):
        izmir.fetch_year(2006, {2006: "u"}, Broken(3, None), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_dead_server_is_not_asked_for_every_day(no_waits):
    class Dead:
        asked = 0

        def get(self, url, **kwargs):
            Dead.asked += 1
            raise requests.ConnectionError
    with pytest.raises(requests.ConnectionError):
        izmir.fetch_days([dt.date(2026, 1, 1) + dt.timedelta(days=d) for d in range(100)], Dead())
    assert Dead.asked < 60  # far fewer than 100 days with their retries; how many depends on the threads


TODAY = dt.date(2026, 12, 26)


def daily(first, last, name="DOMATES SERA"):
    return pd.DataFrame([row(date=str(d.date()), name=name) for d in pd.date_range(first, last)])


@pytest.mark.parametrize("last, start, cut", [
    ("2026-12-25", "2026-12-05", False),
    ("2026-11-10", "2026-11-10", False),   # six weeks without a run
    ("2026-03-01", "2026-08-28", True)])   # more than the limit
def test_the_weekly_run_starts_where_the_store_ends(last, start, cut):
    assert izmir.weekly_start(daily("2024-01-01", last), TODAY) == (dt.date.fromisoformat(start), cut)


def test_a_crop_out_of_season_asks_for_three_weeks():
    cherries = pd.concat([daily("2025-05-05", "2025-07-25"), daily("2026-05-05", "2026-09-10")])
    assert izmir.weekly_start(cherries, TODAY) == (dt.date(2026, 12, 5), False)


def test_a_season_missed_since_the_last_one_is_seen():
    cherries = pd.concat([daily("2025-05-05", "2025-07-25")])
    assert izmir.weekly_start(cherries, dt.date(2026, 6, 20)) == (dt.date(2026, 2, 20), True)
