"""What the onion analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph

BAN = "2022-11"  # banned on 24 November 2022; the reopening was reported on 23 October 2023
SHUT = pd.period_range("2022-12", "2023-09", freq="M")  # the full months between
YEARS_BEFORE = 5
WAVE_T = 10_000  # tonnes a year
DUTY_CUTS = (2019, 2026)  # the years the import duty was cut from 49.5%
DUTY_FREE = ("2019-01", "2019-04", "2019-05")  # its first and last month, and the month after


def _tonnes(value: float) -> str:
    return ph.fmt_tonnes(round(value, -2))


def below_before(prices: pd.DataFrame, column: str) -> int | None:
    """In how many of the ban's full months the price was below November 2022's. None if a month is missing."""
    p = prices.set_index("month")[column].reindex([BAN, *SHUT.astype(str)])
    return None if p.isna().any() else int((p.iloc[1:] < p.iloc[0]).sum())


def same_months(flows: pd.DataFrame) -> pd.Series | None:
    """Exports in the ban's months and in the same months of the five years before, tonnes by first year."""
    sold = flows.set_index("month")["export_t"]
    total = {year: sold.reindex((SHUT - 12 * (SHUT[0].year - year)).astype(str)).sum(skipna=False)
             for year in range(SHUT[0].year - YEARS_BEFORE, SHUT[0].year + 1)}
    return None if pd.isna(list(total.values())).any() else pd.Series(total)


def ban_found(flows: pd.DataFrame, prices: pd.DataFrame) -> str | None:
    """Whether the price fell after the ban, and how much less was exported. None if a month is missing."""
    lira, dollars, sold = below_before(prices, "try_kg"), below_before(prices, "usd_kg"), same_months(flows)
    if lira is None or dollars is None or sold is None:
        return None
    say = lambda key, **values: an.say("onion.analyses.export_ban", key, **values)  # noqa: E731
    if lira == dollars == 0:
        usd = prices.set_index("month")["usd_kg"]
        closest = usd.reindex(SHUT.astype(str)).idxmin()
        price = say("found_above", month=i18n.month_label(closest), gap=i18n.fmt_pct(usd[closest] / usd[BAN] - 1, 1))
    else:
        price = say("found_mixed", lira=lira, dollars=dollars, months=len(SHUT))
    before, during = sold.iloc[:-1], sold.iloc[-1]
    by_month = flows.set_index("month")["export_t"].reindex(SHUT.astype(str))
    peak = say("found_peak", month=i18n.month_label(by_month.idxmax()), tonnes=_tonnes(by_month.max()))
    gap = during / before.mean() - 1
    if gap >= 0:
        return f"{price} {say('found_no_fall', exported=_tonnes(during))} {peak}"
    key = "found_exports_least" if during < before.min() else "found_exports"
    return f"{price} {say(key, exported=_tonnes(during), gap=ph.fmt_pct(-gap))} {peak}"


def bought_by_year(flows: pd.DataFrame) -> pd.Series:
    return flows.groupby(flows["month"].str[:4].astype(int))["import_t"].sum()


def waves(flows: pd.DataFrame) -> pd.Series:
    """The years that bought more than 10,000 tonnes abroad."""
    bought = bought_by_year(flows)
    return bought[bought > WAVE_T]


def falls_without_wave(crop: pd.Series, big: pd.Series, first: int) -> list[int]:
    """The years whose harvest fell more than in 2018 while neither that year nor the next had large imports."""
    change = crop / crop.shift(1).where(crop.index.to_series().diff() == 1) - 1
    return [y for y in change[change < change[2018]].index if y >= first and not {y, y + 1} & set(big.index)]


def waves_found(flows: pd.DataFrame, harvest: pd.DataFrame) -> str:
    """The years with large imports, and what they had in common if they are the two years of the duty cuts."""
    say = lambda key, **values: an.say("onion.analyses.import_waves", key, **values)  # noqa: E731
    big, first, last = waves(flows), int(flows["month"].min()[:4]), flows["month"].max()
    if big.empty:
        return say("found_none", first=first)
    unfinished = int(last[:4]) if last[5:] != "12" else None
    named = [say("year_so_far" if y == unfinished else "year", year=y, tonnes=_tonnes(v), month=i18n.month_label(last))
             for y, v in big.items()]
    parts = [say("found", first=first, n=len(big), years=i18n.join_names(named))]
    rest = bought_by_year(flows).drop(big.index)
    if not rest.empty:
        parts.append(say("found_next", year=rest.idxmax(), tonnes=_tonnes(rest.max())))
    crop = harvest.set_index("year")["production_t"].sort_index()
    falls = {y: crop.get(y, float("nan")) / crop.get(y - 1, float("nan")) - 1 for y in (2018, 2026)}
    if tuple(big.index) == DUTY_CUTS:
        parts.append(say("found_duty"))
        if all(v < 0 for v in falls.values()):
            parts.append(say("found_harvest", fall_2018=ph.fmt_pct(-falls[2018]), fall_2026=ph.fmt_pct(-falls[2026])))
            if others := falls_without_wave(crop, big, first):
                parts.append(say("found_harvest_alone", years=i18n.join_names([str(y) for y in others])))
    return " ".join(parts)


def origins_text(trade: pd.DataFrame) -> str:
    """The two countries that sold most of the 2019 imports, and their share by weight."""
    t = trade[(trade["flow"] == "import") & (trade["year"] == DUTY_CUTS[0])].set_index("partner")["net_kg"]
    if "World" not in t.index:
        return ""
    top = t.drop(["World", "Other"], errors="ignore").nlargest(2)
    return an.say("onion.analyses.import_waves", "origins", names=i18n.join_names([i18n.country_name(n) for n in top.index]),
                  share=ph.fmt_pct(top.sum() / t["World"]))


def duty_free_price_text(prices: pd.DataFrame) -> str:
    """The İzmir price in the first and the last month of the zero duty of 2019, and in the month after."""
    p = prices.set_index("month")["try_kg"].reindex(DUTY_FREE)
    if p.isna().any():
        return ""
    return an.say("onion.analyses.import_waves", "price_text", start=ph.fmt_number(p.iloc[0]), end=ph.fmt_number(p.iloc[1]),
                  after=ph.fmt_number(p.iloc[2]))
