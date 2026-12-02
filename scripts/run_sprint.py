"""Run forecast-sprint candidates on a fixed period and log the run.

Only this script writes reports/sprint/<period>/<target>/<method>.csv. Every run is appended to
reports/experiments/runs.csv. Before anything runs, every method named is checked against the
experiment log (reports/experiments/ledger.csv) as of the last commit: it must be registered,
and committed, first, and the
confirmation period is scored once per method, after the candidate is frozen (and, for a method
new in the sprint, after its leakage review passed), with no uncommitted changes to code,
the ledger or results, so a forced re-run (--force, logged) never loses the first result from
git history. A selection run on uncommitted code is logged with a "-dirty" commit.

Targets: t1 USD price, t2 lira price, t3 big moves (+-10%), t4 price range.
Periods: selection (target months 2005-02..2014-12), confirmation (2015-01..2024-09).
Scores: scripts/sprint_scores.py.

Usage:
    python scripts/run_sprint.py --target t2 --period selection naive composed_fx_drift_36
    python scripts/run_sprint.py --target t4 --period confirmation naive_emp
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from hazelnut.forecast.backtest import run_backtest
from hazelnut.forecast.dataset import load_dataset, load_dataset_try
from hazelnut.forecast.intervals import run_quantile_backtest
from hazelnut.forecast.methods import MOVE_REGISTRY, QUANTILE_REGISTRY, REGISTRY, TRY_REGISTRY
from hazelnut.forecast.moves import run_move_backtest
from hazelnut.forecast.sprint import (
    PERIODS,
    REPORTS,
    TARGETS,
    SprintRefusal,
    append_run,
    check_can_run,
    committed_ledger,
    git_commit,
    ledger_path,
    period_window,
    read_ledger,
    read_runs,
    results_path,
    runs_path,
    save_results,
    uncommitted_changes,
)

REGISTRIES = {"t1": REGISTRY, "t2": TRY_REGISTRY, "t3": MOVE_REGISTRY, "t4": QUANTILE_REGISTRY}
HARNESSES = {"t1": run_backtest, "t2": run_backtest, "t3": run_move_backtest,
             "t4": run_quantile_backtest}


def run(target: str, period: str, methods: list[str], *, force: bool,
        data: tuple[pd.Series, pd.DataFrame], reports: Path, today: date, commit: str,
        ledger: pd.DataFrame | None = None, dirty: list[str] = ()) -> list[Path]:
    """``ledger``: the committed experiment log (default: the file under ``reports``).
    ``dirty``: uncommitted changes to code, the ledger or sprint results; they block a
    confirmation run and mark a selection run's commit "-dirty"."""
    registry, harness = REGISTRIES[target], HARNESSES[target]
    unknown = [m for m in methods if m not in registry]
    if unknown:
        raise SprintRefusal(f"not a {target} method: {', '.join(unknown)}")
    if period == "confirmation" and dirty:
        raise SprintRefusal("uncommitted changes (commit code, ledger and results before a "
                            f"confirmation run): {', '.join(dirty[:5])}")
    if dirty:
        commit = f"{commit}-dirty"
    if ledger is None:
        ledger = read_ledger(ledger_path(reports))
    runs = read_runs(runs_path(reports))
    forced = {m: check_can_run(ledger, runs, target, period, m, today=today, force=force)
              for m in methods}  # every method is checked before any runs

    first_origin, last, score_from = period_window(period)
    series, inputs = data
    series = series.loc[:last]
    inputs = inputs.loc[series.index]
    paths = []
    for name in methods:
        start = time.perf_counter()
        results = harness(registry[name](), series, inputs, first_origin=first_origin,
                          score_from=score_from)
        path = results_path(period, target, name, reports)
        save_results(results, path)
        append_run(runs_path(reports), run_on=today, target=target, period=period, method=name,
                   rows=len(results), forced=forced[name], commit=commit)
        print(f"{name}: {len(results)} rows in {time.perf_counter() - start:.1f}s -> {path}")
        paths.append(path)
    return paths


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", choices=TARGETS, required=True)
    parser.add_argument("--period", choices=PERIODS, required=True)
    parser.add_argument("--force", action="store_true", help="allow a confirmation re-run")
    parser.add_argument("methods", nargs="+")
    args = parser.parse_args(argv)
    data = load_dataset_try() if args.target == "t2" else load_dataset()
    try:
        run(args.target, args.period, args.methods, force=args.force, data=data,
            reports=REPORTS, today=datetime.now(timezone.utc).date(), commit=git_commit(),
            ledger=committed_ledger(REPORTS), dirty=uncommitted_changes())
    except SprintRefusal as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
