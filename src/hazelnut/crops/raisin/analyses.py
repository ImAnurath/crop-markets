"""What the raisin analysis pages found."""

from __future__ import annotations

import math

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label

HARVEST, EXCHANGE = "raisin.analyses.harvest_and_exports", "raisin.analyses.exchange_price"
MIN_SEASONS = 8
MIN_LATE_MONTHS = 5  # priced months the last, short year needs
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


def late_break(prices: pd.DataFrame, sales: pd.DataFrame) -> tuple[int, int, float] | None:
    """The last two years of the exchange price and the full tens of percent the export value was above in both, if
    they had the fewest trading days and stood higher against the exchange price than any year before."""
    p = prices.dropna(subset=["of_exchange"])
    by = p.groupby(p["month"].astype(str).str[:4].astype(int))["of_exchange"]
    ratio = by.median()[by.size() >= MIN_LATE_MONTHS]
    days = sales.set_index("year")["days"].reindex(ratio.index)
    if len(ratio) < 3 or ratio.iloc[-2:].min() <= ratio.iloc[:-2].max() or days.iloc[-2:].max() >= days.iloc[:-2].min():
        return None
    level = (math.ceil(round(ratio.iloc[-2:].min() * 10, 6)) - 1) / 10  # "over" it, so a full ten itself does not count
    return int(ratio.index[-2]), int(ratio.index[-1]), level


def exchange_found(prices: pd.DataFrame, sales: pd.DataFrame) -> str | None:
    """The last sale in our source, and what the export value was against the exchange price until then."""
    if prices["of_exchange"].notna().sum() < an.FULL_YEAR:
        return None
    text = an.say(EXCHANGE, "found", day=an._date(str(sales["last_sale"].max())),
                  ratio=ph.fmt_pct(prices["of_exchange"].median()))
    late = late_break(prices, sales)
    if late is None:
        return text
    return f"{text} " + an.say(EXCHANGE, "late", before=late[0], last=late[1], level=ph.fmt_pct(late[2]))


def line_end(prices: pd.DataFrame, sales: pd.DataFrame) -> str:
    """Why the price line ends before the last sale; empty if it does not."""
    last = str(prices.loc[prices["of_exchange"].notna(), "month"].max())
    return "" if last == str(sales["last_sale"].max())[:7] else an.say(EXCHANGE, "line_end", month=month_label(last))
