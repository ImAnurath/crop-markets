"""Register a forecast-sprint candidate in the experiment log before it runs.

Appends to reports/experiments/ledger.csv (status "registered", leakage review "pending") and
prints the rows added. Commit the ledger before running the candidate: run_sprint.py only
counts registrations that are in git history.

Usage:
    python scripts/register_candidate.py --id T1-01 --target t1 --method combo_mean \
        --hypothesis "Mean of naive, SARIMA and seasonal naive beats naive" \
        --source docs/superpowers/specs/2026-11-28-forecast-sprint-design.md --seen-before
    (for t3, --id is the number part: --id 01 adds T3U-01 and T3D-01)
"""

from __future__ import annotations

import argparse
import sys
from datetime import date

from hazelnut.forecast.sprint import (
    REPORTS,
    TARGETS,
    ledger_path,
    read_ledger,
    register,
    write_ledger,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--id", required=True)
    parser.add_argument("--target", required=True, choices=TARGETS)
    parser.add_argument("--method", required=True)
    parser.add_argument("--hypothesis", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--seen-before", action="store_true",
                        help="the confirmation period was seen before the sprint")
    args = parser.parse_args(argv)
    path = ledger_path(REPORTS)
    ledger = read_ledger(path)
    try:
        out = register(ledger, id=args.id, target=args.target, method=args.method,
                       hypothesis=args.hypothesis, source=args.source,
                       seen_before=args.seen_before, today=date.today())
    except ValueError as err:
        print(f"refused: {err}", file=sys.stderr)
        return 1
    write_ledger(out, path)
    for _, row in out.iloc[len(ledger):].iterrows():
        print(f"registered {row['id']} {row['target']}/{row['method']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
