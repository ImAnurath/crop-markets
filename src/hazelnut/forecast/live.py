"""The live forecast log: forecasts made each month from then-current data, kept for good.

``data/live/forecasts.csv`` is append-only: one row per (origin, target, method, horizon), with
a point forecast (t1, t2), probabilities (t3) or quantiles (t4), the day it was logged and the
model version. Committed rows never change (tests/test_live.py checks this against git).
``data/live/scores.csv`` is rebuilt from it on every run, as actual prices arrive.

The origin is the previous calendar month, the latest complete one. If its price is not
published yet, nothing is logged that run: a partly finished month or stale data never becomes
an origin, and each month gets one origin.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from hazelnut.forecast.dataset import HORIZONS
from hazelnut.forecast.intervals import LEVELS, column
from hazelnut.forecast.methods import MOVE_REGISTRY, QUANTILE_REGISTRY, REGISTRY, TRY_REGISTRY
from hazelnut.forecast.moves import move_labels
from hazelnut.forecast.sprint import ROOT
from hazelnut.forecast.winrule import row_losses

LIVE = ROOT / "data" / "live"
FORECASTS = LIVE / "forecasts.csv"
SCORES = LIVE / "scores.csv"
QUANTILES = [column(lv) for lv in LEVELS]
FORECAST_COLUMNS = ["origin", "target", "method", "horizon", "target_month", "point",
                    *QUANTILES, "p_up", "p_down", "logged_on", "model_version"]
SCORE_COLUMNS = ["origin", "target", "method", "horizon", "target_month", "actual", "loss"]
KEY = ("origin", "target", "method", "horizon")
LIVE_METHODS = (
    ("t1", "naive"),
    ("t2", "naive"),
    ("t2", "composed_fx_drift_36"),
    ("t2", "composed_fx_infl"),
    ("t3", "base_rate"),
    ("t4", "naive_emp"),
)


def live_origin(target: pd.Series, today: date) -> pd.Period | None:
    """The previous calendar month, if its price is published; otherwise None."""
    month = pd.Period(today, "M") - 1
    if month in target.index and pd.notna(target[month]):
        return month
    return None


def _num(value: float) -> str:
    return f"{float(value):.6g}"


def forecast_rows(target: str, method: str, history: pd.Series, inputs: pd.DataFrame,
                  origin: pd.Period, logged_on: date, version: str) -> list[dict[str, str]]:
    """One row per horizon the method answers (strings, ready for the CSV)."""
    history, inputs = history.loc[:origin], inputs.loc[:origin]
    horizons = list(HORIZONS)
    if target in ("t1", "t2"):
        registry = REGISTRY if target == "t1" else TRY_REGISTRY
        got = registry[method]().forecast(history, inputs, horizons)
        values = {h: {"point": _num(v)} for h, v in got.items()
                  if v is not None and np.isfinite(v) and v > 0}
    elif target == "t3":
        got = MOVE_REGISTRY[method]().probabilities(history, inputs, horizons)
        values = {h: {"p_up": _num(p[0]), "p_down": _num(p[1])} for h, p in got.items()
                  if p is not None}
    elif target == "t4":
        got = QUANTILE_REGISTRY[method]().quantiles(history, inputs, horizons, list(LEVELS))
        values = {h: dict(zip(QUANTILES, map(_num, np.sort(np.asarray(q, float)))))
                  for h, q in got.items() if q is not None}
    else:
        raise ValueError(f"unknown target {target!r}")
    rows = []
    for h in horizons:
        if h not in values:
            continue
        row = {c: "" for c in FORECAST_COLUMNS}
        row.update(origin=str(origin), target=target, method=method, horizon=str(h),
                   target_month=str(origin + h), logged_on=logged_on.isoformat(),
                   model_version=version, **values[h])
        rows.append(row)
    return rows


def append_forecasts(path: Path, rows: Iterable[dict[str, str]]) -> int:
    """Append rows with a new (origin, target, method, horizon); the existing text is kept byte
    for byte and new lines use its line ending. Returns the number of rows added."""
    text = path.read_bytes().decode("utf-8") if path.exists() else ""
    nl = "\r\n" if "\r\n" in text else "\n"
    seen = set()
    if text.strip():
        old = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
        if list(old.columns) != FORECAST_COLUMNS:  # appending would put values under wrong heads
            raise ValueError(f"{path} has columns {list(old.columns)}, expected "
                             f"{FORECAST_COLUMNS}; migrate the log before appending")
        seen = set(zip(*(old[k] for k in KEY)))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator=nl)
    added = 0
    for row in rows:
        key = tuple(row[k] for k in KEY)
        if key in seen:
            continue
        seen.add(key)
        writer.writerow([row[c] for c in FORECAST_COLUMNS])
        added += 1
    if not added:
        return 0
    prefix = ""
    if not text.strip():
        prefix = ",".join(FORECAST_COLUMNS) + nl
    elif not text.endswith("\n"):
        prefix = nl
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as f:
        f.write((prefix + buf.getvalue()).encode("utf-8"))
    return added


def log_month(usd: tuple[pd.Series, pd.DataFrame], lira: tuple[pd.Series, pd.DataFrame],
              today: date, path: Path, version: str) -> int:
    """Log this month's forecasts for every live method; 0 while the origin is unpublished."""
    rows = []
    for target, method in LIVE_METHODS:
        series, inputs = lira if target == "t2" else usd
        origin = live_origin(series, today)
        if origin is None:
            continue
        rows += forecast_rows(target, method, series, inputs, origin, today, version)
    return append_forecasts(path, rows)


