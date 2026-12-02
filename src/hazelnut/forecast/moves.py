"""Big moves (sprint target T3): the chance that the price is more than 10% higher (up) or more
than 10% lower (down) h months after the origin, against the last price at the origin.

The threshold is fixed (not tuned). A move method has ``probabilities(history, inputs,
horizons)`` returning, per horizon, ``(p_up, p_down)`` or ``None``. As in
``backtest.run_backtest``, it sees only data up to each origin; a missing or invalid answer
falls back to the base rate and is marked ``fallback=True``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

import numpy as np
import pandas as pd

from hazelnut.forecast.dataset import FIRST_ORIGIN, HORIZONS

THRESHOLD = 0.10
MIN_CHANGES = 24
MOVE_COLUMNS = ["method", "origin", "horizon", "target_month", "p_up", "p_down", "up", "down",
                "fallback"]


class MoveMethod(Protocol):
    name: str

    def probabilities(
        self, history: pd.Series, inputs: pd.DataFrame, horizons: Sequence[int]
    ) -> dict[int, tuple[float, float] | None]: ...


def move_labels(price_now: float, price_then: float) -> tuple[bool, bool]:
    """(up, down): the simple change price_then / price_now - 1 beyond +-THRESHOLD (strict).

    Compared as a ratio against 1 +- THRESHOLD, so an exact 10% move is not counted (subtracting
    1 first would leave floating-point noise above 0.10)."""
    ratio = price_then / price_now
    return bool(ratio > 1 + THRESHOLD), bool(ratio < 1 - THRESHOLD)


class BaseRate:
    """Share of past h-month changes that were big moves, over the whole history up to the
    origin (every start month s with s + h <= origin): an expanding window."""

    name = "base_rate"

    def probabilities(self, history: pd.Series, inputs, horizons: Sequence[int]):
        price = history.astype(float)
        out: dict[int, tuple[float, float] | None] = {}
        for h in horizons:
            ratio = (price.shift(-h) / price).dropna()
            if len(ratio) < MIN_CHANGES:
                out[h] = None
                continue
            out[h] = (float((ratio > 1 + THRESHOLD).mean()),
                      float((ratio < 1 - THRESHOLD).mean()))
        return out


def _valid(pair) -> bool:
    if pair is None or len(pair) != 2:
        return False
    return all(p is not None and math.isfinite(p) and 0 <= p <= 1 for p in pair)


def _call(method, history, inputs, horizons) -> dict:
    """Ask for all horizons at once; if that raises, retry one horizon at a time."""
    try:
        return dict(method.probabilities(history, inputs, list(horizons)))
    except Exception:
        pass
    out = {}
    for h in horizons:
        try:
            out[h] = method.probabilities(history, inputs, [h]).get(h)
        except Exception:
            out[h] = None
    return out


def run_move_backtest(
    method: MoveMethod,
    target: pd.Series,
    inputs: pd.DataFrame,
    first_origin: pd.Period = FIRST_ORIGIN,
    score_from: pd.Period | None = None,
    horizons: Sequence[int] = HORIZONS,
) -> pd.DataFrame:
    last = target.index[-1]
    fallback_method = BaseRate()
    rows = []
    for origin in pd.period_range(first_origin, last - 1, freq="M"):
        wanted = [h for h in horizons if origin + h <= last and pd.notna(target[origin + h])
                  and (score_from is None or origin + h >= score_from)]
        if not wanted:
            continue
        history, visible = target.loc[:origin], inputs.loc[:origin]
        price_now = float(history.dropna().iloc[-1])
        got = _call(method, history, visible, wanted)
        backup = None
        for h in wanted:
            pair, ok = got.get(h), _valid(got.get(h))
            if not ok:
                backup = backup or fallback_method.probabilities(history, visible, wanted)
                pair = backup[h]
                if pair is None:  # too little history even for the base rate
                    continue
            up, down = move_labels(price_now, float(target[origin + h]))
            rows.append((method.name, origin, h, origin + h, float(pair[0]), float(pair[1]),
                         up, down, not ok))
    return pd.DataFrame(rows, columns=MOVE_COLUMNS)


def brier(p, y) -> np.ndarray:
    return (np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2


def log_loss(p, y, eps: float = 1e-6) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), eps, 1 - eps)
    y = np.asarray(y, dtype=float)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))
