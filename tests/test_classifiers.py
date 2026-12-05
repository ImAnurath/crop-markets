"""T3 candidates: calibrated move classifiers (sprint Wave 2)."""

import numpy as np
import pandas as pd

from hazelnut.forecast.methods import MOVE_REGISTRY
from hazelnut.forecast.methods.classifiers import (
    MoveClassifier,
    calibrated,
    logistic_fit,
    move_features,
)
from hazelnut.forecast.moves import run_move_backtest


def _data(n=200, sd=0.06, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.period_range("1995-01", periods=n, freq="M")
    price = pd.Series(5 * np.exp(np.cumsum(rng.normal(0, sd, n))), index=idx)
    inputs = pd.DataFrame({"usd_try": np.exp(np.cumsum(rng.normal(0.01, 0.03, n))),
                           "crop_surprise": rng.normal(0, 0.2, n)}, index=idx)
    return price, inputs


def test_features_use_past_only():
    price, inputs = _data()
    later_p, later_x = price.copy(), inputs.copy()
    later_p.iloc[120:] *= 1.7
    later_x.iloc[120:] *= 0.3
    a, b = move_features(price, inputs), move_features(later_p, later_x)
    assert list(a.columns) == ["ret_1", "ret_3", "ret_6", "vol_12", "month_sin", "month_cos",
                               "crop_surprise", "fx_ret_1"]
    pd.testing.assert_frame_equal(a.iloc[:120], b.iloc[:120])


def test_features_without_crop_surprise_column_are_nan():
    price, inputs = _data()
    f = move_features(price, inputs.drop(columns="crop_surprise"))
    assert f["crop_surprise"].isna().all()


def test_few_moves_returns_none():
    price, inputs = _data(sd=0.005)  # almost no 10% moves in 3 months
    got = MoveClassifier("logistic", "logistic").probabilities(price, inputs, [1, 3])
    assert got == {1: None, 3: None}
    res = run_move_backtest(MoveClassifier("logistic", "logistic"), price, inputs,
                            first_origin=price.index[150], horizons=[3])
    assert len(res) and res["fallback"].all()


def test_one_class_calibration_window_uses_raw():
    rng = np.random.default_rng(2)
    X = pd.DataFrame(rng.normal(size=(120, 3)), columns=list("abc"))
    y = (X["a"] + rng.normal(0, 0.5, 120) > 0).astype(int)
    y.iloc[-36:] = 0
    x0 = X.iloc[[-1]]
    p = calibrated(logistic_fit, X, y, x0)
    raw = float(logistic_fit(X, y)(x0)[0])
    assert np.isfinite(p) and 0 < p < 1
    assert p == np.clip(raw, 0.001, 0.999)


def test_probabilities_in_unit_interval():
    price, inputs = _data(sd=0.07, seed=4)
    for kind, name in (("logistic", "logistic"), ("lightgbm", "lightgbm_clf")):
        got = MoveClassifier(kind, name).probabilities(price, inputs, [1, 3, 6])
        for h, pair in got.items():
            assert pair is not None, (name, h)
            assert all(0 < p < 1 for p in pair), (name, h, pair)


def test_registry_names():
    assert MOVE_REGISTRY["logistic"]().name == "logistic"
    assert MOVE_REGISTRY["lightgbm_clf"]().name == "lightgbm_clf"
