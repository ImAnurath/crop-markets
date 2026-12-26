"""What the table olive analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph

SMALL = 2023       # the harvest the page is about; the season after it is 2023/24
USUAL = (2008, 2021)  # the harvests before the two records of 2022 and 2024


def _change(seasons: pd.DataFrame, column: str, year: int, base: int) -> float:
    s = seasons.set_index("year")[column].reindex([year, base])
    return float(s[year] / s[base] - 1)


def harvest_2023_found(seasons: pd.DataFrame) -> str | None:
    """The season after the 2023 harvest against the one before, then the season after the 2024 harvest."""
    columns = {"tonnes": "export_t", "value": "export_usd_kg"}
    change = {k: _change(seasons, c, SMALL, SMALL - 1)
              for k, c in (columns | {"harvest": "harvest_t", "farm": "farm_usd_kg", "farm_try": "farm_try_kg"}).items()}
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
