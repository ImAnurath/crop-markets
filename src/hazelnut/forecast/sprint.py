"""Bookkeeping for the forecast sprint: periods, result paths, the experiment log and its guards.

- Experiment log (``reports/experiments/ledger.csv``): one row per candidate and ledger target,
  registered before the candidate runs, kept whatever the result.
- Run log (``reports/experiments/runs.csv``): one row per run of ``scripts/run_sprint.py``.
- Results: ``reports/sprint/<period>/<target>/<method>.csv``.

Targets: t1 USD price, t2 lira price, t3 big moves (one results file, two ledger targets:
t3_up and t3_down), t4 price range. The confirmation period is scored once per method, after
the candidate is frozen; a forced re-run is allowed and recorded.
"""

from __future__ import annotations

import io
import subprocess
from collections.abc import Iterable
from datetime import date
from pathlib import Path

import pandas as pd

from hazelnut.forecast.dataset import (
    CONFIRMATION_END,
    CONFIRMATION_START,
    FIRST_ORIGIN,
    SELECTION_END,
)

ROOT = Path(__file__).resolve().parents[3]
REPORTS = ROOT / "reports"
TARGETS = ("t1", "t2", "t3", "t4")
LEDGER_TARGETS = ("t1", "t2", "t3_up", "t3_down", "t4")
BASELINES = {"t1": "naive", "t2": "naive", "t3": "base_rate", "t4": "naive_emp"}
PERIODS = ("selection", "confirmation")
STATUSES = ("registered", "frozen", "confirmed", "rejected")
REVIEWS = ("", "pending", "pass", "fail")
SCORE_COLUMNS = [
    f"{name}_h{h}"
    for name in ("selection_skill", "confirmation_skill", "p_holm", "skill_without_best_shock")
    for h in (1, 3, 6)
]
LEDGER_COLUMNS = [
    "id", "registered_on", "target", "hypothesis", "source", "method", "status",
    *SCORE_COLUMNS,
    "period_seen_before", "leakage_review", "notes",
]
RUN_COLUMNS = ["run_on", "target", "period", "method", "rows", "forced", "commit"]
PERIOD_COLUMNS = ("origin", "target_month")
# Methods that existed before the sprint (registries at d8750bc). The old development scripts
# (run_backtest.py, run_intervals.py) score the whole 2005-2024 period, confirmation included,
# so they refuse anything else: a new method can only be scored through run_sprint.py.
PRE_SPRINT_METHODS = {
    "usd": frozenset({"naive", "seasonal_naive", "sarima", "sarimax", "season_reg", "lightgbm",
                      "chronos", "sarimax_nat", "season_reg_nat", "lightgbm_nat"}),
    "try": frozenset({"naive", "try_drift_12", "try_drift_36", "composed_fx_drift_12",
                      "composed_fx_drift_36", "composed_fx_spot", "composed_fx_spot_drift_12",
                      "composed_fx_spot_drift_36", "composed_fx_infl", "try_sarima",
                      "try_lightgbm"}),
    "ranges": frozenset({"naive_emp", "naive_vol", "sarima", "chronos", "lightgbm_q"}),
}
MAX_HORIZON = 6


class SprintRefusal(Exception):
    """A run the sprint rules don't allow."""


def period_window(period: str) -> tuple[pd.Period, pd.Period, pd.Period | None]:
    """(first origin, last target month, first scored target month or None)."""
    if period == "selection":
        return FIRST_ORIGIN, SELECTION_END, None
    if period == "confirmation":
        return CONFIRMATION_START - MAX_HORIZON, CONFIRMATION_END, CONFIRMATION_START
    raise ValueError(f"unknown period {period!r}")


def ledger_targets(target: str) -> tuple[str, ...]:
    return ("t3_up", "t3_down") if target == "t3" else (target,)


def results_path(period: str, target: str, method: str, reports: Path = REPORTS) -> Path:
    return reports / "sprint" / period / target / f"{method}.csv"


def ledger_path(reports: Path = REPORTS) -> Path:
    return reports / "experiments" / "ledger.csv"


def runs_path(reports: Path = REPORTS) -> Path:
    return reports / "experiments" / "runs.csv"


def _read_strings(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=columns)
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def read_ledger(path: Path) -> pd.DataFrame:
    return _read_strings(path, LEDGER_COLUMNS)


