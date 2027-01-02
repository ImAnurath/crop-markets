"""Stored trade: the world, a fixed list of countries and the others grouped, within the UN's limit."""

import datetime as dt
import importlib.util
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from hazelnut.ingest import comtrade, store
from hazelnut.crops import fetch_specs

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fetch_crops.py"
LIVE = ["hazelnut", "wheat", "olive-oil", "sunflower"]
ROW_LIMIT = 90_000  # the UN lets free tools republish at most 100,000
KEEP = pd.DataFrame({"crop": "wheat", "flow": "X", "hs_code": "1101", "partner": range(1, 26)})


def month(countries=200, date="2025-01", code="1101", no_weight=(), flow="X"):
    """A reply: the world and ``countries`` countries, the first the largest."""
    rows = [(date, flow, code, p, None if p in no_weight else 2.0 * (300 - p), float(300 - p))
            for p in range(1, countries + 1)]
    df = pd.DataFrame(rows, columns=comtrade.COLUMNS)
    world = (date, flow, code, 0, None if no_weight else df["net_kg"].sum(), df["usd"].sum())
    return pd.DataFrame([world, *df.itertuples(index=False)], columns=comtrade.COLUMNS).astype({"net_kg": float})


# --- trimming ---------------------------------------------------------------------------------

def test_trimming_keeps_the_total_and_groups_the_rest_by_known_weight():
    rows = month(no_weight={3, 50, 60})
    out = comtrade.trim(rows, KEEP).set_index("partner")
    assert list(out.index) == [0, *range(1, 26), 9001, 9002]
    assert out.drop(index=0)["usd"].sum() == out.loc[0, "usd"] == rows.loc[0, "usd"]
    assert out.loc[9002, "usd"] == 250 + 240 and pd.isna(out.loc[9002, "net_kg"])  # unknown, not zero
    assert out["net_kg"].drop([0, 9002]).sum() == rows["net_kg"][1:].sum()


def test_a_zero_beside_a_value_is_an_unknown_weight():
    rows = month(no_weight={50}).fillna({"net_kg": 0.0})
    out = comtrade.trim(rows, KEEP).set_index("partner")
    assert pd.isna(out.loc[9002, "net_kg"]) and out.loc[9002, "usd"] == 250


def test_trimmed_rows_are_left_as_they_are():
    once = comtrade.trim(month(no_weight={50}), KEEP)
    assert_frame_equal(comtrade.trim(once, KEEP), once)


def test_a_product_without_a_list_of_countries_is_an_error_not_a_lost_product():
    with pytest.raises(ValueError, match="1001"):
        comtrade.trim(month(code="1001"), KEEP)


def test_the_world_weight_comes_out_the_same_after_trimming():
    for no_weight in ({199}, {1, 2, 3}):  # the others cover 99% of the value, and do not
        rows = month(no_weight=no_weight)
        before, after = (comtrade.with_world_weights(r).iloc[0]["net_kg"] for r in (rows, comtrade.trim(rows, KEEP)))
        assert before == after or (pd.isna(before) and pd.isna(after))
        assert pd.isna(after) == (no_weight != {199})


def test_corrections_reach_the_grouped_rows():
    fixes = pd.DataFrame({"date": ["2025-01"], "flow": ["X"], "hs_code": ["1101"], "factor": [0.5]})
    rows = month(no_weight={50})
    assert_frame_equal(comtrade.corrected(comtrade.trim(rows, KEEP), fixes),
                       comtrade.trim(comtrade.corrected(rows, fixes), KEEP))


MONTHS_TO_FETCH = comtrade.months_to_fetch  # the real one; the fixture replaces it


# --- the weekly refetch -----------------------------------------------------------------------

