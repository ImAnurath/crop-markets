"""What the potato analysis pages found."""

from __future__ import annotations

import numpy as np
import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.seasons import season_start

BAN = "2022-11"  # banned from 21 November 2022
AFTER = pd.period_range("2022-12", "2023-11", freq="M")  # the twelve months after
BAN_YEAR = 2023  # the calendar year that lay wholly under the ban and the limits after it
YEARS_BEFORE = 5
SEASON_MONTH = 7
WAVE = 2019  # up to 200,000 t could enter free of duty from 11 March to 31 May 2019
QUOTA = ["2019-03", "2019-04", "2019-05", "2019-06"]  # its three months, and the month after


def _tonnes(value: float) -> str:
    return ph.fmt_tonnes(round(value, -2))


def below_before(prices: pd.DataFrame, column: str) -> int | None:
    """In how many of the twelve months after the ban the price was below November 2022's. None if a month is missing."""
    p = prices.set_index("month")[column].reindex([BAN, *AFTER.astype(str)])
    return None if p.isna().any() else int((p.iloc[1:] < p.iloc[0]).sum())


def sold_by_year(trade: pd.DataFrame) -> pd.Series:
    """Exports by calendar year, tonnes: the UN's yearly totals."""
    t = trade[(trade["flow"] == "export") & (trade["partner"] == "World")]
    return t.set_index("year")["net_kg"].sort_index() / 1000


def back_to_usual(flows: pd.DataFrame) -> str | None:
    """The first month after the ban that sold at least the average of the same month in the five years before it."""
    sold = flows.set_index(pd.PeriodIndex(flows["month"], freq="M"))["export_t"]
    before = sold.reindex(pd.period_range(AFTER[0] - 12 * YEARS_BEFORE, AFTER[0] - 1, freq="M"))
    usual = before.groupby(before.index.month).mean()
    after = sold[sold.index >= AFTER[0]]
    back = after[after >= usual.reindex(after.index.month).to_numpy()]
    return None if back.empty else str(back.index.min())


def ban_found(flows: pd.DataFrame, yearly: pd.DataFrame, prices: pd.DataFrame) -> str | None:
    """The price in the twelve months after the ban, and the exports of 2023. None if a figure is missing."""
    lira, dollars, sold = below_before(prices, "try_kg"), below_before(prices, "usd_kg"), sold_by_year(yearly)
    before = sold.reindex(range(BAN_YEAR - YEARS_BEFORE, BAN_YEAR))
    if lira is None or dollars is None or BAN_YEAR not in sold.index or before.isna().any():
        return None
    say = lambda key, **values: an.say("potato.analyses.export_ban", key, **values)  # noqa: E731
    during, gap = sold[BAN_YEAR], sold[BAN_YEAR] / before.mean() - 1
    parts = [say("found_price", lira=lira, dollars=dollars)]
    if gap >= 0:
        return f"{parts[0]} {say('found_no_fall', exported=_tonnes(during))}"
    parts.append(say("found_exports", exported=_tonnes(during), gap=ph.fmt_pct(-gap)))
    if lower := [str(y) for y in sold.index if y < BAN_YEAR and sold[y] < during]:
        parts.append(say("found_lower", years=i18n.join_names(lower)))
    if month := back_to_usual(flows):
        parts.append(say("found_back", month=i18n.month_label(month)))
    return " ".join(parts)


def imports_found(yearly: pd.DataFrame, flows: pd.DataFrame) -> str | None:
    """The year with the largest imports. If it is 2019: how far ahead, and how much came in the quota's last two months."""
    say = lambda key, **values: an.say("potato.analyses.zero_duty_2019", key, **values)  # noqa: E731
    t = yearly[(yearly["flow"] == "import") & (yearly["partner"] == "World")]
    bought = (t.set_index("year")["net_kg"] / 1000).dropna().sort_values(ascending=False)
    if len(bought) < 2:
        return None
    if bought.index[0] != WAVE:
        return say("found_other", year=bought.index[0], tonnes=_tonnes(bought.iloc[0]))
    quota = flows.set_index("month")["import_t"].reindex(QUOTA[1:3]).sum(skipna=False)
    if pd.isna(quota):
        return None
    return say("found", tonnes=_tonnes(bought.iloc[0]), times=i18n.fmt_number(bought.iloc[0] / bought.iloc[1], 1),
               next=bought.index[1], share=ph.fmt_pct(quota / bought.iloc[0]))


def origins_text(yearly: pd.DataFrame) -> str:
    """The two countries that sold most of the 2019 imports, and their share by weight."""
    t = yearly[(yearly["flow"] == "import") & (yearly["year"] == WAVE)].set_index("partner")["net_kg"]
    if "World" not in t.index:
        return ""
    top = t.drop(["World", "Other"], errors="ignore").nlargest(2)
    return an.say("potato.analyses.zero_duty_2019", "origins", share=ph.fmt_pct(top.sum() / t["World"]),
                  names=i18n.join_names([i18n.country_name(n) for n in top.index]))


def quota_price_text(prices: pd.DataFrame) -> str:
    """The İzmir price in the quota's three months and in the month after."""
    p = prices.set_index("month")["try_kg"].reindex(QUOTA)
    if p.isna().any():
        return ""
    start, peak, end, after = (ph.fmt_number(v) for v in p)
    return an.say("potato.analyses.zero_duty_2019", "price_text", start=start, peak=peak, end=end, after=after)


def season_changes(pair: pd.DataFrame) -> pd.DataFrame:
    """The change of both average prices from one July-June season to the next, by the year the later one starts in.
    Only seasons with both prices in all twelve months count."""
    full = pair.dropna(subset=["potato_usd", "onion_usd"])
    by_season = full.groupby(season_start(pd.PeriodIndex(full["month"], freq="M"), SEASON_MONTH))
    mean = by_season[["potato_usd", "onion_usd"]].mean()[by_season.size() == 12]
    mean = mean.reindex(range(mean.index.min(), mean.index.max() + 1))
    change = (mean / mean.shift(1) - 1).dropna()
    return change.set_axis(["potato", "onion"], axis=1).rename_axis("year").reset_index()


def pair_found(pair: pd.DataFrame) -> str:
    """How often potato and onion moved the same way, and which one moves more."""
    say = lambda key, **values: an.say("potato.analyses.potato_and_onion", key, **values)  # noqa: E731
    c = season_changes(pair)
    same = int((np.sign(c["potato"]) == np.sign(c["onion"])).sum())
    share = same / len(c)
    answer = "found_mostly" if share >= 0.75 else "found_partly" if share > 0.6 else "found_no"
    typical = c[["potato", "onion"]].abs().median()
    parts = [say(answer, same=same, n=len(c), chance=round(len(c) / 2))]
    if typical["onion"] > typical["potato"]:
        parts.append(say("found_swing", onion=ph.fmt_pct(typical["onion"]), potato=ph.fmt_pct(typical["potato"])))
    return " ".join(parts)


def dearer_text(pair: pd.DataFrame) -> str:
    """The share of months in which a kilo of potatoes cost more than a kilo of onions."""
    both = pair.dropna(subset=["potato_usd", "onion_usd"])
    return an.say("potato.analyses.potato_and_onion", "dearer",
                  share=ph.fmt_pct((both["potato_usd"] > both["onion_usd"]).mean()))
