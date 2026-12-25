"""One request that survives a dropped connection, a rate limit and a server error."""

import datetime as dt

import pytest
import requests

from hazelnut.crops import WorldSeries, fetch_specs
from hazelnut.ingest import comtrade, http, tobb, world


class Reply:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self.payload, self.text = status, payload, text

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class Session:
    """Answers with each item in turn: an exception is raised, a reply returned."""

    def __init__(self, *items):
        self.items, self.calls = list(items), 0

    def get(self, *args, **kwargs):
        self.calls += 1
        item = self.items.pop(0) if len(self.items) > 1 else self.items[0]
        if isinstance(item, Exception):
            raise item
        return item

    post = get


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    slept = []
    monkeypatch.setattr(http.time, "sleep", slept.append)
    return slept


@pytest.mark.parametrize("failure", [requests.ConnectionError("reset"), requests.Timeout("slow"),
                                     Reply(429), Reply(502)])
def test_a_passing_failure_is_tried_again(failure, waits):
    session = Session(failure, Reply(payload={"ok": 1}))
    assert http.send(lambda: session.get("u"), waits=(3, 6)).json() == {"ok": 1}
    assert waits == [3]


def test_it_gives_up_after_the_last_wait():
    down = Session(requests.ConnectionError("reset"))
    with pytest.raises(requests.ConnectionError):
        http.send(lambda: down.get("u"), waits=(3, 6))
    assert down.calls == 3
    with pytest.raises(requests.HTTPError):
        http.send(lambda: Session(Reply(503)).get("u"), waits=(3,))


def test_a_refused_request_is_not_repeated():
    session = Session(Reply(404))
    with pytest.raises(requests.HTTPError):
        http.send(lambda: session.get("u"), waits=(3, 6))
    assert session.calls == 1


def test_every_fetcher_survives_a_dropped_connection():
    dropped = requests.ConnectionError("reset")
    trade = Session(dropped, Reply(payload={"data": [], "count": 0}))
    assert comtrade.fetch_month(("1001",), "M", "2024-01", trade).empty and trade.calls == 2
    prices = Session(dropped, Reply(payload={"datapoints": []}))
    assert world.fetch_series({"x": WorldSeries("fpma", "id")}, prices).empty and prices.calls == 2
    exchange = Session(dropped, Reply(text=""))
    tobb.fetch(fetch_specs()["sunflower"], dt.date(2026, 1, 1), exchange, today=dt.date(2026, 1, 2))
    assert exchange.calls >= 2


class CutOff(Reply):
    """A reply that ended halfway: status 200, but not whole JSON."""

    def json(self):
        raise requests.exceptions.JSONDecodeError("Unterminated string", "{", 1)


@pytest.mark.parametrize("failure", [CutOff(), requests.exceptions.ChunkedEncodingError("ended early")])
def test_a_reply_cut_off_halfway_is_tried_again(failure, waits):
    session = Session(failure, Reply(payload={"ok": 1}))
    assert http.send_json(lambda: session.get("u"), waits=(3, 6)) == {"ok": 1}
    assert waits == [3]


def test_a_reply_that_is_never_whole_is_an_error():
    session = Session(CutOff())
    with pytest.raises(requests.exceptions.JSONDecodeError):
        http.send_json(lambda: session.get("u"), waits=(3, 6))
    assert session.calls == 3


def test_every_json_source_survives_a_cut_off_reply():
    trade = Session(CutOff(), Reply(payload={"data": [], "count": 0}))
    assert comtrade.fetch_month(("1001",), "M", "2024-01", trade).empty and trade.calls == 2
    prices = Session(CutOff(), Reply(payload={"datapoints": []}))
    assert world.fetch_series({"x": WorldSeries("fpma", "id")}, prices).empty and prices.calls == 2
