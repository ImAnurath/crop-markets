import numpy as np
import pandas as pd
import pytest

from hazelnut.forecast.sprint import LEDGER_COLUMNS
from hazelnut.forecast.winrule import (
    apply_verdicts,
    dm_one_sided_p,
    evaluate,
    holm,
    row_losses,
    shock_periods,
    skill,
    skill_without_best_shock,
)

M = lambda s: pd.Period(s, "M")  # noqa: E731


def _losses(method, values, start="2015-01", horizon=3):
    months = pd.period_range(start, periods=len(values), freq="M")
    return pd.DataFrame({"method": method, "origin": months - horizon, "horizon": horizon,
                         "target_month": months, "loss": np.asarray(values, float)})


def _t1(method, errors, start="2015-01", horizons=(1, 3, 6)):
    rows = []
    for h in horizons:
        months = pd.period_range(start, periods=len(errors), freq="M")
        for m, e in zip(months, errors):
            rows.append((method, m - h, h, m, 5.0 + e, 5.0, False))
    return pd.DataFrame(rows, columns=["method", "origin", "horizon", "target_month",
                                       "forecast", "actual", "fallback"])


def test_holm():
    assert holm({"a": 0.01, "b": 0.04, "c": 0.03}) == pytest.approx(
        {"a": 0.03, "b": 0.06, "c": 0.06})


def test_skill_uses_shared_rows_only():
    base = _losses("naive", [2.0] * 24)
    cand = _losses("c", [1.0] * 12)  # first 12 months only
    assert skill(pd.concat([base, cand]), "c", "naive", 3) == pytest.approx(0.5)


def test_one_sided_dm():
    rng = np.random.default_rng(0)
    b = rng.uniform(1, 2, 24)
    clearly_better = pd.concat([_losses("naive", b),
                                _losses("c", b - 0.5 + rng.normal(0, 0.1, 24))])
    worse = pd.concat([_losses("naive", b), _losses("c", b + 0.5 + rng.normal(0, 0.1, 24))])
    same = pd.concat([_losses("naive", b), _losses("c", b)])
    assert dm_one_sided_p(clearly_better, "c", "naive", 3) < 0.05
    assert dm_one_sided_p(worse, "c", "naive", 3) > 0.95
    assert dm_one_sided_p(same, "c", "naive", 3) == 1.0


def test_win_that_lives_in_one_shock_does_not_survive():
    # better only in 2015 (inside the 2014-01..2015-12 shock), equal in 2016
    losses = pd.concat([_losses("naive", [2.0] * 24), _losses("c", [1.0] * 12 + [2.0] * 12)])
    periods = shock_periods("t1")
    assert skill(losses, "c", "naive", 3) > 0
    assert skill_without_best_shock(losses, "c", "naive", 3, periods) == pytest.approx(0.0)


def test_no_overlapping_shock_gives_plain_skill():
    losses = pd.concat([_losses("naive", [2.0] * 24, start="2017-01"),
                        _losses("c", [1.0] * 24, start="2017-01")])
    assert skill_without_best_shock(losses, "c", "naive", 3, shock_periods("t1")) == \
        pytest.approx(skill(losses, "c", "naive", 3))


def test_lira_target_also_drops_lira_crises():
    assert (M("2021-09"), M("2023-12")) in shock_periods("t2")
    assert (M("2021-09"), M("2023-12")) not in shock_periods("t1")


def test_row_losses_per_target():
    base = dict(method="m", origin=M("2015-01"), horizon=1, target_month=M("2015-02"),
                fallback=False)
    point = pd.DataFrame([{**base, "forecast": 4.0, "actual": 5.0}])
    assert row_losses(point, "t1")["loss"].iloc[0] == pytest.approx(1.0)
    assert row_losses(point, "t2")["loss"].iloc[0] == pytest.approx(20.0)
    moves = pd.DataFrame([{**base, "p_up": 0.25, "p_down": 0.1, "up": True, "down": False}])
    assert row_losses(moves, "t3_up")["loss"].iloc[0] == pytest.approx(0.5625)
    assert row_losses(moves, "t3_down")["loss"].iloc[0] == pytest.approx(0.01)
    ranges = pd.DataFrame([{**base, "actual": 3.0, "q05": 1.0, "q10": 2.0, "q50": 3.0,
                            "q90": 4.0, "q95": 5.0}])
    assert row_losses(ranges, "t4")["loss"].iloc[0] == pytest.approx(0.08)
    assert list(row_losses(point, "t1").columns) == [
        "method", "origin", "horizon", "target_month", "loss"]


