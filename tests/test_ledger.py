"""Checks on the committed experiment log, run log and sprint results (reports/)."""

from datetime import date

from hazelnut.forecast.sprint import (
    BASELINES,
    LEDGER_COLUMNS,
    LEDGER_TARGETS,
    REPORTS,
    REVIEWS,
    STATUSES,
    ledger_path,
    ledger_targets,
    read_ledger,
    read_runs,
    runs_path,
)


def test_ledger_columns_and_values():
    ledger = read_ledger(ledger_path(REPORTS))
    assert list(ledger.columns) == LEDGER_COLUMNS
    assert ledger["id"].is_unique
    assert ledger["target"].isin(LEDGER_TARGETS).all()
    assert ledger["status"].isin(STATUSES).all()
    assert ledger["period_seen_before"].isin(["yes", "no"]).all()
    assert ledger["leakage_review"].isin(REVIEWS).all()
    for day in ledger["registered_on"]:
        date.fromisoformat(day)


def test_every_results_file_has_a_run_and_a_ledger_row_registered_first():
    ledger = read_ledger(ledger_path(REPORTS))
    runs = read_runs(runs_path(REPORTS))
    for path in sorted((REPORTS / "sprint").glob("*/*/*.csv")):
        period, target, method = path.parts[-3], path.parts[-2], path.stem
        mine = runs[(runs["target"] == target) & (runs["method"] == method)]
        assert ((mine["period"] == period).any()), f"no run logged for {path}"
        if method == BASELINES[target]:
            continue
        first_run = min(mine["run_on"])
        for ledger_target in ledger_targets(target):
            rows = ledger[(ledger["target"] == ledger_target) & (ledger["method"] == method)]
            assert len(rows) == 1, f"{ledger_target}/{method}: {len(rows)} ledger rows"
            assert rows["registered_on"].iloc[0] <= first_run, f"{ledger_target}/{method}"


def test_confirmation_ran_once_per_method_unless_forced():
    runs = read_runs(runs_path(REPORTS))
    conf = runs[runs["period"] == "confirmation"]
    for (target, method), g in conf.groupby(["target", "method"], sort=False):
        assert list(g["forced"]) == ["False"] + ["True"] * (len(g) - 1), (target, method)


# --- register (Wave 2) ---

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from hazelnut.forecast.sprint import register  # noqa: E402

DAY = date(2026, 12, 5)


def _empty():
    return pd.DataFrame(columns=LEDGER_COLUMNS)


def test_register_adds_a_pending_row():
    out = register(_empty(), id="T1-01", target="t1", method="combo_mean", hypothesis="h",
                   source="s", seen_before=True, today=DAY)
    assert len(out) == 1
    row = out.iloc[0]
    assert (row["id"], row["target"], row["method"]) == ("T1-01", "t1", "combo_mean")
    assert row["status"] == "registered"
    assert row["leakage_review"] == "pending"
    assert row["period_seen_before"] == "yes"
    assert row["registered_on"] == "2026-12-05"
    assert list(out.columns) == LEDGER_COLUMNS


def test_register_t3_adds_up_and_down_rows():
    out = register(_empty(), id="01", target="t3", method="logistic", hypothesis="h",
                   source="s", seen_before=False, today=DAY)
    assert list(out["id"]) == ["T3U-01", "T3D-01"]
    assert list(out["target"]) == ["t3_up", "t3_down"]
    assert set(out["period_seen_before"]) == {"no"}


def test_register_refuses_duplicates():
    one = register(_empty(), id="T1-01", target="t1", method="a", hypothesis="h", source="s",
                   seen_before=False, today=DAY)
    with pytest.raises(ValueError):
        register(one, id="T1-01", target="t1", method="b", hypothesis="h", source="s",
                 seen_before=False, today=DAY)
    with pytest.raises(ValueError):
        register(one, id="T1-02", target="t1", method="a", hypothesis="h", source="s",
                 seen_before=False, today=DAY)


def test_register_refuses_unknown_target():
    with pytest.raises(ValueError):
        register(_empty(), id="T5-01", target="t5", method="a", hypothesis="h", source="s",
                 seen_before=False, today=DAY)
