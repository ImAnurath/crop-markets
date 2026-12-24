"""Marketing seasons for any start month: a season runs 12 months and is labelled ``2025/26``."""

from __future__ import annotations

import numpy as np
import pandas as pd


def season_start(months: pd.PeriodIndex, start: int) -> np.ndarray:
    """The year each month's season began in."""
    year = np.asarray(months.year)
    return np.where(np.asarray(months.month) >= start, year, year - 1)


def label_of_start(year: int) -> str:
    return f"{year}/{(year + 1) % 100:02d}"


def season_label(month: pd.Period, start: int) -> str:
    return label_of_start(month.year if month.month >= start else month.year - 1)


def season_labels(months: pd.PeriodIndex, start: int) -> list[str]:
    return [label_of_start(int(y)) for y in season_start(months, start)]