def missing_methods(log: pd.DataFrame, usd_origin: pd.Period | None,
                    lira_origin: pd.Period | None) -> list[str]:
    """Live methods with no row for this month's origin (e.g. an input that stopped updating).
    A target still waiting for its origin's price is not listed."""
    out = []
    for target, method in LIVE_METHODS:
        origin = lira_origin if target == "t2" else usd_origin
        if origin is None:
            continue
        mine = log[(log["target"] == target) & (log["method"] == method)
                   & (log["origin"] == str(origin))]
        if mine.empty:
            out.append(f"{target}/{method}")
    return out


def score_live(forecasts: pd.DataFrame, usd: pd.Series, lira: pd.Series) -> pd.DataFrame:
    """Score every logged row whose target month has a price; t3 rows score as t3_up and
    t3_down. Losses come from ``winrule.row_losses``."""
    frames = []
    for target, g in forecasts.groupby("target", sort=True):
        series = lira if target == "t2" else usd
        r = pd.DataFrame({
            "method": g["method"].to_numpy(),
            "origin": pd.PeriodIndex(g["origin"], freq="M"),
            "horizon": g["horizon"].astype(int).to_numpy(),
            "target_month": pd.PeriodIndex(g["target_month"], freq="M"),
            "fallback": False,
        })
        r["actual"] = [float(series[m]) if m in series.index else np.nan
                       for m in r["target_month"]]
        known = r["actual"].notna().to_numpy()
        g, r = g[known], r[known].reset_index(drop=True)
        if r.empty:
            continue
        if target in ("t1", "t2"):
            r["forecast"] = g["point"].astype(float).to_numpy()
            ledger_targets = [target]
        elif target == "t3":
            r["p_up"] = g["p_up"].astype(float).to_numpy()
            r["p_down"] = g["p_down"].astype(float).to_numpy()
            now = [float(series.loc[:o].dropna().iloc[-1]) for o in r["origin"]]
            labels = [move_labels(p, a) for p, a in zip(now, r["actual"])]
            r["up"], r["down"] = [u for u, _ in labels], [d for _, d in labels]
            ledger_targets = ["t3_up", "t3_down"]
        else:
            for q in QUANTILES:
                r[q] = g[q].astype(float).to_numpy()
            ledger_targets = [target]
        for lt in ledger_targets:
            losses = row_losses(r, lt)
            frames.append(losses.assign(target=lt, actual=r["actual"]))
    if not frames:
        return pd.DataFrame(columns=SCORE_COLUMNS)
    out = pd.concat(frames, ignore_index=True)
    out = out.sort_values(["origin", "target", "method", "horizon"]).reset_index(drop=True)
    for col in ("origin", "target_month"):
        out[col] = out[col].astype(str)
    return out[SCORE_COLUMNS]


def read_forecasts(path: Path = FORECASTS) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=FORECAST_COLUMNS)
    return pd.read_csv(path, dtype=str, keep_default_na=False)
