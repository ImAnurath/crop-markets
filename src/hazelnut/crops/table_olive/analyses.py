"""What the table olive analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph

SMALL = 2023       # the harvest the page is about; the season after it is 2023/24
USUAL = (2008, 2021)  # the harvests before the two records of 2022 and 2024
BLACK_DEARER = "2017-10"  # the season in which black became the dearer one


def _change(seasons: pd.DataFrame, column: str, year: int, base: int) -> float:
    s = seasons.set_index("year")[column].reindex([year, base])
    return float(s[year] / s[base] - 1)


def harvest_2023_found(seasons: pd.DataFrame) -> str | None:
    """The season after the 2023 harvest against the one before, then the season after the 2024 harvest."""
    columns = {"tonnes": "export_t", "value": "export_usd_kg"}
    change = {k: _change(seasons, c, SMALL, SMALL - 1)
              for k, c in (columns | {"harvest": "harvest_t", "farm": "farm_usd_kg"}).items()}
    if any(pd.isna(v) for v in change.values()):
        return None
    harvest = seasons.set_index("year")["harvest_t"]
    text = an.say("table-olive.analyses.harvest_2023", "found", before=ph.fmt_tonnes(harvest[SMALL - 1]),
                  small=ph.fmt_tonnes(harvest[SMALL]), **{k: ph.fmt_change(v) for k, v in change.items()})
    later = {k: _change(seasons, c, SMALL + 1, SMALL - 1) for k, c in columns.items()}
    if any(pd.isna(v) for v in later.values()):
        return text
    return text + " " + an.say("table-olive.analyses.harvest_2023", "after",
                               **{k: ph.fmt_change(v) for k, v in later.items()})


def against_usual(seasons: pd.DataFrame) -> str:
    """The 2023 harvest against the average of the harvests before the records."""
    harvest = seasons.set_index("year")["harvest_t"]
    return ph.fmt_change(harvest[SMALL] / harvest.loc[USUAL[0]:USUAL[1]].mean() - 1)


def _before_and_since(prices: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    gap = prices.dropna(subset=["gap_pct"]).set_index("month")["gap_pct"]
    return gap[gap.index < BLACK_DEARER], gap[gap.index >= BLACK_DEARER]


def usual_gap(prices: pd.DataFrame) -> float:
    """How much dearer black was in the middle month since it changed sides."""
    return float(_before_and_since(prices)[1].median())


def green_black_found(prices: pd.DataFrame) -> str | None:
    before, since = _before_and_since(prices)
    if before.empty or since.empty:
        return None
    return an.say("table-olive.analyses.green_black", "found_black" if since.median() > 0 else "found_green",
                  months=len(since), earlier=len(before),
                  since=ph.fmt_pct(1 + since.median()), before=ph.fmt_pct(1 + before.median()))
