"""The sprint's win rule (docs/superpowers/specs/2026-11-28-forecast-sprint-design.md).

A candidate wins a ledger target at a claim horizon only if all of these hold:
1. skill > 0 on the selection period;
2. skill > 0 on the confirmation period;
3. one-sided Diebold-Mariano on confirmation, p < 0.05 after a Holm correction over every
   candidate scored on confirmation for that ledger target, times its claim horizons;
4. skill > 0 on confirmation after dropping the single shock (or, for t2, lira-crisis) period
   that helps the candidate most;
5. its leakage review passed.

Skill = 1 - mean loss / mean baseline loss, on the (origin, horizon) rows both methods share.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from hazelnut.forecast.dataset import LIRA_CRISES, SHOCK_PERIODS
from hazelnut.forecast.metrics import diebold_mariano, pinball, quantile_columns
from hazelnut.forecast.moves import brier
from hazelnut.forecast.sprint import SCORE_COLUMNS

CLAIM_HORIZONS = {"t1": (1, 3, 6), "t2": (1, 3, 6), "t3_up": (3,), "t3_down": (3,),
                  "t4": (1, 3, 6)}
ALPHA = 0.05
HORIZONS = (1, 3, 6)
KEYS = ["method", "origin", "horizon", "target_month"]


def row_losses(results: pd.DataFrame, ledger_target: str) -> pd.DataFrame:
    """One loss per results row: t1 absolute error, t2 absolute % error, t3 Brier score,
    t4 mean pinball loss over the quantile columns. Lower is better."""
    r = results
    if ledger_target == "t1":
        loss = (r["forecast"] - r["actual"]).abs()
    elif ledger_target == "t2":
        loss = 100 * (r["forecast"] - r["actual"]).abs() / r["actual"].abs()
    elif ledger_target in ("t3_up", "t3_down"):
        side = ledger_target.removeprefix("t3_")
        loss = pd.Series(brier(r[f"p_{side}"], r[side].astype(bool)), index=r.index)
    elif ledger_target == "t4":
        levels = quantile_columns(r)
        loss = pd.Series(np.mean([pinball(r["actual"], r[c], lv) for c, lv in levels.items()],
                                 axis=0), index=r.index)
    else:
        raise ValueError(f"unknown ledger target {ledger_target!r}")
    return r[KEYS].assign(loss=loss.astype(float))


def _shared(losses, method, baseline, horizon, drop=None) -> pd.DataFrame:
    rows = losses[losses["horizon"] == horizon]
    if drop is not None:
        start, end = drop
        rows = rows[~rows["target_month"].between(start, end)]
    cand = rows[rows["method"] == method][["origin", "target_month", "loss"]]
    base = rows[rows["method"] == baseline][["origin", "loss"]].rename(columns={"loss": "base"})
    return cand.merge(base, on="origin", how="inner").sort_values("origin")


def skill(losses: pd.DataFrame, method: str, baseline: str, horizon: int,
          drop: tuple[pd.Period, pd.Period] | None = None) -> float:
    s = _shared(losses, method, baseline, horizon, drop)
    if s.empty or not s["base"].mean() > 0:
        return float("nan")
    return float(1 - s["loss"].mean() / s["base"].mean())


def dm_one_sided_p(losses: pd.DataFrame, method: str, baseline: str, horizon: int) -> float:
    """p-value for "the candidate's mean loss is lower than the baseline's"."""
    s = _shared(losses, method, baseline, horizon)
    if len(s) < 2:
        return 1.0
    stat, p_two = diebold_mariano(s["loss"].to_numpy(), s["base"].to_numpy(), horizon)
    if np.isnan(stat):
        return 1.0
    return float(p_two / 2 if stat < 0 else 1 - p_two / 2)


def holm(pvalues: Mapping) -> dict:
    """Holm step-down adjusted p-values (NaN counts as 1), capped at 1."""
    items = sorted(pvalues.items(), key=lambda kv: 1.0 if np.isnan(kv[1]) else kv[1])
    m, running, out = len(items), 0.0, {}
    for i, (key, p) in enumerate(items):
        p = 1.0 if np.isnan(p) else p
        running = max(running, min(1.0, (m - i) * p))
        out[key] = running
    return out


def shock_periods(ledger_target: str) -> list[tuple[pd.Period, pd.Period]]:
    periods = list(SHOCK_PERIODS) + (list(LIRA_CRISES) if ledger_target == "t2" else [])
    return [(pd.Period(a, "M"), pd.Period(b, "M")) for a, b in periods]


def skill_without_best_shock(losses, method, baseline, horizon, periods) -> float:
    """Skill with the single period that helps the candidate most left out; plain skill when no
    period overlaps the scored months."""
    months = _shared(losses, method, baseline, horizon)["target_month"]
    overlapping = [p for p in periods if months.between(*p).any()]
    if not overlapping:
        return skill(losses, method, baseline, horizon)
    return min(skill(losses, method, baseline, horizon, drop=p) for p in overlapping)


def evaluate(selection: pd.DataFrame, confirmation: pd.DataFrame, ledger_target: str,
             baseline: str) -> pd.DataFrame:
    """The ledger's score columns for every non-baseline method, indexed by method."""
    sel = row_losses(selection, ledger_target) if len(selection) else None
    conf = row_losses(confirmation, ledger_target) if len(confirmation) else None
    methods = sorted({*(sel["method"] if sel is not None else []),
                      *(conf["method"] if conf is not None else [])} - {baseline})
    scores = pd.DataFrame(np.nan, index=pd.Index(methods, name="method"), columns=SCORE_COLUMNS)
    periods = shock_periods(ledger_target)
    raw = {}
    for m in methods:
        for h in HORIZONS:
            if sel is not None:
                scores.loc[m, f"selection_skill_h{h}"] = skill(sel, m, baseline, h)
            if conf is None or conf[(conf["method"] == m) & (conf["horizon"] == h)].empty:
                continue
            scores.loc[m, f"confirmation_skill_h{h}"] = skill(conf, m, baseline, h)
            scores.loc[m, f"skill_without_best_shock_h{h}"] = skill_without_best_shock(
                conf, m, baseline, h, periods)
            if h in CLAIM_HORIZONS[ledger_target]:
                raw[(m, h)] = dm_one_sided_p(conf, m, baseline, h)
    for (m, h), p in holm(raw).items():
        scores.loc[m, f"p_holm_h{h}"] = p
    return scores


