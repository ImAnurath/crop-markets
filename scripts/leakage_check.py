"""Future-shuffle leakage check on the real tables (sprint Wave 2).

For each table and cutoff month (leakage.CUTOFFS), rows known after the cutoff are scrambled
and the inputs frame is rebuilt: inputs up to the cutoff must not change. Prints "pass" or each
failure ("<table> @ <cutoff>: <columns>") and exits 1 on any failure.

Usage:
    python scripts/leakage_check.py
"""

from __future__ import annotations

import sys

from hazelnut.forecast.dataset import build_inputs, load_tables
from hazelnut.forecast.leakage import CUTOFFS, future_shuffle_check


def main() -> int:
    tables = load_tables()
    failures = future_shuffle_check(tables, CUTOFFS, build=build_inputs)
    print(f"tables: {', '.join(sorted(tables))}; cutoffs: {len(CUTOFFS)}")
    if not failures:
        print("pass")
        return 0
    for line in failures:
        print(f"FAIL {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
