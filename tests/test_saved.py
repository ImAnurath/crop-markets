import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor

from hazelnut.forecast.saved import (
    build_meta,
    load_lightgbm,
    load_linear,
    model_dir,
    model_version,
    save_lightgbm,
    save_linear,
)

M = lambda s: pd.Period(s, "M")  # noqa: E731


def test_lightgbm_round_trip_predicts_the_same(tmp_path):
    X = pd.DataFrame(np.random.default_rng(0).normal(size=(200, 3)), columns=list("abc"))
    y = X["a"] * 2 + X["b"]
    model = LGBMRegressor(n_estimators=20, verbose=-1).fit(X, y)
    meta = build_meta(M("2014-12"), list("abc"), {"n_estimators": 20})
    save_lightgbm(model, tmp_path, meta)
    booster, meta2 = load_lightgbm(tmp_path)
    assert np.allclose(booster.predict(X), model.predict(X))
    assert meta2["training_end"] == "2014-12" and "lightgbm" in meta2["packages"]
    assert meta2["inputs"] == ["a", "b", "c"] and meta2["settings"] == {"n_estimators": 20}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["meta.json", "model.txt"]


def test_linear_round_trip_and_no_pickle(tmp_path):
    save_linear({"ret_3": 0.5}, -1.2, tmp_path, build_meta(M("2014-12"), ["ret_3"], {}))
    coefs, intercept, meta = load_linear(tmp_path)
    assert coefs == {"ret_3": 0.5} and intercept == -1.2
    assert not list(tmp_path.glob("*.pkl")) and not list(tmp_path.glob("*.pickle"))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["meta.json", "model.json"]


def test_meta_and_version():
    meta = build_meta(M("2026-10"), [], {})
    assert set(meta) == {"training_end", "inputs", "settings", "git_commit", "packages",
                         "saved_on"}
    assert {"python", "pandas", "numpy", "lightgbm", "scikit-learn", "statsmodels",
            "scipy"} <= set(meta["packages"])
    assert model_version({"training_end": "2026-10", "git_commit": "abc"}) == "2026-10@abc"


def test_model_dir(tmp_path):
    assert model_dir("t3_up", "logit", tmp_path) == tmp_path / "t3_up" / "logit"
