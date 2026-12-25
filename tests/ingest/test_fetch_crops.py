"""The weekly fetch: broken replies are reported and never wipe what is stored."""

import datetime as dt
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from hazelnut.crops import fetch_specs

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
