import numpy as np

from hazelnut.forecast.methods import REGISTRY
from hazelnut.forecast.methods.gbm import Gbm
from tests.test_features import synthetic


def test_gbm_returns_three_positive_floats():
    history, inputs = synthetic(years=20)
    out = Gbm().forecast(history, inputs, [1, 3, 6])
    assert sorted(out) == [1, 3, 6]
    assert all(isinstance(v, float) and np.isfinite(v) and v > 0 for v in out.values())


def test_gbm_too_little_history_returns_none():
    history, inputs = synthetic(years=5)  # 60 months -> at most 59 labelled rows
    assert Gbm().forecast(history, inputs, [1]) == {1: None}


def test_registered():
    assert REGISTRY["lightgbm"]().name == "lightgbm"
    assert REGISTRY["lightgbm_nat"]().name == "lightgbm_nat"


def test_gbm_national_crop_column_is_used():
    history, inputs = synthetic(years=20)
    inputs = inputs.assign(nat_crop_change=inputs["crop_change"] * 0 + 0.3)
    out = Gbm(crop_col="nat_crop_change").forecast(history, inputs, [1])
    assert np.isfinite(out[1])


# --- Wave 2: lightgbm_new with the new input columns ---

import pandas as pd  # noqa: E402

from hazelnut.forecast.features import FEATURES, make_features  # noqa: E402

NEW = ("crop_surprise", "crop_vs_kfmib", "tmo_gap")


def _with_new(inputs, seed=0):
    rng = np.random.default_rng(seed)
    return inputs.assign(**{c: rng.normal(0, 0.2, len(inputs)) for c in NEW})


def test_make_features_default_unchanged():
    history, inputs = synthetic(years=20)
    a = make_features(history, inputs)
    b = make_features(history, _with_new(inputs))
    assert list(a.columns) == FEATURES
    pd.testing.assert_frame_equal(a, b)
    c = make_features(history, _with_new(inputs), extra=NEW)
    assert list(c.columns) == FEATURES + list(NEW)


def test_lightgbm_new_uses_extra_columns():
    history, inputs = synthetic(years=20)
    method = REGISTRY["lightgbm_new"]()
    assert method.name == "lightgbm_new"
    a = method.forecast(history, _with_new(inputs, seed=1), [1])
    b = REGISTRY["lightgbm_new"]().forecast(history, _with_new(inputs, seed=2), [1])
    assert np.isfinite(a[1]) and a[1] != b[1]
    assert REGISTRY["lightgbm"]().forecast(history, _with_new(inputs, seed=1), [1]) == \
        REGISTRY["lightgbm"]().forecast(history, _with_new(inputs, seed=2), [1])
