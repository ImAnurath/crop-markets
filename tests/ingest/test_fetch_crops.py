"""The weekly fetch: broken replies are reported and never wipe what is stored."""

import datetime as dt
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from hazelnut.crops import WorldSeries, fetch_specs

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fetch_crops.py"
WHEAT = fetch_specs()["wheat"]
NAMES = pd.DataFrame({"partner": range(20), "name": ["World"] + [f"P{i}" for i in range(1, 20)]})


def trade(month, usd=1.0):
    return pd.DataFrame({"date": month, "flow": "X", "hs_code": "110100", "partner": range(5), "net_kg": usd,
                         "usd": [4 * usd, usd, usd, usd, usd]})


@pytest.fixture
def script(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("fetch_crops", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    upsert, read = mod.store.upsert, mod.store.read
    monkeypatch.setattr(mod.store, "STORE", tmp_path)
    monkeypatch.setattr(mod.store, "upsert", lambda *a, **k: upsert(*a, root=tmp_path, **k))
    monkeypatch.setattr(mod.store, "read", lambda *a: read(*a, root=tmp_path))
    monkeypatch.setattr(mod.comtrade, "fetch_partners", lambda session: NAMES)
    (tmp_path / "comtrade").mkdir()
    pd.DataFrame({"crop": "wheat", "flow": "X", "hs_code": "110100", "partner": range(1, 5)}).to_csv(
        tmp_path / "comtrade" / "kept_partners.csv", index=False)
    return mod


def months(script, monkeypatch, replies):
    monkeypatch.setattr(script.comtrade, "months_to_fetch", lambda *a, **k: list(replies))

    def fetch_month(spec, flows, month, session):
        if isinstance(replies[month], Exception):
            raise replies[month]
        return replies[month]
    monkeypatch.setattr(script.comtrade, "fetch_month", fetch_month)


def test_an_empty_trade_reply_for_a_stored_month_warns(script, monkeypatch, tmp_path, capsys):
    months(script, monkeypatch, {"2025-01": trade("2025-01")})
    script.fetch_comtrade(WHEAT, None)
    months(script, monkeypatch, {"2025-01": trade("2025-01").iloc[:0]})
    script.fetch_comtrade(WHEAT, None)
    out = capsys.readouterr().out
    assert "\nwarning: comtrade/wheat" in out and "2025-01" in out
    assert len(script.store.read("comtrade", "wheat")) == 5


def test_warnings_from_earlier_months_survive_a_later_failure(script, monkeypatch, capsys):
    months(script, monkeypatch, {"2025-01": trade("2025-01")})
    script.fetch_comtrade(WHEAT, None)
    months(script, monkeypatch, {"2025-01": trade("2025-01").iloc[:1], "2025-02": RuntimeError("quota")})
    with pytest.raises(RuntimeError, match="quota"):
        script.fetch_comtrade(WHEAT, None)
    assert "warning: comtrade/wheat" in capsys.readouterr().out


@pytest.mark.parametrize("broken", [NAMES.iloc[:0], NAMES.iloc[1:], NAMES.iloc[:10]])
def test_a_broken_partner_list_does_not_replace_the_stored_one(script, monkeypatch, tmp_path, capsys, broken):
    months(script, monkeypatch, {"2025-01": trade("2025-01")})
    script.fetch_comtrade(WHEAT, None)
    before = (tmp_path / "comtrade" / "partners.csv").read_bytes()
    monkeypatch.setattr(script.comtrade, "fetch_partners", lambda session: broken)
    script.fetch_comtrade(WHEAT, None)
    assert (tmp_path / "comtrade" / "partners.csv").read_bytes() == before
    assert "warning: comtrade: the partner list" in capsys.readouterr().out


def test_an_exchange_code_with_no_rows_warns(script, monkeypatch, capsys):
    day = f"{dt.date.today().year}-01-02"
    row = {"date": day, "exchange": "KONYA", "price_avg": 10.0, "quantity_kg": 5.0, "n": 1}
    both = pd.DataFrame([row | {"product": "bread", "code": "808"}, row | {"product": "durum", "code": "821"}])
    for reply in (both, both.iloc[:1]):
        monkeypatch.setattr(script.tobb, "fetch", lambda *a, reply=reply: reply)
        script.fetch_tobb(WHEAT, None)
    assert "durum" in capsys.readouterr().out and len(script.store.read("tobb", "wheat")) == 2


def market(*days, name="DOMATES SERA", price=10.0):
    return pd.DataFrame({"date": days, "name": name, "unit": "KG", "low": price, "high": price})


@pytest.fixture
def tomato(script, monkeypatch):
    """The İzmir fetch on 26 December 2026, with 1 to 4 December already stored."""
    class Today(dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 26)
    monkeypatch.setattr(script.dt, "date", Today)
    crop = script.CropSpec(slug="tomato", izmir={"tomato": ["DOMATES SERA"]})
    script.store.upsert("izmir", "tomato", script.izmir.pick(
        market(*(f"2026-12-0{d}" for d in range(1, 5))), crop.izmir), script.izmir.KEYS)
    return crop


def test_three_weeks_of_market_days_do_not_drop_the_start_of_the_month(script, monkeypatch, tomato, capsys):
    monkeypatch.setattr(script.izmir, "fetch_days",
                        lambda days, session: market("2026-12-04", "2026-12-07", "2026-12-08", price=20.0))
    script.fetch_izmir(tomato, None)
    stored = script.store.read("izmir", "tomato")
    assert stored["date"].str[-2:].tolist() == ["01", "02", "03", "04", "07", "08"]
    assert stored["low"].tolist() == [10.0] * 3 + [20.0] * 3 and "warning" not in capsys.readouterr().out


def other(script, last="2026-12-04"):
    """A second crop, with prices up to `last`."""
    crop = script.CropSpec(slug="made-up", izmir={"tomato": ["DOMATES SERA"]})
    script.store.upsert("izmir", "made-up", script.izmir.pick(market(last), crop.izmir), script.izmir.KEYS)
    return crop


def test_the_crops_of_one_run_share_the_market_days(script, monkeypatch, tomato):
    calls = []

    def fetch_days(days, session):
        calls.append(days)
        return market(*(str(d) for d in days))
    monkeypatch.setattr(script.izmir, "fetch_days", fetch_days)
    script.fetch_izmir(tomato, None)
    assert len(calls) == 1 and (calls[0][0], len(calls[0])) == (script.dt.date(2026, 12, 4), 23)
    script.fetch_izmir(other(script, "2026-11-30"), None)
    assert [str(d) for d in calls[1]] == ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
    assert len(script.store.read("izmir", "made-up")) == 27


def test_a_dead_market_server_is_tried_once_a_run(script, monkeypatch, tomato):
    calls = []

    def fetch_days(days, session):
        calls.append(days)
        raise ConnectionError("down")
    monkeypatch.setattr(script.izmir, "fetch_days", fetch_days)
    monkeypatch.setattr(script.izmir, "year_files", lambda session: calls.append(session))
    for since in (None, None, dt.date(2005, 1, 1)):
        with pytest.raises(ConnectionError, match="down"):
            script.fetch_izmir(tomato, since)
    assert len(calls) == 1


def test_a_gap_too_long_to_fill_is_reported(script, monkeypatch, capsys, tomato):
    crop = other(script, "2026-05-01")
    asked = []
    monkeypatch.setattr(script.izmir, "fetch_days", lambda days, session: asked.extend(days) or market("2026-12-07"))
    script.fetch_izmir(crop, None)
    out = capsys.readouterr().out
    assert str(asked[0]) == "2026-08-28" and "\nwarning: izmir/made-up: " in "\n" + out
    assert "2026-05-01" in out and "--since" in out


def test_a_crop_without_stored_prices_needs_a_first_load(script, tomato):
    with pytest.raises(RuntimeError, match="--since"):
        script.fetch_izmir(script.CropSpec(slug="made-up", izmir={"fig": ["INCIR"]}), None)


def series(name):
    return pd.DataFrame({"date": ["2026-11"], "series": name, "currency": "USD", "value": 1.0, "unit": "kg"})


def test_one_dead_world_source_does_not_stop_the_others(script, monkeypatch):
    def fetch_series(world, session, bank_book):
        (name, entry), = world.items()
        if entry.source == "imf":
            raise ConnectionError("down")
        return series(name)
    monkeypatch.setattr(script.world, "fetch_series", fetch_series)
    crop = script.CropSpec(slug="made-up", world={n: WorldSeries(s, "id") for n, s in
                                                  (("a", "fpma"), ("b", "imf"), ("c", "ec_olive"))})
    with pytest.raises(RuntimeError, match="imf.*down"):
        script.fetch_world(crop, None)
    assert script.store.read("world", "made-up")["series"].tolist() == ["a", "c"]


def test_the_world_bank_file_is_downloaded_once_a_run(script, monkeypatch):
    book = (Path(__file__).parent / "fixtures" / "worldbank_monthly.xlsx").read_bytes()
    calls = []
    monkeypatch.setattr(script.worldbank, "download", lambda session: calls.append(1) or book)
    for slug, name in (("made-up", "Maize"), ("made-up-2", "Rice, Thai 5%")):
        script.fetch_world(script.CropSpec(slug=slug, world={"x": WorldSeries("worldbank", name)}), None)
    assert len(calls) == 1 and script.store.read("world", "made-up-2")["value"].iloc[-1] == 0.512


def test_a_wrong_market_name_fails_loudly(script, monkeypatch, tomato):
    monkeypatch.setattr(script.izmir, "fetch_days", lambda days, session: market("2026-12-07"))
    wrong = script.CropSpec(slug="tomato", izmir={"tomato": ["DOMATES SERA", "DOMATEZ"]})
    with pytest.raises(ValueError, match="DOMATEZ"):
        script.fetch_izmir(wrong, None)


def test_a_first_load_keeps_the_years_before_a_failure(script, monkeypatch, tomato):
    def year(y, *args):
        if y == 2007:
            raise RuntimeError("down")
        return market(f"{y}-05-02")
    monkeypatch.setattr(script.izmir, "year_files", lambda session: {})
    monkeypatch.setattr(script.izmir, "fetch_year", year)
    with pytest.raises(RuntimeError, match="down"):
        script.fetch_izmir(tomato, dt.date(2005, 1, 1))
    assert script.store.read("izmir", "tomato")["date"].tolist()[:2] == ["2005-05-02", "2006-05-02"]


def test_crops_without_a_source_are_skipped(script, tomato):
    script.fetch_comtrade(tomato, None)
    script.fetch_world(tomato, None)
    script.fetch_izmir(WHEAT, None)


def test_a_renamed_market_name_prints_a_warning(script, monkeypatch, tomato, capsys):
    script.store.upsert("izmir", "tomato", script.izmir.pick(market("2025-12-10"), tomato.izmir), script.izmir.KEYS)
    monkeypatch.setattr(script.izmir, "fetch_days", lambda days, session: market("2026-12-07", name="DOMATES (DIGER)"))
    script.fetch_izmir(tomato, None)
    assert "\nwarning: izmir/tomato: DOMATES SERA is no longer listed" in "\n" + capsys.readouterr().out
