"""The future-shuffle leakage check (sprint Wave 2).

For each table and cutoff month, every row that only became known after the cutoff is
scrambled (each numeric value column permuted among those rows and multiplied by a random
factor in [0.5, 2]), the inputs frame is rebuilt, and its rows up to the cutoff must not change.
A change means some input at or before the cutoff used information published after it.

The "known from" rules below are written from each source's publication timing, on their own,
not taken from dataset.py: the check is only worth something if the two are independent.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd

from hazelnut.forecast.dataset import build_inputs

# Columns that identify a row (when and what), never scrambled.
KEY_COLUMNS = {"year", "month", "season", "date", "hs_code", "visible_from", "announced"}


def _year_month(df: pd.DataFrame) -> pd.PeriodIndex:
    return pd.PeriodIndex([pd.Period(year=int(y), month=int(m), freq="M")
                           for y, m in zip(df["year"], df["month"])])


def _yearly(df: pd.DataFrame, month: int, offset: int = 0) -> pd.PeriodIndex:
    return pd.PeriodIndex([pd.Period(year=int(y) + offset, month=month, freq="M")
                           for y in df["year"]])


def _announced(df: pd.DataFrame, year_col: str, fallback_month: int) -> pd.PeriodIndex:
    """The announced month for dated rows; otherwise ``fallback_month`` of the row's year."""
    out = []
    for _, r in df.iterrows():
        text = str(r["announced"]).strip()
        if r["date_precision"] in ("day", "month") and text and text != "nan":
            out.append(pd.Period(text[:7], "M"))
        else:
            out.append(pd.Period(year=int(r[year_col]), month=fallback_month, freq="M"))
    return pd.PeriodIndex(out)


KNOWN_FROM: dict[str, Callable[[pd.DataFrame], pd.PeriodIndex]] = {
    # The exchange publishes the month's prices (and the rate it used) during the month.
    "giresun_price": _year_month,
    "giresun_volume": _year_month,
    # UN Comtrade monthly trade appears about three months later.
    "comtrade": lambda df: pd.PeriodIndex(df["month"], freq="M") + 3,
    # TÜİK publishes a month's CPI early the next month.
    "cpi": lambda df: pd.PeriodIndex(df["month"], freq="M") + 1,
    # Daily weather is observed on the day.
    "weather": lambda df: pd.PeriodIndex(pd.to_datetime(df["date"]), freq="M"),
    # FAOSTAT releases a year's production in December of the next year at the earliest.
    "faostat": lambda df: _yearly(df, 12, offset=1),
    # The Giresun exchange's crop estimate is out by August of the harvest year.
    "giresun_crop": lambda df: _yearly(df, 8),
    "national_crop": lambda df: pd.PeriodIndex(df["visible_from"], freq="M"),
    # Undated announcements: assume nothing is known before September of their year.
    "crop_announcements": lambda df: _announced(df, "year", 9),
    # Undated TMO rows: December of the season (the feature ignores them anyway).
    "tmo": lambda df: _announced(df, "season", 12),
}

CUTOFFS = [pd.Period(m, "M") for m in (
    "2005-07", "2006-08", "2008-09", "2010-01", "2012-07", "2014-08",
    "2016-09", "2018-10", "2019-07", "2021-08", "2022-09", "2024-07",
)]


def _scramble(df: pd.DataFrame, rows: np.ndarray, rng: np.random.Generator) -> pd.DataFrame:
    out = df.copy()
    idx = np.flatnonzero(rows)
    if len(idx) == 0:
        return out
    for col in out.columns:
        if col in KEY_COLUMNS or out[col].dtype == bool:
            continue
        if not pd.api.types.is_numeric_dtype(out[col]):
            continue
        values = out[col].to_numpy(dtype=float)[idx]
        factor = rng.uniform(0.5, 2.0, len(idx))
        out[col] = out[col].astype(float)
        out.iloc[idx, out.columns.get_loc(col)] = rng.permutation(values) * factor
    return out


def _differs(a: pd.Series, b: pd.Series) -> bool:
    both_nan = a.isna() & b.isna()
    same = (a == b) | both_nan
    return not bool(same.all())


def future_shuffle_check(tables: dict[str, pd.DataFrame], cutoffs: Sequence[pd.Period],
                         seed: int = 0,
                         build: Callable[[dict], pd.DataFrame] = build_inputs) -> list[str]:
    """``"<table> @ <cutoff>: <columns>"`` for every table and cutoff where scrambling the rows
    known after the cutoff changed an input at or before it. Empty: no leak found."""
    rng = np.random.default_rng(seed)
    base = build(tables)
    failures = []
    for key, df in tables.items():
        known = KNOWN_FROM[key](df)
        for cutoff in cutoffs:
            later = np.asarray(known > cutoff)
            if not later.any():
                continue
            changed = dict(tables, **{key: _scramble(df, later, rng)})
            new = build(changed)
            cols = [c for c in base.columns
                    if _differs(base[c].loc[:cutoff], new[c].reindex(base.index).loc[:cutoff])]
            if cols:
                failures.append(f"{key} @ {cutoff}: {', '.join(cols)}")
    return failures