@pytest.fixture
def script(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("fetch_crops", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    upsert, read = store.upsert, store.read
    monkeypatch.setattr(store, "STORE", tmp_path)
    monkeypatch.setattr(store, "upsert", lambda *a, **k: upsert(*a, root=tmp_path, **k))
    monkeypatch.setattr(store, "read", lambda *a: read(*a, root=tmp_path))
    names = pd.DataFrame({"partner": range(20), "name": ["World"] + [f"P{i}" for i in range(1, 20)]})
    monkeypatch.setattr(comtrade, "fetch_partners", lambda session: names)
    monkeypatch.setattr(comtrade, "months_to_fetch", lambda *a, **k: ["2025-01"])
    (tmp_path / "comtrade").mkdir()
    KEEP.to_csv(tmp_path / "comtrade" / "kept_partners.csv", index=False)
    return mod


def refetch(script, monkeypatch, reply):
    monkeypatch.setattr(comtrade, "fetch_month", lambda *a: reply)
    script.fetch_comtrade(fetch_specs()["wheat"], None)
    return store.read("comtrade", "wheat")


def test_a_refetch_with_every_country_leaves_the_trimmed_store_unchanged(script, monkeypatch, tmp_path, capsys):
    first = refetch(script, monkeypatch, month())
    file = tmp_path / "comtrade" / "wheat" / "2025.csv"
    stored = file.read_bytes()
    assert len(first) == 27 and set(first["partner"]) == {0, 9001, *range(1, 26)}
    refetch(script, monkeypatch, month())
    assert file.read_bytes() == stored and "warning" not in capsys.readouterr().out


def test_a_reply_that_lost_only_small_countries_is_still_caught(script, monkeypatch, capsys):
    """After trimming it has as many rows as before; its countries no longer add up to the world."""
    first = refetch(script, monkeypatch, month())
    broken = month().iloc[:100]
    assert len(comtrade.trim(broken, KEEP)) == len(first)
    assert_frame_equal(refetch(script, monkeypatch, broken), first)
    out = capsys.readouterr().out
    assert "do not add up" in out and "kept the old copy of 2025-01 X 1101" in out


def test_a_reply_that_lost_large_countries_is_still_caught(script, monkeypatch, capsys):
    """Here the world is too small as well, so only the number of countries gives it away."""
    first = refetch(script, monkeypatch, month())
    assert_frame_equal(refetch(script, monkeypatch, month(countries=15)), first)
    assert "kept the old copy of 2025-01 X 1101" in capsys.readouterr().out


def test_a_revised_month_replaces_the_stored_one(script, monkeypatch):
    refetch(script, monkeypatch, month())
    revised = month().assign(usd=lambda d: d["usd"] * 1.1)
    stored = refetch(script, monkeypatch, revised).sort_values("partner", ignore_index=True)
    assert_frame_equal(stored, comtrade.trim(revised, KEEP))


# --- crops that store only totals ---------------------------------------------------------------

class Session:
    """Answers from ``rows`` as the UN would, and remembers what was asked."""

    def __init__(self, rows, fail=()):
        self.rows, self.fail, self.calls = rows, set(fail), []

    def get(self, url, params=None, timeout=None):
        self.calls.append(params)
        p = {k: str(v) for k, v in params.items()}
        if "partnerCode" not in p and p["cmdCode"] in self.fail:
            raise RuntimeError(f"no reply for {p['cmdCode']}")
        r = self.rows
        r = r[r["hs_code"].isin(p["cmdCode"].split(",")) & r["flow"].isin(p["flowCode"].split(","))
              & (r["date"].str.replace("-", "") == p["period"])]
        if "partnerCode" in p:
            r = r[r["partner"].astype(str) == p["partnerCode"]]
        data = [{"period": p["period"], "flowCode": x.flow, "cmdCode": x.hs_code, "partnerCode": x.partner,
                 "partner2Code": 0, "customsCode": "C00", "motCode": 0, "primaryValue": x.usd,
                 "netWgt": None if pd.isna(x.net_kg) else x.net_kg} for x in r.itertuples()]
        return type("Reply", (), {"status_code": 200, "raise_for_status": lambda self: None,
                                  "json": lambda self: {"count": len(data), "data": data}})()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(comtrade.time, "sleep", lambda s: None)


def test_totals_of_many_codes_come_in_one_request():
    session = Session(pd.concat([month(), month(code="1001", flow="M")]))
    got = comtrade.fetch_totals(("1001", "1101"), "2025-01", session)
    assert len(session.calls) == 1 and set(got["partner"]) == {0} and set(got["hs_code"]) == {"1001", "1101"}
    assert session.calls[0]["cmdCode"] == "1001,1101" and session.calls[0]["period"] == "202501"


def test_totals_at_the_row_cap_are_refused(monkeypatch):
    monkeypatch.setattr(comtrade, "ROW_CAP", 1)
    with pytest.raises(RuntimeError, match="cap"):
        comtrade.fetch_totals(("1101",), "2025-01", Session(month()))


def test_a_missing_world_weight_is_filled_when_the_countries_cover_it_else_empty():
    rows = pd.concat([month(no_weight={199}), month(code="1001", no_weight={1, 2, 3}).fillna({"net_kg": 0.0}),
                      month(code="1509")], ignore_index=True)
    session = Session(rows)
    got = comtrade.fill_world_weights(comtrade.fetch_totals(("1001", "1101", "1509"), "2025-01", session), session)
    kg = got.set_index("hs_code")["net_kg"]
    assert set(got["partner"]) == {0} and len(session.calls) == 3  # none for the known weight
    assert kg["1101"] == rows[(rows["hs_code"] == "1101") & (rows["partner"] > 0)]["net_kg"].sum()
    assert pd.isna(kg["1001"]) and kg["1509"] > 0


def test_a_cut_off_country_reply_does_not_turn_into_an_unknown_weight():
    rows = month(no_weight={199})
    totals = rows[rows["partner"] == 0]
    with pytest.raises(RuntimeError, match="do not add up"):
        comtrade.fill_world_weights(totals, Session(rows[rows["partner"] < 100]))


def test_a_year_keeps_the_world_the_ten_largest_and_the_others():
    rows = month(date="2024", no_weight={50})
    got = comtrade.fetch_yearly(("1101",), "M,X", "2024", Session(rows))
    assert set(got["date"]) == {"2024"} and list(got["partner"]) == [0, *range(1, 11), 9001, 9002]
    assert got["usd"][1:].sum() == got["usd"][0]
    assert comtrade.fetch_yearly(("1101",), "M,X", "2023", Session(rows)).empty


@pytest.fixture
def two_crops():
    return [replace(fetch_specs()["wheat"], slug="cumin", comtrade=("1101",), flows="X", detail="totals"),
            replace(fetch_specs()["wheat"], slug="fig", comtrade=("1001",), detail="totals")]


def yearly(code, **kwargs):
    return pd.concat([month(date=str(y), code=code, **kwargs) for y in (2005, dt.date.today().year - 2)])


def test_one_reply_is_split_by_crop_and_one_failure_does_not_lose_the_other(script, two_crops, monkeypatch, capsys):
    rows = pd.concat([month(no_weight={199}), month(flow="M"), month(code="1001"), yearly("1101"), yearly("1001")])
    session = Session(rows, fail={"1101"})  # cumin needs its countries for the weight; that request fails
    monkeypatch.setattr(script, "SESSION", session)
    assert script.fetch_trade_totals(two_crops, None) == ["comtrade/cumin"]
    assert "comtrade/cumin: FAILED" in capsys.readouterr().out
    assert store.read("comtrade", "cumin").empty  # not stored without its weight, so it is asked again
    assert set(store.read("comtrade", "fig")["hs_code"]) == {"1001"}
    assert len(store.read("trade_yearly", "fig")) == 2 * 12
    session.fail = set()
    session.calls.clear()
    assert script.fetch_trade_totals(two_crops, None) == []
    cumin = store.read("comtrade", "cumin")
    assert cumin[["flow", "hs_code", "partner"]].values.tolist() == [["X", "1101", 0]] and cumin["net_kg"][0] > 0
    assert sum("partnerCode" in c for c in session.calls) == 1  # one month, one request for both
    assert not [c for c in session.calls if c["cmdCode"] == "1001" and c["period"] == "2005"]  # stored already


def test_a_refusal_stops_the_totals_and_names_every_crop(script, two_crops, monkeypatch):
    monkeypatch.setattr(comtrade, "months_to_fetch", lambda *a, **k: ["2025-01", "2025-02"])
    session = Session(month())
    session.get = lambda *a, **k: session.calls.append(1) or (_ for _ in ()).throw(RuntimeError("quota"))
    monkeypatch.setattr(script, "SESSION", session)
    assert script.fetch_trade_totals(two_crops, None) == ["comtrade/cumin", "comtrade/fig"]
    assert len(session.calls) == 1


def months_asked(session):
    return [c["period"] for c in session.calls if len(c["period"]) == 6]


def test_new_months_are_asked_before_old_holes(script, two_crops, monkeypatch):
    monkeypatch.setattr(comtrade, "months_to_fetch", lambda *a, **k: ["2025-02", "2025-01", "2006-03"])
    session = Session(pd.concat([month(date=d, code=c) for d in ("2025-01", "2025-02", "2006-03") for c in ("1101", "1001")]))
    monkeypatch.setattr(script, "SESSION", session)
    script.fetch_trade_totals(two_crops, None)
    assert months_asked(session) == ["202502", "202501", "200603"]


def test_an_old_month_without_trade_is_asked_twice_and_then_left_alone(script, two_crops, monkeypatch):
    monkeypatch.setattr(comtrade, "months_to_fetch", MONTHS_TO_FETCH)
    last = str(pd.Period(dt.date.today(), "M"))
    crops = [replace(c, trade_start="2024-01") for c in two_crops]
    dates = [str(m) for m in pd.period_range("2024-01", last, freq="M") if str(m) not in ("2024-02", last)]
    rows = pd.concat([month(date=d, code=c) for d in dates for c in ("1101", "1001")]
                     + [month(date="2024-02", code="1001")])  # no cumin in that month
    session = Session(rows)
    monkeypatch.setattr(script, "SESSION", session)
    script.fetch_trade_totals(crops, None)
    assert comtrade.empty_months("cumin", store.STORE) == set()  # one empty reply could be a slip
    session.calls.clear()
    script.fetch_trade_totals(crops, None)
    assert "202402" in months_asked(session)
    assert comtrade.empty_months("cumin", store.STORE) == {"2024-02"}  # not the newest month: it may still come
    assert comtrade.empty_months("fig", store.STORE) == set()
    session.calls.clear()
    script.fetch_trade_totals(crops, None)
    assert "202402" not in months_asked(session)
    assert last.replace("-", "") in months_asked(session)


def test_last_year_is_asked_only_after_its_december_is_out(script, two_crops, monkeypatch):
    year = str(dt.date.today().year - 1)
    monkeypatch.setattr(comtrade, "months_to_fetch", lambda *a, **k: [f"{year}-11"])
    rows = pd.concat([month(date=d, code=c) for d in (f"{year}-11", f"{year}-12", year) for c in ("1101", "1001")])
    session = Session(rows)
    monkeypatch.setattr(script, "SESSION", session)
    script.fetch_trade_totals(two_crops, None)
    assert year not in [c["period"] for c in session.calls]
    monkeypatch.setattr(comtrade, "months_to_fetch", lambda *a, **k: [f"{year}-12"])
    script.fetch_trade_totals(two_crops, None)
    assert [c["cmdCode"] for c in session.calls if c["period"] == year] == ["1101", "1001"]


# --- the committed store -------------------------------------------------------------------------

def test_the_committed_trade_rows_stay_within_the_un_limit():
    files = [f for source in ("comtrade", "trade_yearly") for f in (store.STORE / source).glob("*/[0-9]*.csv")]
    assert sum(len(pd.read_csv(f, usecols=["date"])) for f in files) <= ROW_LIMIT


@pytest.mark.parametrize("slug", LIVE)
def test_every_stored_month_is_trimmed_and_adds_up_to_the_world(slug):
    rows = store.read("comtrade", slug)
    kept = comtrade.kept_partners(slug)
    assert set(map(tuple, rows.loc[~rows["partner"].isin([0, 9001, 9002]), ["flow", "hs_code", "partner"]].values)) \
        <= set(map(tuple, kept[["flow", "hs_code", "partner"]].values))
    parts = rows[rows["partner"] != 0].groupby(comtrade.GROUP)["usd"].sum()
    assert (parts == rows[rows["partner"] == 0].set_index(comtrade.GROUP)["usd"].sort_index()).all()
    unweighed = rows[rows["partner"] == 9002]
    assert unweighed["net_kg"].isna().all()


def test_december_2021_hazelnut_keeps_its_world_weight():
    """The UN sent no weight for it; the countries, now partly grouped, still give the same one."""
    rows = comtrade.with_world_weights(comtrade.read_corrected("hazelnut"))
    month = rows[(rows["date"] == "2021-12") & (rows["hs_code"] == "080222") & (rows["partner"] == 0)]
    assert month["net_kg"].tolist() == [30298098.0]
