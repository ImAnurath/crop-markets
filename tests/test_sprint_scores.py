import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

from hazelnut.forecast.sprint import (
    LEDGER_COLUMNS,
    ledger_path,
    read_ledger,
    results_path,
    save_results,
    write_ledger,
)

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sprint_scores.py"


def _load():
    spec = importlib.util.spec_from_file_location("sprint_scores", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _t1(method, errors, start):
    rows = []
    for h in (1, 3, 6):
        months = pd.period_range(start, periods=len(errors), freq="M")
        for m, e in zip(months, errors):
            rows.append((method, m - h, h, m, 5.0 + e, 5.0, False))
    return pd.DataFrame(rows, columns=["method", "origin", "horizon", "target_month",
                                       "forecast", "actual", "fallback"])


def test_score_all_fills_the_ledger(tmp_path):
    rng = np.random.default_rng(2)
    for period, start in (("selection", "2010-01"), ("confirmation", "2015-01")):
        save_results(_t1("naive", 0.5 + rng.normal(0, 0.05, 48), start),
                     results_path(period, "t1", "naive", tmp_path))
        save_results(_t1("a", 0.3 + rng.normal(0, 0.05, 48), start),
                     results_path(period, "t1", "a", tmp_path))
    row = {c: "" for c in LEDGER_COLUMNS}
    row.update(id="T1-01", registered_on="2026-12-01", target="t1", method="a",
               status="frozen", period_seen_before="no", leakage_review="pass")
    write_ledger(pd.DataFrame([row], columns=LEDGER_COLUMNS), ledger_path(tmp_path))

    _load().score_all(tmp_path)
    out = read_ledger(ledger_path(tmp_path)).iloc[0]
    assert float(out["confirmation_skill_h3"]) > 0.3
    assert float(out["p_holm_h3"]) < 0.05
    assert out["status"] == "confirmed"


def test_score_all_rejects_a_registered_selection_failure(tmp_path):
    rng = np.random.default_rng(3)
    save_results(_t1("naive", 0.3 + rng.normal(0, 0.05, 48), "2010-01"),
                 results_path("selection", "t1", "naive", tmp_path))
    save_results(_t1("worse", 0.5 + rng.normal(0, 0.05, 48), "2010-01"),
                 results_path("selection", "t1", "worse", tmp_path))
    row = {c: "" for c in LEDGER_COLUMNS}
    row.update(id="T1-01", registered_on="2026-12-01", target="t1", method="worse",
               status="registered", period_seen_before="no", leakage_review="pending")
    write_ledger(pd.DataFrame([row], columns=LEDGER_COLUMNS), ledger_path(tmp_path))
    _load().score_all(tmp_path)
    out = read_ledger(ledger_path(tmp_path)).iloc[0]
    assert out["status"] == "rejected" and out["notes"] == "failed selection"
