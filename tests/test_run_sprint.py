import importlib.util
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from hazelnut.forecast.sprint import (
    LEDGER_COLUMNS,
    RUN_COLUMNS,
    SprintRefusal,
    ledger_path,
    read_runs,
    results_path,
    runs_path,
)

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "run_sprint.py"
D = date(2026, 12, 3)


@pytest.fixture(scope="module")
def sprint():
    spec = importlib.util.spec_from_file_location("run_sprint", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def data():
    idx = pd.period_range("1995-01", "2026-09", freq="M")
    rng = np.random.default_rng(0)
    price = pd.Series(np.exp(1 + np.cumsum(rng.normal(0, 0.04, len(idx)))), index=idx)
    return price, pd.DataFrame(index=idx)


@pytest.fixture
def reports(tmp_path):
    ledger_path(tmp_path).parent.mkdir(parents=True)
    pd.DataFrame(columns=LEDGER_COLUMNS).to_csv(ledger_path(tmp_path), index=False)
    pd.DataFrame(columns=RUN_COLUMNS).to_csv(runs_path(tmp_path), index=False)
    return tmp_path


def test_selection_run_stays_inside_selection(sprint, data, reports):
    [path] = sprint.run("t1", "selection", ["naive"], force=False, data=data,
                        reports=reports, today=D, commit="abc")
    r = pd.read_csv(path)
    assert r["target_month"].min() == "2005-02" and r["target_month"].max() == "2014-12"
    assert read_runs(runs_path(reports))[["target", "period", "method"]].values.tolist() == [
        ["t1", "selection", "naive"]]


def test_confirmation_run_scores_confirmation_months_only(sprint, data, reports):
    [path] = sprint.run("t4", "confirmation", ["naive_emp"], force=False, data=data,
                        reports=reports, today=D, commit="abc")
    r = pd.read_csv(path)
    assert r["target_month"].min() == "2015-01" and r["target_month"].max() == "2024-09"
    assert set(r["horizon"]) == {1, 3, 6}


def test_second_confirmation_is_refused_then_forced_and_logged(sprint, data, reports):
    sprint.run("t1", "confirmation", ["naive"], force=False, data=data, reports=reports,
               today=D, commit="abc")
    with pytest.raises(SprintRefusal, match="already scored"):
        sprint.run("t1", "confirmation", ["naive"], force=False, data=data, reports=reports,
                   today=D, commit="abc")
    sprint.run("t1", "confirmation", ["naive"], force=True, data=data, reports=reports,
               today=D, commit="abc")
    assert list(read_runs(runs_path(reports))["forced"]) == ["False", "True"]


def test_one_refused_method_stops_the_whole_run(sprint, data, reports):
    with pytest.raises(SprintRefusal):
        sprint.run("t1", "selection", ["naive", "sarima"], force=False, data=data,
                   reports=reports, today=D, commit="abc")
    assert not results_path("selection", "t1", "naive", reports).exists()


def test_main_reports_a_refusal(sprint, monkeypatch, capsys, data, reports):
    monkeypatch.setattr(sprint, "REPORTS", reports)
    monkeypatch.setattr(sprint, "load_dataset", lambda: data)
    assert sprint.main(["--target", "t1", "--period", "selection", "sarima"]) == 1
    assert "not in the experiment log" in capsys.readouterr().err


def test_t3_run_writes_both_probabilities(sprint, data, reports):
    [path] = sprint.run("t3", "selection", ["base_rate"], force=False, data=data,
                        reports=reports, today=D, commit="abc")
    r = pd.read_csv(path)
    assert {"p_up", "p_down", "up", "down"} <= set(r.columns)
    assert r[["p_up", "p_down"]].stack().between(0, 1).all()
    assert r["target_month"].max() == "2014-12"


def _registered(**row):
    values = {c: "" for c in LEDGER_COLUMNS}
    values.update(id="T1-01", registered_on="2026-12-01", target="t1", method="sarima",
                  status="frozen", period_seen_before="no", leakage_review="pass")
    values.update(row)
    return pd.DataFrame([values], columns=LEDGER_COLUMNS)


def test_only_the_committed_ledger_counts(sprint, data, reports):
    _registered().to_csv(ledger_path(reports), index=False)  # registered, but not committed
    committed = pd.DataFrame(columns=LEDGER_COLUMNS)
    with pytest.raises(SprintRefusal, match="not in the experiment log"):
        sprint.run("t1", "selection", ["sarima"], force=False, data=data, reports=reports,
                   today=D, commit="abc", ledger=committed)


def test_confirmation_refused_with_uncommitted_changes(sprint, data, reports):
    with pytest.raises(SprintRefusal, match="uncommitted"):
        sprint.run("t1", "confirmation", ["naive"], force=False, data=data, reports=reports,
                   today=D, commit="abc", dirty=["src/hazelnut/forecast/x.py"])
    assert not results_path("confirmation", "t1", "naive", reports).exists()


def test_selection_on_uncommitted_code_is_marked_dirty(sprint, data, reports):
    sprint.run("t1", "selection", ["naive"], force=False, data=data, reports=reports,
               today=D, commit="abc", dirty=["scripts/run_sprint.py"])
    assert list(read_runs(runs_path(reports))["commit"]) == ["abc-dirty"]


def test_committed_ledger_reads_head():
    from hazelnut.forecast.sprint import committed_ledger, read_ledger

    head = committed_ledger()
    assert list(head.columns) == LEDGER_COLUMNS
    assert len(head) >= 10 and head["id"].is_unique  # the ten lira rows are committed
    assert set(head["id"]) <= set(read_ledger(ledger_path())["id"])
