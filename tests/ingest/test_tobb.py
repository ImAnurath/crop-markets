import datetime as dt
import importlib.util
from pathlib import Path

import pytest

from hazelnut.crops import CropSpec, fetch_specs
from hazelnut.ingest import tobb

HERE = Path(__file__).resolve().parent
ROWS = (HERE / "fixtures" / "tobb_rows.html").read_text(encoding="utf-8")
EMPTY = (HERE / "fixtures" / "tobb_empty.html").read_text(encoding="utf-8")
COLUMNS = ["date", "exchange", "price_min", "price_max", "price_avg", "quantity_kg", "trades", "value_try"]


class FakeReply:
    def __init__(self, text):
        self.text, self.status_code = text, 200

    def raise_for_status(self):
        pass


class FakeSession:
    def __init__(self, text):
        self.text, self.calls = text, []

    def post(self, url, data=None, **kwargs):
        self.calls.append((url, data))
        return FakeReply(self.text)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(tobb.time, "sleep", lambda s: None)
    monkeypatch.setattr(tobb, "tobb_ca_bundle", lambda: "ca.pem")


def one_product(*codes):
    return CropSpec(slug="x", tobb={"seed": (4, codes)}, comtrade=(), world={}, weather={})


def test_exchange_name_is_plain_and_stable():
    assert tobb.exchange_name("EDIRNE TICARET BORSASI") == "EDIRNE"
    assert tobb.exchange_name("BABAESKİ TİCARET BORSASI") == "BABAESKI"


def test_parse_rows_reads_turkish_numbers():
    df = tobb.parse_rows(ROWS)
    assert list(df.columns) == COLUMNS and len(df) == 3
    first = df.iloc[0]
    assert (first.date, first.exchange) == ("2025-01-06", "EDIRNE")
    assert (first.price_avg, first.quantity_kg, first.value_try) == (22.825, 26500, 604862.50)
    assert tobb.tr_number("1.234,56") == 1234.56


def test_page_without_rows_gives_an_empty_frame_with_columns():
    df = tobb.parse_rows(EMPTY)
    assert df.empty and list(df.columns) == COLUMNS


def test_bread_wheat_has_19_codes_and_not_durum():
    _, codes = fetch_specs()["wheat"].tobb["bread"]
    assert len(codes) == len(set(codes)) == 19 and 807 not in codes


def test_fetch_asks_only_from_the_start_date():
    session = FakeSession(EMPTY)
    df = tobb.fetch(one_product(602), dt.date(2025, 1, 1), session, today=dt.date(2025, 6, 30))
    assert df.empty and len(session.calls) == 1
    form = session.calls[0][1]
    assert (form["gun1"], form["ay1"], form["yil1"]) == ("01", "01", "2025")
    assert (form["gun2"], form["ay2"], form["yil2"]) == ("30", "06", "2025")


def test_long_ranges_are_asked_one_year_at_a_time():
    session = FakeSession(EMPTY)
    tobb.fetch(one_product(602), dt.date(2024, 3, 1), session, today=dt.date(2026, 2, 1))
    spans = [(f["ay1"], f["yil1"], f["ay2"], f["yil2"]) for _, f in session.calls]
    assert spans == [("03", "2024", "12", "2024"), ("01", "2025", "12", "2025"), ("01", "2026", "02", "2026")]


def test_same_day_repeats_get_a_running_number():
    row = ROWS[ROWS.index("<tr>", ROWS.index("<tbody>")):ROWS.index("</tr>", ROWS.index("<tbody>")) + 5]
    session = FakeSession(ROWS.replace("<tbody>", "<tbody>" + row))
    df = tobb.fetch(one_product(602), dt.date(2025, 1, 1), session, today=dt.date(2025, 6, 30))
    assert not df.duplicated(tobb.KEYS).any()
    assert sorted(df.loc[df["date"] == "2025-01-06", "n"]) == [1, 2]


def test_one_failing_source_does_not_stop_the_others(capsys):
    spec = importlib.util.spec_from_file_location(
        "fetch_crops", HERE.parents[1] / "scripts" / "fetch_crops.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    done = []

    def broken(crop, since):
        raise RuntimeError("down")

    mod.SOURCES = {"bad": broken, "good": lambda crop, since: done.append(crop.slug)}
    assert mod.main(["--crop", "wheat"]) == 1
    assert done == ["wheat"]
    assert capsys.readouterr().out.strip().splitlines()[-1] == "failed sources: bad/wheat"