def _fmt(column: str, value) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return ""
    return f"{value:.4g}" if column.startswith("p_holm") else f"{value:.4f}"


def _passes(scores: pd.Series, h: int) -> bool:
    values = [scores.get(f"{k}_h{h}") for k in
              ("selection_skill", "confirmation_skill", "skill_without_best_shock")]
    p = scores.get(f"p_holm_h{h}")
    if any(v is None or np.isnan(v) for v in values + [p]):
        return False
    return all(v > 0 for v in values) and p < ALPHA


def apply_verdicts(ledger: pd.DataFrame, scores: pd.DataFrame,
                   ledger_target: str) -> pd.DataFrame:
    """Write the scores into the ledger rows of ``ledger_target`` and set their status:
    confirmed (a claim horizon passes rules 1-4 and the leakage review passed), rejected (no
    claim horizon passes rules 1-4, or the review failed), otherwise unchanged. A row already
    rejected stays rejected (its scores are still filled in)."""
    out = ledger.copy()
    claims = CLAIM_HORIZONS[ledger_target]
    for i in out.index[(out["target"] == ledger_target) & out["method"].isin(scores.index)]:
        s = scores.loc[out.at[i, "method"]]
        for col in SCORE_COLUMNS:
            out.at[i, col] = _fmt(col, s[col])
        if all(np.isnan(s[f"confirmation_skill_h{h}"]) for h in claims):
            continue  # not scored on confirmation yet
        if out.at[i, "status"] == "rejected":
            continue  # e.g. the t3 direction that failed selection: the rejection stands
        review = out.at[i, "leakage_review"]
        if review == "fail" or not any(_passes(s, h) for h in claims):
            out.at[i, "status"] = "rejected"
        elif review == "pass":
            out.at[i, "status"] = "confirmed"
    return out


def close_selection(ledger: pd.DataFrame) -> pd.DataFrame:
    """Reject the ``registered`` rows that failed the selection period: a selection skill is
    filled in at some claim horizon and none of them is above 0. The note "failed selection" is
    appended. Rows not run yet (no selection skill) and every other status are left alone."""
    out = ledger.copy()
    for i in out.index[out["status"] == "registered"]:
        claims = CLAIM_HORIZONS.get(out.at[i, "target"], HORIZONS)
        values = [out.at[i, f"selection_skill_h{h}"] for h in claims]
        filled = [float(v) for v in values if str(v).strip() not in ("", "nan")]
        if filled and not any(v > 0 for v in filled):
            out.at[i, "status"] = "rejected"
            note = out.at[i, "notes"]
            out.at[i, "notes"] = f"{note}; failed selection" if note else "failed selection"
    return out
