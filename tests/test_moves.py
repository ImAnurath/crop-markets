import numpy as np
import pandas as pd
import pytest

from hazelnut.forecast.moves import (
    MOVE_COLUMNS,
    BaseRate,
    brier,
    log_loss,
    move_labels,
    run_move_backtest,
)

M = lambda s: pd.Period(s, "M")  # noqa: E731
STEP = pd.Series(np.r_[np.ones(40), np.full(40, 1.5)],
                 index=pd.period_range("1995-01", periods=80, freq="M"))


def test_labels_are_strict_simple_changes():
    assert move_labels(1.0, 1.11) == (True, False)
    assert move_labels(1.0, 1.10) == (False, False)
    assert move_labels(1.0, 0.89) == (False, True)


def test_base_rate_counts_past_changes():
    p_up, p_down = BaseRate().probabilities(STEP, None, [3])[3]
    assert p_up == pytest.approx(3 / 77) and p_down == 0.0


def test_base_rate_sees_nothing_after_origin():
    assert BaseRate().probabilities(STEP.iloc[:39], None, [3])[3] == (0.0, 0.0)


def test_base_rate_needs_24_changes():
    assert BaseRate().probabilities(STEP.iloc[:20], None, [3])[3] is None


class Bad:
    name = "bad"

    def probabilities(self, history, inputs, horizons):
        return {h: (1.5, 0.1) for h in horizons}


class Recorder:
    name = "recorder"

    def __init__(self):
        self.ends = []

    def probabilities(self, history, inputs, horizons):
        self.ends.append((history.index[-1], inputs.index[-1]))
        return {h: (0.2, 0.3) for h in horizons}


def test_bad_probability_falls_back_to_base_rate():
    res = run_move_backtest(Bad(), STEP, STEP.to_frame("x"), first_origin=M("1997-06"))
    assert list(res.columns) == MOVE_COLUMNS
    assert len(res) and res["fallback"].all() and res["p_up"].between(0, 1).all()


def test_backtest_sees_nothing_after_origin_and_labels_from_the_origin_price():
    rec = Recorder()
    res = run_move_backtest(rec, STEP, STEP.to_frame("x"), first_origin=M("1997-06"),
                            score_from=M("1998-01"))
    assert all(h == i for h, i in rec.ends)
    assert (res["target_month"] >= M("1998-01")).all() and not res["fallback"].any()
    jump = res[(res["origin"] == M("1998-03")) & (res["horizon"] == 3)].iloc[0]
    assert jump["up"] and not jump["down"]  # 1.0 at 1998-03, 1.5 at 1998-06


def test_brier_and_log_loss():
    assert brier(np.array([0.25]), np.array([True]))[0] == pytest.approx(0.5625)
    assert np.isfinite(log_loss(np.array([0.0]), np.array([True]))[0])
    assert log_loss(np.array([0.5]), np.array([False]))[0] == pytest.approx(np.log(2))
