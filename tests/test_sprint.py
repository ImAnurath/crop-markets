from datetime import date

import pandas as pd
import pytest

from hazelnut.forecast.sprint import (
    LEDGER_COLUMNS,
    RUN_COLUMNS,
    SprintRefusal,
    append_run,
    check_can_run,
    ledger_targets,
    period_window,
    read_runs,
)

M = lambda s: pd.Period(s, "M")  # noqa: E731
D = date(2026, 12, 3)


def _ledger(**row) -> pd.DataFrame:
    return pd.DataFrame([{c: row.get(c, "") for c in LEDGER_COLUMNS}], columns=LEDGER_COLUMNS)


def _runs(*rows) -> pd.DataFrame:
    return pd.DataFrame([{c: r.get(c, "") for c in RUN_COLUMNS} for r in rows],
                        columns=RUN_COLUMNS)


def test_period_windows():
    assert period_window("selection") == (M("2005-01"), M("2014-12"), None)
    assert period_window("confirmation") == (M("2014-07"), M("2024-09"), M("2015-01"))


def test_ledger_targets():
    assert ledger_targets("t3") == ("t3_up", "t3_down")
    assert ledger_targets("t2") == ("t2",)


def test_baseline_needs_no_ledger_row():
    assert check_can_run(_ledger().iloc[0:0], _runs(), "t4", "selection", "naive_emp",
                         today=D, force=False) is False


def test_unregistered_method_is_refused():
    with pytest.raises(SprintRefusal, match="not in the experiment log"):
        check_can_run(_ledger(target="t1", method="other", registered_on="2026-12-01"),
                      _runs(), "t1", "selection", "combo", today=D, force=False)


def test_registered_after_today_is_refused():
    with pytest.raises(SprintRefusal, match="registered after"):
        check_can_run(_ledger(target="t1", method="combo", registered_on="2026-12-05"),
                      _runs(), "t1", "selection", "combo", today=D, force=False)


def test_t3_needs_both_directions_registered():
    with pytest.raises(SprintRefusal, match="not in the experiment log"):
        check_can_run(_ledger(target="t3_up", method="logit", registered_on="2026-12-01"),
                      _runs(), "t3", "selection", "logit", today=D, force=False)


@pytest.mark.parametrize("status,review,seen,error", [
    ("registered", "pass", "no", "not frozen"),
    ("frozen", "pending", "no", "leakage review"),
    ("frozen", "pass", "no", None),
    ("frozen", "pending", "yes", None),
])
def test_confirmation_needs_frozen_and_reviewed(status, review, seen, error):
    ledger = _ledger(target="t1", method="combo", registered_on="2026-12-01", status=status,
                     leakage_review=review, period_seen_before=seen)

    def call():
        return check_can_run(ledger, _runs(), "t1", "confirmation", "combo", today=D,
                             force=False)

    if error:
        with pytest.raises(SprintRefusal, match=error):
            call()
    else:
        assert call() is False


def test_confirmation_runs_once_unless_forced():
    ledger = _ledger(target="t1", method="combo", registered_on="2026-12-01", status="frozen",
                     leakage_review="pass", period_seen_before="no")
    runs = _runs(dict(run_on="2026-12-02", target="t1", period="confirmation", method="combo"))
    with pytest.raises(SprintRefusal, match="already scored"):
        check_can_run(ledger, runs, "t1", "confirmation", "combo", today=D, force=False)
    assert check_can_run(ledger, runs, "t1", "confirmation", "combo", today=D, force=True)


def test_baseline_confirmation_also_runs_once():
    runs = _runs(dict(run_on="2026-12-02", target="t1", period="confirmation", method="naive"))
    with pytest.raises(SprintRefusal, match="already scored"):
        check_can_run(_ledger().iloc[0:0], runs, "t1", "confirmation", "naive", today=D,
                      force=False)


def test_runs_round_trip(tmp_path):
    path = tmp_path / "runs.csv"
    append_run(path, run_on=D, target="t2", period="selection", method="naive", rows=357,
               forced=False, commit="abc")
    append_run(path, run_on=D, target="t2", period="confirmation", method="naive", rows=351,
               forced=True, commit="abc")
    runs = read_runs(path)
    assert list(runs.columns) == RUN_COLUMNS
    assert list(runs["forced"]) == ["False", "True"]
    assert list(runs["run_on"]) == ["2026-12-03", "2026-12-03"]


def _t3(up_status, down_status):
    rows = [{c: "" for c in LEDGER_COLUMNS} for _ in range(2)]
    for row, lt, status in zip(rows, ("t3_up", "t3_down"), (up_status, down_status)):
        row.update(target=lt, method="vol", registered_on="2026-12-01", status=status,
                   leakage_review="pass" if status == "frozen" else "pending",
                   period_seen_before="no")
    return pd.DataFrame(rows, columns=LEDGER_COLUMNS)


@pytest.mark.parametrize("up,down,error", [
    ("frozen", "rejected", None),  # one direction passed selection: its confirmation runs
    ("rejected", "frozen", None),
    ("frozen", "registered", "not frozen"),  # the other one is still undecided
    ("rejected", "rejected", "not frozen"),
])
def test_t3_confirmation_needs_one_frozen_direction_and_no_open_one(up, down, error):
    def call():
        return check_can_run(_t3(up, down), _runs(), "t3", "confirmation", "vol", today=D,
                             force=False)

    if error:
        with pytest.raises(SprintRefusal, match=error):
            call()
    else:
        assert call() is False
