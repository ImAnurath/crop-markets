import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "run_backtest.py"
spec = importlib.util.spec_from_file_location("run_backtest", SCRIPT)
run_backtest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_backtest)


def test_holdout_guard(tmp_path, capsys):
    path = tmp_path / "naive.csv"
    run_backtest.check_holdout_guard(path, force=False)  # no file: fine
    path.write_text("x\n")
    with pytest.raises(SystemExit) as exc:
        run_backtest.check_holdout_guard(path, force=False)
    assert exc.value.code == 1
    assert "holdout already scored for naive" in capsys.readouterr().err
    run_backtest.check_holdout_guard(path, force=True)  # forced: fine


def _script(name):
    path = Path(__file__).resolve().parent.parent / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _no_data():
    raise AssertionError("the data must not load for a refused method")


def test_dev_mode_refuses_methods_new_in_the_sprint(monkeypatch, capsys):
    from hazelnut.forecast.methods.baselines import Naive

    script = _script("run_backtest")
    monkeypatch.setitem(script.REGISTRY, "combo", Naive)
    monkeypatch.setattr(script, "load_dataset", _no_data)
    with pytest.raises(SystemExit) as exc:
        script.main(["combo"])
    assert exc.value.code == 2
    assert "run_sprint.py" in capsys.readouterr().err


def test_range_dev_mode_refuses_methods_new_in_the_sprint(monkeypatch, capsys):
    from hazelnut.forecast.methods.baselines import EmpiricalNaive

    script = _script("run_intervals")
    monkeypatch.setitem(script.QUANTILE_REGISTRY, "conformal", EmpiricalNaive)
    monkeypatch.setattr(script, "load_dataset", _no_data)
    with pytest.raises(SystemExit) as exc:
        script.main(["conformal"])
    assert exc.value.code == 2
    assert "run_sprint.py" in capsys.readouterr().err
