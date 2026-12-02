"""Saved models: ``models/<target>/<method>/``, retrained by the weekly workflow.

LightGBM models are stored in LightGBM's own text format (``model.txt``) and linear models as
JSON coefficients (``model.json``); never pickle. Each folder also holds ``meta.json``: the last
month the model was trained on, its inputs and settings, the git commit and package versions.
"""

from __future__ import annotations

import json
import platform
from collections.abc import Mapping
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pandas as pd

from hazelnut.forecast.sprint import ROOT, git_commit

MODELS = ROOT / "models"
PACKAGES = ("pandas", "numpy", "lightgbm", "scikit-learn", "statsmodels", "scipy")


def model_dir(target: str, method: str, root: Path = MODELS) -> Path:
    return root / target / method


def _version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "not installed"


def build_meta(training_end: pd.Period, inputs: list[str], settings: dict) -> dict:
    return {
        "training_end": str(training_end),
        "inputs": list(inputs),
        "settings": dict(settings),
        "git_commit": git_commit(),
        "packages": {"python": platform.python_version()} | {p: _version(p) for p in PACKAGES},
        "saved_on": datetime.now(timezone.utc).date().isoformat(),
    }


def model_version(meta: Mapping) -> str:
    return f"{meta['training_end']}@{meta['git_commit']}"


def _write_meta(folder: Path, meta: Mapping) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n",
                                      encoding="utf-8")


def _read_meta(folder: Path) -> dict:
    return json.loads((folder / "meta.json").read_text(encoding="utf-8"))


def save_lightgbm(model, folder: Path, meta: Mapping) -> None:
    """``model``: a fitted LGBMRegressor / LGBMClassifier or a lightgbm Booster."""
    booster = getattr(model, "booster_", model)
    _write_meta(folder, meta)
    booster.save_model(str(folder / "model.txt"))


def load_lightgbm(folder: Path):
    import lightgbm

    return lightgbm.Booster(model_file=str(folder / "model.txt")), _read_meta(folder)


def save_linear(coefs: Mapping[str, float], intercept: float, folder: Path,
                meta: Mapping) -> None:
    _write_meta(folder, meta)
    body = {"intercept": float(intercept), "coefs": {k: float(v) for k, v in coefs.items()}}
    (folder / "model.json").write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")


def load_linear(folder: Path) -> tuple[dict[str, float], float, dict]:
    body = json.loads((folder / "model.json").read_text(encoding="utf-8"))
    return dict(body["coefs"]), float(body["intercept"]), _read_meta(folder)
