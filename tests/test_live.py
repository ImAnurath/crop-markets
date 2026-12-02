import subprocess
from datetime import date

import numpy as np
import pandas as pd
import pytest

from hazelnut.forecast.live import (
    FORECAST_COLUMNS,
    FORECASTS,
    SCORE_COLUMNS,
    append_forecasts,
    forecast_rows,
    live_origin,
    log_month,
    missing_methods,
    score_live,
)
from hazelnut.forecast.sprint import ROOT

M = lambda s: pd.Period(s, "M")  # noqa: E731


def _prices(start, end, seed=0):
    idx = pd.period_range(start, end, freq="M")
    rng = np.random.default_rng(seed)
    return pd.Series(np.exp(1 + np.cumsum(rng.normal(0, 0.04, len(idx)))), index=idx)


def _data(end):
    usd = _prices("1995-01", end)
    idx = usd.index
    fx = pd.Series(np.exp(np.linspace(0, 3.5, len(idx))), index=idx)
    lira_inputs = pd.DataFrame({"usd_try": fx, "usd_try_eom": fx * 1.01,
                                "cpi": np.exp(np.linspace(0, 4, len(idx)))}, index=idx)
    return (usd, pd.DataFrame(index=idx)), (usd * fx, lira_inputs)


def _row(**values):
    return {c: values.get(c, "") for c in FORECAST_COLUMNS}


def _empty_log(tmp_path):
    path = tmp_path / "forecasts.csv"
    path.write_text(",".join(FORECAST_COLUMNS) + "\n", encoding="utf-8")
    return path


def test_origin_is_last_month_once_published():
    assert live_origin(_prices("1995-01", "2026-11"), date(2026, 12, 2)) == M("2026-11")


def test_no_origin_while_last_month_is_unpublished():
    assert live_origin(_prices("1995-01", "2026-10"), date(2026, 12, 2)) is None


def test_partial_current_month_is_ignored():
    assert live_origin(_prices("1995-01", "2026-12"), date(2026, 12, 20)) == M("2026-11")


def test_missing_price_in_the_last_month_means_no_origin():
    prices = _prices("1995-01", "2026-11")
    prices[M("2026-11")] = np.nan
    assert live_origin(prices, date(2026, 12, 2)) is None


def test_append_keeps_committed_text_and_line_endings(tmp_path):
    path = tmp_path / "f.csv"
    head = ",".join(FORECAST_COLUMNS)
    old = _row(origin="2026-10", target="t1", method="naive", horizon="1", point="4.20")
    path.write_bytes((head + "\r\n" + ",".join(old[c] for c in FORECAST_COLUMNS) + "\r\n")
                     .encode())
    before = path.read_bytes()
    new = _row(origin="2026-11", target="t1", method="naive", horizon="1", point="4.3")
    assert append_forecasts(path, [old, new]) == 1
    after = path.read_bytes()
    assert after.startswith(before) and len(after) > len(before)
    assert b"\n" not in after.replace(b"\r\n", b"")


def test_second_run_in_the_same_month_adds_nothing(tmp_path):
    usd, lira = _data(end="2026-11")
    path = _empty_log(tmp_path)
    assert log_month(usd, lira, date(2026, 12, 2), path, "rule@x") == 18
    assert log_month(usd, lira, date(2026, 12, 9), path, "rule@x") == 0
    log = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert set(log["origin"]) == {"2026-11"} and set(log["logged_on"]) == {"2026-12-02"}


def test_nothing_logged_while_waiting_for_prices(tmp_path):
    usd, lira = _data(end="2026-10")
    path = _empty_log(tmp_path)
    assert log_month(usd, lira, date(2026, 12, 2), path, "rule@x") == 0


def test_methods_without_a_forecast_are_named(tmp_path):
    usd, (lira, lira_in) = _data(end="2026-11")
    lira_in = lira_in.assign(cpi=lira_in["cpi"].where(lira_in.index <= M("2025-12")))
    path = _empty_log(tmp_path)
    assert log_month(usd, (lira, lira_in), date(2026, 12, 2), path, "rule@x") == 15
    log = pd.read_csv(path, dtype=str, keep_default_na=False)
    assert missing_methods(log, M("2026-11"), M("2026-11")) == ["t2/composed_fx_infl"]
    assert missing_methods(log, None, M("2026-11")) == ["t2/composed_fx_infl"]


def test_rows_per_target():
    (usd, usd_in), (lira, lira_in) = _data(end="2026-11")
    origin, day = M("2026-11"), date(2026, 12, 2)

    t1 = forecast_rows("t1", "naive", usd, usd_in, origin, day, "rule@x")
    assert [r["horizon"] for r in t1] == ["1", "3", "6"]
    assert {r["target_month"] for r in t1} == {"2026-12", "2027-02", "2027-05"}
    assert all(float(r["point"]) == pytest.approx(usd.iloc[-1], rel=1e-5) for r in t1)
    assert all(r["p_up"] == "" and r["q50"] == "" for r in t1)

    t2 = forecast_rows("t2", "composed_fx_drift_36", lira, lira_in, origin, day, "rule@x")
    assert len(t2) == 3 and all(float(r["point"]) > 0 for r in t2)

    t3 = forecast_rows("t3", "base_rate", usd, usd_in, origin, day, "rule@x")
    assert all(0 <= float(r["p_up"]) <= 1 and 0 <= float(r["p_down"]) <= 1 for r in t3)
    assert all(r["point"] == "" for r in t3)

    t4 = forecast_rows("t4", "naive_emp", usd, usd_in, origin, day, "rule@x")
    for r in t4:
        q = [float(r[c]) for c in ("q05", "q10", "q50", "q90", "q95")]
        assert q == sorted(q)
    assert {r["model_version"] for r in t1 + t2 + t3 + t4} == {"rule@x"}