def write_ledger(ledger: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger[LEDGER_COLUMNS].to_csv(path, index=False)


def register(ledger: pd.DataFrame, *, id: str, target: str, method: str, hypothesis: str,
             source: str, seen_before: bool, today: date) -> pd.DataFrame:
    """The ledger with a new candidate added as ``registered`` with a pending leakage review.
    For t3, ``id`` is the number part and two rows are added (``T3U-<id>``/t3_up and
    ``T3D-<id>``/t3_down); otherwise it is the full id. Raises ``ValueError`` on an unknown
    target, an id already used, or a (ledger target, method) pair already registered."""
    if target not in TARGETS:
        raise ValueError(f"unknown target {target!r}")
    if target == "t3":
        pairs = [(f"T3U-{id}", "t3_up"), (f"T3D-{id}", "t3_down")]
    else:
        pairs = [(id, target)]
    rows = []
    for row_id, lt in pairs:
        if (ledger["id"] == row_id).any():
            raise ValueError(f"id {row_id} is already in the ledger")
        if ((ledger["target"] == lt) & (ledger["method"] == method)).any():
            raise ValueError(f"{lt}/{method} is already in the ledger")
        row = {c: "" for c in LEDGER_COLUMNS}
        row.update(id=row_id, registered_on=today.isoformat(), target=lt, hypothesis=hypothesis,
                   source=source, method=method, status="registered",
                   period_seen_before="yes" if seen_before else "no", leakage_review="pending")
        rows.append(row)
    new = pd.DataFrame(rows, columns=LEDGER_COLUMNS)
    return pd.concat([ledger[LEDGER_COLUMNS], new], ignore_index=True) if len(ledger) else new


def read_runs(path: Path) -> pd.DataFrame:
    return _read_strings(path, RUN_COLUMNS)


def append_run(path: Path, *, run_on: date, target: str, period: str, method: str, rows: int,
               forced: bool, commit: str) -> None:
    runs = read_runs(path)
    row = dict(run_on=run_on.isoformat(), target=target, period=period, method=method,
               rows=str(rows), forced=str(bool(forced)), commit=commit)
    runs = pd.concat([runs, pd.DataFrame([row], columns=RUN_COLUMNS)], ignore_index=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    runs[RUN_COLUMNS].to_csv(path, index=False)


def save_results(results: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = results.copy()
    for col in PERIOD_COLUMNS:
        out[col] = out[col].astype(str)
    out.to_csv(path, index=False)


def load_results(paths: Iterable[Path]) -> pd.DataFrame:
    frames = [pd.read_csv(p) for p in paths]
    if not frames:
        return pd.DataFrame()
    results = pd.concat(frames, ignore_index=True)
    for col in PERIOD_COLUMNS:
        results[col] = pd.PeriodIndex(results[col], freq="M")
    results["fallback"] = results["fallback"].astype(bool)
    return results


# Paths whose uncommitted changes block a confirmation run (code, the ledger, sprint results).
TRACKED_FOR_RUNS = ("src", "scripts", "reports/experiments/ledger.csv", "reports/sprint")


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.decode("utf-8")


def committed_ledger(reports: Path = REPORTS) -> pd.DataFrame:
    """The experiment log as of the last commit: a run only counts registrations that are
    already in git history. Empty if the ledger is not committed yet."""
    try:
        rel = ledger_path(reports).relative_to(ROOT).as_posix()
    except ValueError:  # outside the repository: nothing is committed
        return pd.DataFrame(columns=LEDGER_COLUMNS)
    text = _git("show", f"HEAD:{rel}")
    if not text:
        return pd.DataFrame(columns=LEDGER_COLUMNS)
    return pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)


def uncommitted_changes() -> list[str]:
    """Changed or untracked files under ``TRACKED_FOR_RUNS`` (git status --porcelain)."""
    text = _git("status", "--porcelain", "--", *TRACKED_FOR_RUNS)
    if text is None:
        return ["(git status failed)"]
    return [line[3:] for line in text.splitlines() if line.strip()]


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=ROOT,
                             capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return out.stdout.strip() or "unknown"


def check_can_run(ledger: pd.DataFrame, runs: pd.DataFrame, target: str, period: str,
                  method: str, *, today: date, force: bool) -> bool:
    """Raise ``SprintRefusal`` if the run is not allowed; else return True for a forced re-run.

    1. Every method but the target's baseline needs one ledger row per ledger target,
       registered on or before ``today``.
    2. Confirmation: each of those rows is frozen, and its leakage review passed unless the
       period was seen before the sprint. For t3, a direction already rejected is skipped
       when the other one is frozen.
    3. Confirmation: only once per (target, method) unless forced.
    """
    if method != BASELINES[target]:
        found = {}
        for lt in ledger_targets(target):
            rows = ledger[(ledger["target"] == lt) & (ledger["method"] == method)]
            if len(rows) != 1:
                raise SprintRefusal(f"{lt}/{method} is not in the experiment log "
                                    f"({len(rows)} rows; register it before running)")
            found[lt] = rows.iloc[0]
        # t3: a direction already rejected (failed selection) is skipped on confirmation, as
        # long as the other one is frozen; its rejection stands whatever the run shows.
        if period == "confirmation" and any(r["status"] == "frozen" for r in found.values()):
            found = {lt: r for lt, r in found.items() if r["status"] != "rejected"}
        for lt, row in found.items():
            if date.fromisoformat(row["registered_on"]) > today:
                raise SprintRefusal(f"{lt}/{method} was registered after {today}")
            if period == "confirmation":
                if row["status"] != "frozen":
                    raise SprintRefusal(f"{lt}/{method} is not frozen (status {row['status']!r})")
                if row["period_seen_before"] != "yes" and row["leakage_review"] != "pass":
                    raise SprintRefusal(f"{lt}/{method} has no passed leakage review "
                                        f"({row['leakage_review'] or 'none'})")
    if period == "confirmation":
        done = runs[(runs["target"] == target) & (runs["method"] == method)
                    & (runs["period"] == "confirmation")]
        if len(done):
            if not force:
                raise SprintRefusal(f"{target}/{method}: confirmation already scored "
                                    f"on {done['run_on'].iloc[0]} (use --force to re-run)")
            return True
    return False
