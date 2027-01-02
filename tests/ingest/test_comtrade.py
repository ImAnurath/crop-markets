import datetime as dt
import json

import pandas as pd
import pytest
import requests
from pandas.testing import assert_frame_equal

from hazelnut.ingest import comtrade, store


def row(code="1001", flow="X", partner=276, **extra):
    return {"period": "202401", "flowCode": flow, "cmdCode": code, "partnerCode": partner,
            "partner2Code": 0, "customsCode": "C00", "motCode": 0,
            "netWgt": 10.0, "primaryValue": 5.0} | extra


def reply(rows=(), status=200):
    r = requests.Response()
    r.status_code, r.url = status, "https://comtradeapi.un.org/x"
    r._content = json.dumps({"count": len(rows), "data": list(rows)}).encode()
    return r


class FakeSession:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def get(self, url, params=None, timeout=None):
        self.calls.append(params)
        return self.replies[min(len(self.calls), len(self.replies)) - 1]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(comtrade.time, "sleep", lambda s: None)


def many(n, **kwargs):
    return [row(partner=i + 1, **kwargs) for i in range(n)]


def test_months_to_fetch_is_the_last_18_newest_first_then_any_hole():
    months = pd.period_range("2020-01", "2024-12", freq="M").astype(str)
    stored = pd.DataFrame({"date": [m for m in months if m != "2021-03"]})
    got = comtrade.months_to_fetch(stored, "2020-01", dt.date(2024, 12, 24))
    assert got == [*pd.period_range("2023-07", "2024-12", freq="M").astype(str)[::-1], "2021-03"]


def test_a_month_known_to_be_empty_is_asked_again_only_while_it_is_recent():
    months = pd.period_range("2020-01", "2024-12", freq="M").astype(str)
    stored = pd.DataFrame({"date": [m for m in months if m not in ("2021-03", "2022-07", "2024-10")]})
    got = comtrade.months_to_fetch(stored, "2020-01", dt.date(2024, 12, 24), empty={"2021-03", "2024-10"})
    assert "2021-03" not in got
    assert got[-1] == "2022-07"  # a hole nobody has checked
    assert "2024-10" in got  # it may still be published


def test_empty_months_are_kept_per_crop_and_listed_once(tmp_path):
    assert comtrade.empty_months("cherry", tmp_path) == set()
    comtrade.save_empty_months("cherry", {"2005-03", "2005-02"}, tmp_path)
    comtrade.save_empty_months("barley", {"2006-01"}, tmp_path)
    comtrade.save_empty_months("cherry", {"2005-03", "2005-04"}, tmp_path)
    assert comtrade.empty_months("cherry", tmp_path) == {"2005-02", "2005-03", "2005-04"}
    assert comtrade.empty_months("barley", tmp_path) == {"2006-01"}
    assert (tmp_path / "comtrade" / "empty_months.csv").read_text().splitlines() == [
        "crop,date", "barley,2006-01", "cherry,2005-02", "cherry,2005-03", "cherry,2005-04"]


def test_nothing_stored_means_every_month():
    assert len(comtrade.months_to_fetch(pd.DataFrame(), "2020-01", dt.date(2024, 12, 24))) == 60


def test_reply_at_the_row_cap_is_split_by_code():
    session = FakeSession(reply(many(500)), reply(many(300)), reply(many(280, code="1101")))
    df = comtrade.fetch_month(("1001", "1101"), "M,X", "2024-01", session)
    assert len(df) == 580
    assert [c["cmdCode"] for c in session.calls] == ["1001,1101", "1001", "1101"]


def test_one_code_still_at_the_cap_is_split_by_flow():
    session = FakeSession(reply(many(500)), reply(many(300, flow="M")), reply(many(280)))
    df = comtrade.fetch_month(("1001",), "M,X", "2024-01", session)
    assert len(df) == 580 and [c["flowCode"] for c in session.calls] == ["M,X", "M", "X"]


def test_cap_that_cannot_be_split_raises():
    with pytest.raises(RuntimeError, match="row cap"):
        comtrade.fetch_month(("1001",), "X", "2024-01", FakeSession(reply(many(500))))


def test_only_total_rows_are_used():
    rows = [row(), row(motCode=1000), row(partner2Code=40), row(customsCode="C01")]
    df = comtrade.fetch_month(("1001",), "X", "2024-01", FakeSession(reply(rows)))
    assert df.to_dict("records") == [{"date": "2024-01", "flow": "X", "hs_code": "1001",
                                      "partner": 276, "net_kg": 10.0, "usd": 5.0}]


def test_missing_weight_stays_missing():
    df = comtrade.fetch_month(("1001",), "X", "2024-01", FakeSession(reply([row(netWgt=None)])))
    assert df["net_kg"].isna().all()


def test_rate_limit_is_retried_then_succeeds():
    session = FakeSession(reply(status=429), reply([row()]))
    assert len(comtrade.fetch_month(("1001",), "X", "2024-01", session)) == 1
    assert len(session.calls) == 2


def test_rate_limit_after_every_retry_raises():
    session = FakeSession(reply(status=429))
    with pytest.raises(requests.HTTPError):
        comtrade.fetch_month(("1001",), "X", "2024-01", session)
    assert len(session.calls) == 5


def test_hazelnut_interim_table_is_identical_from_the_store(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    months = {"200001": [row("080221", period="200001")],
              "200002": [],
              "200003": [row("080222", period="200003", partner=0, netWgt=None),
                         row("080221", period="200003", partner=999)]}
    for period, rows in months.items():
        (raw / f"{period}.json").write_text(json.dumps({"count": len(rows), "data": rows}), "utf-8")
    names = {276: "Germany", 0: "World"}
    old = pd.DataFrame([{
        "month": f"{r['period'][:4]}-{r['period'][4:]}", "hs_code": r["cmdCode"],
        "product": {"080221": "in_shell", "080222": "shelled"}[r["cmdCode"]],
        "partner": names.get(r["partnerCode"], str(r["partnerCode"])),
        "net_kg": r["netWgt"], "fob_usd": r["primaryValue"],
    } for rows in months.values() for r in rows]).sort_values(["month", "hs_code", "partner"])

    store.upsert("comtrade", "hazelnut", comtrade.import_raw(raw), comtrade.KEYS, tmp_path)
    new = comtrade.hazelnut_monthly(store.read("comtrade", "hazelnut", tmp_path), names)
    assert_frame_equal(new.reset_index(drop=True), old.reset_index(drop=True))
