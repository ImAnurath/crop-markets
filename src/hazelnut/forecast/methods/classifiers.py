"""T3 candidates (sprint Wave 2): classifiers for a big move (more than 10% up or down).

One up model and one down model per horizon h, trained at each origin on the rows s whose
label is known (s + h <= origin), then Platt-calibrated on the last 36 of those rows. Features
come from the price history and the inputs frame up to the origin only.

Settings are fixed here (no tuning): the logistic model is StandardScaler + LogisticRegression
(C=1), the LightGBM classifier uses ``LGBM_PARAMS``. A horizon with fewer than 60 rows, or fewer
than 5 big moves (or 5 non-moves) in either direction, returns None and the harness falls back
to the base rate.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.linear_model import LogisticRegression

from hazelnut.forecast.moves import THRESHOLD

FEATURES = ["ret_1", "ret_3", "ret_6", "vol_12", "month_sin", "month_cos", "crop_surprise",
            "fx_ret_1"]
MIN_ROWS = 60
MIN_CLASS = 5
CAL_ROWS = 36
CLIP = (0.001, 0.999)
LGBM_PARAMS = dict(n_estimators=200, learning_rate=0.03, num_leaves=7, min_child_samples=10,
                   subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=0,
                   verbose=-1)

Fit = Callable[[pd.DataFrame, pd.Series], Callable[[pd.DataFrame], np.ndarray]]


def move_features(history: pd.Series, inputs: pd.DataFrame) -> pd.DataFrame:
    """One row per month of ``history``, from rows <= that month only."""
    idx = history.index
    inp = inputs.reindex(idx)
    log_p = np.log(history.astype(float))
    step = log_p.diff()
    log_fx = np.log(inp["usd_try"]) if "usd_try" in inp else pd.Series(np.nan, index=idx)
    angle = 2 * np.pi * np.asarray(idx.month) / 12
    crop = inp["crop_surprise"] if "crop_surprise" in inp else pd.Series(np.nan, index=idx)
    f = pd.DataFrame({
        "ret_1": step,
        "ret_3": log_p - log_p.shift(3),
        "ret_6": log_p - log_p.shift(6),
        "vol_12": step.rolling(12, min_periods=6).std(),
        "month_sin": np.sin(angle),
        "month_cos": np.cos(angle),
        "crop_surprise": crop.astype(float),
        "fx_ret_1": log_fx - log_fx.shift(1),
    }, index=idx)
    return f[FEATURES]


def logistic_fit(X: pd.DataFrame, y: pd.Series) -> Callable[[pd.DataFrame], np.ndarray]:
    """Standardise (NaN-aware; NaN becomes 0 after scaling), then LogisticRegression(C=1)."""
    a = X.to_numpy(dtype=float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN columns
        mu, sd = np.nanmean(a, axis=0), np.nanstd(a, axis=0)
    mu = np.where(np.isfinite(mu), mu, 0.0)
    sd = np.where(np.isfinite(sd) & (sd > 0), sd, 1.0)

    def scale(Z: pd.DataFrame) -> np.ndarray:
        return np.nan_to_num((Z.to_numpy(dtype=float) - mu) / sd, nan=0.0)

    model = LogisticRegression(C=1.0, max_iter=1000).fit(scale(X), np.asarray(y))
    return lambda Z: model.predict_proba(scale(Z))[:, 1]


def lightgbm_fit(X: pd.DataFrame, y: pd.Series) -> Callable[[pd.DataFrame], np.ndarray]:
    model = LGBMClassifier(**LGBM_PARAMS).fit(X, np.asarray(y))
    return lambda Z: model.predict_proba(Z)[:, 1]


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def calibrated(fit: Fit, X: pd.DataFrame, y: pd.Series, x0: pd.DataFrame,
               cal: int = CAL_ROWS) -> float:
    """Platt-calibrated probability for ``x0``: fit on all rows but the last ``cal``, fit a 1-D
    logistic map from their logit scores to the labels of the last ``cal`` rows, refit on all
    rows and map its score for ``x0``. If either part holds one class only, the raw score of
    the full fit is used. Clipped to [0.001, 0.999]."""
    y = pd.Series(np.asarray(y), index=X.index)
    raw = float(fit(X, y)(x0)[0])
    head_y, tail_y = y.iloc[:-cal], y.iloc[-cal:]
    if len(head_y) == 0 or head_y.nunique() < 2 or tail_y.nunique() < 2:
        return float(np.clip(raw, *CLIP))
    scores = fit(X.iloc[:-cal], head_y)(X.iloc[-cal:])
    platt = LogisticRegression(C=1.0, max_iter=1000).fit(
        _logit(scores).reshape(-1, 1), np.asarray(tail_y))
    p = platt.predict_proba(_logit([raw]).reshape(-1, 1))[0, 1]
    return float(np.clip(p, *CLIP))


class MoveClassifier:
    def __init__(self, kind: str, name: str):
        if kind not in ("logistic", "lightgbm"):
            raise ValueError(f"unknown classifier {kind!r}")
        self.fit: Fit = logistic_fit if kind == "logistic" else lightgbm_fit
        self.name = name

    def probabilities(self, history: pd.Series, inputs: pd.DataFrame, horizons: Sequence[int]):
        features = move_features(history, inputs)
        price = history.astype(float)
        x0 = features.iloc[[-1]]
        out: dict[int, tuple[float, float] | None] = {}
        for h in horizons:
            ratio = price.shift(-h) / price
            keep = ratio.notna()
            X, r = features[keep], ratio[keep]
            up, down = (r > 1 + THRESHOLD).astype(int), (r < 1 - THRESHOLD).astype(int)
            enough = len(X) >= MIN_ROWS and all(
                MIN_CLASS <= int(lab.sum()) <= len(lab) - MIN_CLASS for lab in (up, down))
            if not enough:
                out[h] = None
                continue
            out[h] = (calibrated(self.fit, X, up, x0), calibrated(self.fit, X, down, x0))
        return out
