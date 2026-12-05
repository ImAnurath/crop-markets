"""Score every sprint result under the win rule and write the scores into the experiment log.

Reads reports/sprint/{selection,confirmation}/<target>/*.csv, fills the score columns of
reports/experiments/ledger.csv (skills per period and horizon, Holm-corrected one-sided
Diebold-Mariano p-values, skill without the best shock period) and sets each scored row's
status (see hazelnut.forecast.winrule): a registered candidate with no selection skill above 0
at a claim horizon is rejected ("failed selection"). Prints one table per ledger target.

Usage: python scripts/sprint_scores.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from hazelnut.forecast.sprint import (
    BASELINES,
    LEDGER_TARGETS,
    PERIODS,
    REPORTS,
    SCORE_COLUMNS,
    ledger_path,
    load_results,
    read_ledger,
    write_ledger,
)
from hazelnut.forecast.winrule import apply_verdicts, close_selection, evaluate


def _target(ledger_target: str) -> str:
    return "t3" if ledger_target.startswith("t3") else ledger_target


def score_all(reports: Path = REPORTS) -> pd.DataFrame:
    ledger = read_ledger(ledger_path(reports))
    for lt in LEDGER_TARGETS:
        target = _target(lt)
        sel, conf = (load_results(sorted((reports / "sprint" / p / target).glob("*.csv")))
                     for p in PERIODS)
        if sel.empty and conf.empty:
            continue
        scores = evaluate(sel, conf, lt, BASELINES[target])
        ledger = apply_verdicts(ledger, scores, lt)
    ledger = close_selection(ledger)  # registered rows that failed selection get no confirmation
    write_ledger(ledger, ledger_path(reports))
    return ledger


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ledger = score_all()
    pd.set_option("display.width", 200)
    shown = ["method", "status", *SCORE_COLUMNS, "period_seen_before", "leakage_review"]
    for lt in LEDGER_TARGETS:
        rows = ledger[ledger["target"] == lt]
        if rows.empty:
            continue
        table = rows[shown].rename(columns=lambda c: c.replace("selection_skill", "sel")
                                   .replace("confirmation_skill", "conf")
                                   .replace("skill_without_best_shock", "no_shock"))
        print(f"\n== {lt} (skill vs {BASELINES[_target(lt)]}) ==")
        print(table.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
