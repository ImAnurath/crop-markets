"""What the lemon analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.seasons import label_of_start

RULE = 2020  # permits from 7 April to 7 August 2020
RULE_MONTHS = ("04", "05", "06", "07")
BEFORE_RULE = ("09", "10", "11", "12", "01", "02", "03")  # the season's months before it
YEARS_BEFORE = 5
FROST = 2025  # the harvest after the frosts of February and April 2025; its season is 2025/26
DUTY_CUT = 2026  # 10% instead of 54% from 12 March to 31 July 2026


def _tonnes(value: float) -> str:
    return ph.fmt_tonnes(round(value, -2))


def rule_months(flows: pd.DataFrame) -> pd.DataFrame:
    """Exports from April to July of each year, tonnes; only years with all four months."""
    d = flows[flows["month"].str[5:].isin(RULE_MONTHS)].dropna(subset=["export_t"])
    by_year = d.groupby(d["month"].str[:4].astype(int))["export_t"]
    return by_year.sum()[by_year.size() == len(RULE_MONTHS)].rename_axis("year").reset_index()


def _before(sold: pd.Series) -> pd.Series | None:
    """The five years before the rule. None if one of them or the rule's year is missing."""
    years = range(RULE - YEARS_BEFORE, RULE + 1)
    return sold.loc[RULE - YEARS_BEFORE:RULE - 1] if set(years) <= set(sold.index) else None


def permit_found(flows: pd.DataFrame) -> str | None:
    """Exports in the rule's months against the five years before, then the first full month after it."""
    sold = rule_months(flows).set_index("year")["export_t"]
    before = _before(sold)
    if before is None:
        return None
    say = lambda key, **values: an.say("lemon.analyses.permit_2020", key, **values)  # noqa: E731
    now, gap = sold[RULE], sold[RULE] / before.mean() - 1
    if gap >= 0:
        text = say("found_no_fall", exported=_tonnes(now))
    else:
        key = "found_least" if now == sold.min() else "found_less"
        text = say(key, exported=_tonnes(now), gap=ph.fmt_pct(-gap), first=int(sold.index.min()))
    september = flows[flows["month"].str[5:] == "09"].set_index("month")["export_t"].rename(lambda m: int(m[:4])).dropna()
    earlier = _before(september)
    if earlier is not None:
        text += " " + say("found_after", tonnes=_tonnes(september[RULE]), average=_tonnes(earlier.mean()))
    return text


def weak_before(flows: pd.DataFrame) -> str | None:
    """How the season's exports before the rule compare with the average of the five seasons before. The season just
    before had the largest exports of all in these months, so it alone would make the fall look larger."""
    sold = flows.set_index("month")["export_t"]
    total = [sold.reindex([f"{y - (int(m) >= 9)}-{m}" for m in BEFORE_RULE]).sum(skipna=False)
             for y in range(RULE - YEARS_BEFORE, RULE + 1)]
    average = sum(total[:-1]) / YEARS_BEFORE
    if pd.isna(total).any() or total[-1] >= average:
        return None
    return an.say("lemon.analyses.permit_2020", "weak_before", gap=ph.fmt_pct(1 - total[-1] / average))


def frost_found(seasons: pd.DataFrame) -> str | None:
    """Harvest, exports and what they earned in the season after the frosts, against the season before. None if a
    season is missing or the harvest and the exports did not both fall."""
    y = seasons.set_index("year")
    if not {FROST - 1, FROST} <= set(y.index) or not (y.loc[FROST, ["harvest_change", "export_change"]] < 0).all():
        return None
    now, before = y.loc[FROST], y.loc[FROST - 1]
    earned = now["usd"] / before["usd"] - 1
    say = lambda key, **values: an.say("lemon.analyses.frost_2025", key, **values)  # noqa: E731
    return " ".join([
        say("found", harvest=ph.fmt_pct(-now["harvest_change"]), exports=ph.fmt_pct(-now["export_change"])),
        say("found_earned_more" if earned >= 0 else "found_earned_less", earned=ph.fmt_pct(abs(earned)),
            value=ph.fmt_usd(now["export_usd_kg"]), before=ph.fmt_usd(before["export_usd_kg"]))])


def next_harvest(production: pd.DataFrame) -> str | None:
    """The harvest after the frost year's."""
    y = production.set_index("year")
    if not {FROST, FROST + 1} <= set(y.index):
        return None
    now, change = y.loc[FROST + 1], y.loc[FROST + 1, "production_t"] / y.loc[FROST, "production_t"] - 1
    return an.say("lemon.analyses.frost_2025", "next_estimate" if now["estimate"] else "next_final", year=FROST + 1,
                  tonnes=_tonnes(now["production_t"]), change=i18n.fmt_pct(change, signed=True))


def price_now(prices: pd.DataFrame) -> str | None:
    """The newest İzmir price against the same month a year before, in lira."""
    p = prices.dropna(subset=["try_kg"]).set_index("month")["try_kg"]
    last = p.index[-1]
    year_ago = f"{int(last[:4]) - 1}{last[4:]}"
    if year_ago not in p.index:
        return None
    change = p[last] / p[year_ago] - 1
    return an.say("lemon.analyses.frost_2025", "price_down" if change < 0 else "price_up", month=i18n.month_label(last),
                  price=ph.fmt_number(p[last]), gap=ph.fmt_pct(abs(change)))


def shrunk(seasons: pd.DataFrame) -> tuple[list[int], list[int], float]:
    """The seasons with a smaller harvest than the one before; those of them in which exports fell and a kilo earned
    more dollars; and how many of these chance would give."""
    d = seasons.dropna(subset=["harvest_change", "export_change", "value_change"]).set_index("year")
    less_but_dearer = (d["export_change"] < 0) & (d["value_change"] > 0)
    falls = d["harvest_change"] < 0
    return list(d.index[falls]), list(d.index[falls & less_but_dearer]), float(falls.sum() * less_but_dearer.mean())


def shrunk_text(seasons: pd.DataFrame) -> str | None:
    falls, dearer, chance = shrunk(seasons)
    if not falls:
        return None
    say = lambda key, **values: an.say("lemon.analyses.frost_2025", key, **values)  # noqa: E731
    text = say("falls_sub", n=len(falls), k=len(dearer), chance=round(chance), first=int(seasons["year"].min()))
    change = seasons.set_index("year")["harvest_change"]
    others = [say("falls_year", season=label_of_start(y), change=i18n.fmt_pct(change[y], 1, signed=True))
              for y in falls if y not in dearer]
    return text + (" " + say("falls_except", seasons=i18n.join_names(others)) if others else "")


def imports_text(flows: pd.DataFrame) -> str | None:
    """Imports from April to July under the lower duty, and in the same months a year before."""
    d = flows[flows["month"].str[5:].isin(RULE_MONTHS)]
    bought = d.groupby(d["month"].str[:4].astype(int))["import_t"].sum(min_count=len(RULE_MONTHS))
    if bought.reindex([DUTY_CUT - 1, DUTY_CUT]).isna().any():
        return None
    return an.say("lemon.analyses.frost_2025", "imports_sub", now=ph.fmt_tonnes(round(bought[DUTY_CUT], -1)),
                  before=ph.fmt_tonnes(round(bought[DUTY_CUT - 1], -1)))