def test_scores_only_known_actuals():
    (usd, usd_in), (lira, _) = _data(end="2026-11")
    log = pd.DataFrame(forecast_rows("t1", "naive", usd.loc[:"2026-10"], usd_in,
                                     M("2026-10"), date(2026, 11, 3), "rule@x"))
    scores = score_live(log, usd, lira)
    assert list(scores.columns) == SCORE_COLUMNS
    assert scores["horizon"].tolist() == [1]
    expected = abs(float(log["point"].iloc[0]) - usd[M("2026-11")])
    assert scores["loss"].iloc[0] == pytest.approx(expected, rel=1e-5)


def test_scores_split_big_moves_into_up_and_down():
    (usd, usd_in), (lira, _) = _data(end="2026-11")
    log = pd.DataFrame(forecast_rows("t3", "base_rate", usd.loc[:"2026-08"], usd_in,
                                     M("2026-08"), date(2026, 9, 3), "rule@x"))
    scores = score_live(log, usd, lira)
    assert sorted(set(scores["target"])) == ["t3_down", "t3_up"]
    assert sorted(scores["horizon"].unique().tolist()) == [1, 3]


def _git_show(spec):
    try:
        out = subprocess.run(["git", "show", spec], cwd=ROOT, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip(f"{spec} is not in git")
    return out.stdout.decode("utf-8")


def test_committed_live_rows_are_unchanged():
    committed = _git_show("HEAD:data/live/forecasts.csv").splitlines()
    current = FORECASTS.read_text(encoding="utf-8").splitlines()
    assert current[: len(committed)] == committed


def _script(monkeypatch, tmp_path, usd, lira):
    import importlib.util

    spec = importlib.util.spec_from_file_location("live_forecasts",
                                                  ROOT / "scripts" / "live_forecasts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "FORECASTS", _empty_log(tmp_path))
    monkeypatch.setattr(module, "SCORES", tmp_path / "scores.csv")
    monkeypatch.setattr(module, "load_dataset", lambda strict=True: usd)
    monkeypatch.setattr(module, "load_dataset_try", lambda strict=True: lira)
    monkeypatch.setattr(module, "git_commit", lambda: "abc")
    return module


def test_script_logs_and_scores(monkeypatch, tmp_path, capsys):
    usd, lira = _data(end="2026-11")
    script = _script(monkeypatch, tmp_path, usd, lira)
    assert script.main(today=date(2026, 12, 2)) == 0
    log = pd.read_csv(tmp_path / "forecasts.csv", dtype=str, keep_default_na=False)
    assert len(log) == 18 and set(log["model_version"]) == {"rule@abc"}
    assert list(pd.read_csv(tmp_path / "scores.csv").columns) == SCORE_COLUMNS
    assert "added 18 rows for origin 2026-11" in capsys.readouterr().out


def test_script_returns_1_on_error(monkeypatch, tmp_path, capsys):
    usd, lira = _data(end="2026-11")
    script = _script(monkeypatch, tmp_path, usd, lira)
    monkeypatch.setattr(script, "load_dataset",
                        lambda strict=True: (_ for _ in ()).throw(OSError("no data")))
    assert script.main(today=date(2026, 12, 2)) == 1
    assert "no data" in capsys.readouterr().err


def _edits_to_committed_rows(versions):
    """Indexes i where version i+1 does not start with every line of version i."""
    out = []
    for i, (older, newer) in enumerate(zip(versions, versions[1:])):
        old, new = older.splitlines(), newer.splitlines()
        if new[: len(old)] != old:
            out.append(i)
    return out


def test_history_check_spots_an_edited_row():
    head = "origin,target\n"
    assert _edits_to_committed_rows([head, head + "a,t1\n", head + "a,t1\nb,t1\n"]) == []
    assert _edits_to_committed_rows([head + "a,t1\n", head + "A,t1\nb,t1\n"]) == [0]
    assert _edits_to_committed_rows([head + "a,t1\nb,t1\n", head + "a,t1\n"]) == [0]


def test_every_committed_version_of_the_live_log_only_appends():
    shas = _git_show_log()
    if len(shas) < 2:
        pytest.skip("fewer than two committed versions (or a shallow clone)")
    versions = [_git_show(f"{sha}:data/live/forecasts.csv") for sha in reversed(shas)]
    assert _edits_to_committed_rows(versions) == []


def _git_show_log():
    try:
        out = subprocess.run(["git", "log", "--format=%H", "--", "data/live/forecasts.csv"],
                             cwd=ROOT, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return []
    return out.stdout.decode("utf-8").split()


def test_append_refuses_a_log_whose_columns_differ(tmp_path):
    path = tmp_path / "f.csv"
    path.write_text("origin,target,method,horizon\n", encoding="utf-8")
    with pytest.raises(ValueError, match="columns"):
        append_forecasts(path, [_row(origin="2026-11", target="t1", method="naive",
                                     horizon="1", point="4.3")])
    assert path.read_text(encoding="utf-8") == "origin,target,method,horizon\n"
