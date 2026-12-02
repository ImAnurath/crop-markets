"""Log this month's live forecasts and re-score the live log (run by the weekly workflow).

Appends to data/live/forecasts.csv (append-only; one origin per month, the previous calendar
month once its price is published) and rebuilds data/live/scores.csv from it. Exit code 1 on
any error: the workflow treats that as a warning, so that month's forecasts are missing rather
than made from stale data.

Usage: python scripts/live_forecasts.py
"""

from __future__ import annotations

import sys
import traceback
from datetime import date, datetime, timezone

import pandas as pd

from hazelnut.forecast.dataset import load_dataset, load_dataset_try
from hazelnut.forecast.live import (
    FORECASTS,
    SCORES,
    live_origin,
    log_month,
    missing_methods,
    read_forecasts,
    score_live,
)
from hazelnut.forecast.sprint import git_commit


def main(today: date | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    today = today or datetime.now(timezone.utc).date()
    try:
        # strict=False: a failed non-price source only silences the methods that need it
        usd, lira = load_dataset(strict=False), load_dataset_try(strict=False)
        added = log_month(usd, lira, today, FORECASTS, "rule@" + git_commit())
        origin, lira_origin = live_origin(usd[0], today), live_origin(lira[0], today)
        if origin is None and lira_origin is None:
            print(f"waiting for {pd.Period(today, 'M') - 1} prices; nothing logged")
        else:
            print(f"added {added} rows for origin {origin or lira_origin}")
        log = read_forecasts(FORECASTS)
        for name in missing_methods(log, origin, lira_origin):
            print(f"::warning::no live forecast from {name} this month (missing inputs?)")
        scores = score_live(log, usd[0], lira[0])
        SCORES.parent.mkdir(parents=True, exist_ok=True)
        scores.to_csv(SCORES, index=False, lineterminator="\n")
        print(f"scored {len(scores)} live rows")
    except Exception:
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
