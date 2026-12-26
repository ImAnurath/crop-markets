"""What the raisin analysis pages found."""

from __future__ import annotations

import math

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label

HARVEST, EXCHANGE = "raisin.analyses.harvest_and_exports", "raisin.analyses.exchange_price"
MIN_SEASONS = 8
LUCK = 0.05  # a count that luck alone reaches less often than this is a pattern


def season(year: int) -> str:
    return f"{year}/{(year + 1) % 100:02d}"


def by_luck(hits: int, n: int) -> float:
    """How often a fair coin gives at least ``hits`` out of ``n``."""
    return sum(math.comb(n, k) for k in range(hits, n + 1)) / 2 ** n


def harvest_found(seasons: pd.DataFrame) -> str | None:
    """In how many seasons the exports moved the way the harvest did, then the last season with both changes."""
    d = seasons.dropna(subset=["harvest_change", "export_change"])
    if len(d) < MIN_SEASONS:
        return None
    same = int(((d["harvest_change"] > 0) == (d["export_change"] > 0)).sum())
    last = d.iloc[-1]
    return " ".join([
        an.say(HARVEST, "found" if by_luck(same, len(d)) < LUCK else "found_weak", n=same, total=len(d),
               share=ph.fmt_pct(same / len(d))),
        an.say(HARVEST, "last", year=int(last["year"]), season=season(int(last["year"])),
               harvest=ph.fmt_change(last["harvest_change"]), exports=ph.fmt_change(last["export_change"]))])


def weight_missing(seasons: pd.DataFrame) -> bool:
    """Whether the season that ends in August 2024, a month without a weight, is still without one."""
    return bool(seasons.loc[seasons["year"] == 2023, "exported_t"].isna().any())


def yearly_ratio(prices: pd.DataFrame) -> pd.Series:
    """The export value as a share of the exchange price: each year's middle month, years with enough months."""
    p = prices.dropna(subset=["of_exchange"])
    years = p.groupby(p["month"].astype(str).str[:4].astype(int).rename("year"))["of_exchange"]
    return years.median()[years.size() >= an.FULL_YEAR]


def exchange_found(prices: pd.DataFrame, sales: pd.DataFrame) -> str | None:
    """When the exchange's sales end, and what the export value was against its price until then."""
    years = yearly_ratio(prices)
    if years.empty:
        return None
    last = str(sales["last_sale"].max())
    return an.say(EXCHANGE, "found", month=month_label(last[:7]), low=ph.fmt_pct(years.min()), high=ph.fmt_pct(years.max()),
                  ratio=ph.fmt_pct(prices["of_exchange"].median()))