def test_evaluate_runs_holm_over_methods_and_claim_horizons():
    rng = np.random.default_rng(1)
    noise = lambda: rng.normal(0, 0.05, 48)  # noqa: E731
    sel = pd.concat([_t1("naive", 0.5 + noise(), "2010-01"), _t1("a", 0.3 + noise(), "2010-01"),
                     _t1("b", 0.6 + noise(), "2010-01")])
    conf = pd.concat([_t1("naive", 0.5 + noise()), _t1("a", 0.3 + noise()),
                      _t1("b", 0.6 + noise())])
    scores = evaluate(sel, conf, "t1", "naive")
    assert list(scores.index) == ["a", "b"]
    losses = row_losses(conf, "t1")
    raw = {(m, h): dm_one_sided_p(losses, m, "naive", h) for m in "ab" for h in (1, 3, 6)}
    assert scores.loc["a", "p_holm_h3"] == pytest.approx(holm(raw)[("a", 3)])
    assert scores.loc["a", "confirmation_skill_h1"] > 0 > scores.loc["b", "selection_skill_h6"]


def test_t3_claims_only_three_months():
    rows = []
    for method, p in (("base_rate", 0.3), ("a", 0.1)):
        for h in (1, 3, 6):
            for m in pd.period_range("2015-01", periods=24, freq="M"):
                rows.append((method, m - h, h, m, p, p, False, False, False))
    cols = ["method", "origin", "horizon", "target_month", "p_up", "p_down", "up", "down",
            "fallback"]
    r = pd.DataFrame(rows, columns=cols)
    scores = evaluate(r, r, "t3_up", "base_rate")
    assert np.isnan(scores.loc["a", "p_holm_h1"]) and np.isnan(scores.loc["a", "p_holm_h6"])
    assert not np.isnan(scores.loc["a", "p_holm_h3"])


def _ledger_row(method, review):
    row = {c: "" for c in LEDGER_COLUMNS}
    row.update(id=f"T1-{method}", registered_on="2026-12-01", target="t1", method=method,
               status="frozen", period_seen_before="no", leakage_review=review)
    return row


def test_verdicts():
    ledger = pd.DataFrame([_ledger_row("a", "pass"), _ledger_row("b", "pending"),
                           _ledger_row("c", "pass")], columns=LEDGER_COLUMNS)
    good = {f"{k}_h{h}": v for h in (1, 3, 6) for k, v in (
        ("selection_skill", 0.05), ("confirmation_skill", 0.04), ("p_holm", 0.01),
        ("skill_without_best_shock", 0.02))}
    shock_only = {**good, **{f"skill_without_best_shock_h{h}": -0.01 for h in (1, 3, 6)}}
    scores = pd.DataFrame([good, good, shock_only], index=["a", "b", "c"])
    out = apply_verdicts(ledger, scores, "t1").set_index("method")
    assert list(out["status"]) == ["confirmed", "frozen", "rejected"]
    assert out.loc["a", "confirmation_skill_h3"] == "0.0400"
    assert out.loc["a", "p_holm_h3"] == "0.01"


# --- close_selection (Wave 2) ---

from hazelnut.forecast.winrule import close_selection  # noqa: E402


def _sel_row(method, status, target="t1", skills=("", "", "")):
    row = {c: "" for c in LEDGER_COLUMNS}
    row.update(id=f"X-{method}", registered_on="2026-12-05", target=target, method=method,
               status=status, period_seen_before="no", leakage_review="pending", notes="n")
    for h, v in zip((1, 3, 6), skills):
        row[f"selection_skill_h{h}"] = v
    return row


def test_close_selection_rejects_only_registered_failures():
    ledger = pd.DataFrame([
        _sel_row("pass", "registered", skills=("-0.1", "0.0200", "-0.3")),
        _sel_row("fail", "registered", skills=("-0.1", "0.0000", "-0.3")),
        _sel_row("frozen", "frozen", skills=("-0.1", "-0.1", "-0.1")),
        _sel_row("confirmed", "confirmed", skills=("-0.1", "-0.1", "-0.1")),
        _sel_row("not_run", "registered"),
    ], columns=LEDGER_COLUMNS)
    out = close_selection(ledger).set_index("method")
    assert list(out["status"]) == ["registered", "rejected", "frozen", "confirmed", "registered"]
    assert out.loc["fail", "notes"] == "n; failed selection"
    assert out.loc["pass", "notes"] == "n"


def test_close_selection_uses_claim_horizons():
    ledger = pd.DataFrame([
        _sel_row("up_h1_only", "registered", target="t3_up", skills=("0.05", "-0.01", "0.2")),
        _sel_row("up_h3", "registered", target="t3_up", skills=("-0.05", "0.01", "-0.2")),
    ], columns=LEDGER_COLUMNS)
    out = close_selection(ledger).set_index("method")
    assert list(out["status"]) == ["rejected", "registered"]


def test_a_rejected_row_stays_rejected():
    row = _ledger_row("a", "pass")
    row["status"] = "rejected"
    ledger = pd.DataFrame([row], columns=LEDGER_COLUMNS)
    good = {f"{k}_h{h}": v for h in (1, 3, 6) for k, v in (
        ("selection_skill", 0.05), ("confirmation_skill", 0.04), ("p_holm", 0.01),
        ("skill_without_best_shock", 0.02))}
    out = apply_verdicts(ledger, pd.DataFrame([good], index=["a"]), "t1")
    assert out.iloc[0]["status"] == "rejected"
    assert out.iloc[0]["confirmation_skill_h3"] == "0.0400"
