"""The weekly fetch: broken replies are reported and never wipe what is stored."""

import datetime as dt
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from hazelnut.ingest.specs import SPECS

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fetch_crops.py"
WHEAT = SPECS["wheat"]
NAMES = pd.DataFrame({"partner": range(20), "name": ["World"] + [f"P{i}" for i in range(1, 20)]})


def trade(month, usd=1.0):
    return pd.DataFrame({"date": month, "flow": "X", "hs_code": "110100", "partner": range(5), "usd": usd})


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
    crop = script.CropSpec(slug="tomato", tobb={}, comtrade=(), fpma={}, weather={},
                           izmir={"tomato": ["DOMATES SERA"]})
    script.store.upsert("izmir", "tomato", script.izmir.pick(
        market(*(f"2026-12-0{d}" for d in range(1, 5))), crop.izmir), script.izmir.KEYS)
    return crop


def test_three_weeks_of_market_days_do_not_drop_the_start_of_the_month(script, monkeypatch, tomato, capsys):
    monkeypatch.setattr(script.izmir, "fetch_days", lambda days, session: market("2026-12-07", "2026-12-08", price=20.0))
    script.fetch_izmir(tomato, None)
    stored = script.store.read("izmir", "tomato")
    assert stored["date"].str[-2:].tolist() == ["01", "02", "03", "04", "07", "08"]
    assert stored["low"].tolist() == [10.0] * 4 + [20.0] * 2 and "warning" not in capsys.readouterr().out


def test_the_crops_of_one_run_share_the_market_days(script, monkeypatch, tomato):
    calls = []
    monkeypatch.setattr(script.izmir, "fetch_days", lambda days, session: calls.append(days) or market("2026-12-07"))
    script.fetch_izmir(tomato, None)
    script.fetch_izmir(tomato, None)
    assert len(calls) == 1 and len(calls[0]) == 22


def test_a_wrong_market_name_fails_loudly(script, monkeypatch, tomato):
    monkeypatch.setattr(script.izmir, "fetch_days", lambda days, session: market("2026-12-07"))
    wrong = script.CropSpec(slug="tomato", tobb={}, comtrade=(), fpma={}, weather={},
                            izmir={"tomato": ["DOMATES SERA", "DOMATEZ"]})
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
