"""Marketing seasons for any start month: a season runs 12 months and is labelled ``2025/26``."""

from __future__ import annotations

from collections.abc import Sequence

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


def check_export_season(months: Sequence[int]) -> None:
    """ValueError unless ``months`` can be added up to one export season a year."""
    if not (isinstance(months, (list, tuple)) and 2 <= len(months) <= 11 and all(type(m) is int for m in months)
            and 1 <= months[0] and months[-1] <= 12 and list(months) == list(range(months[0], months[-1] + 1))):
        raise ValueError(f"'season_months' must be months in a row in one calendar year, such as [5, 6, 7, 8], not {months}")
