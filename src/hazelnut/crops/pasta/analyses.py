"""What the pasta analysis pages found."""

from __future__ import annotations

from math import comb

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import outlook_pages as op
from hazelnut.site import page_helpers as ph

BIG = 0.20  # a big yearly swing of the wheat price
FEW = 10  # calm years a sentence about them needs


def big_years(d: pd.DataFrame) -> list[int]:
    """The years in which durum wheat moved by at least BIG."""
    return d.loc[d["durum_change"].abs() >= BIG, "year"].astype(int).tolist()


def one_wave(years: list[int]) -> tuple[int, int] | None:
    """The first and last year of the longest run of at least three big years in a row."""
    runs = [(y, z) for y in years for z in years if z - y >= 2 and set(range(y, z + 1)) <= set(years)]
    return max(runs, key=lambda r: r[1] - r[0], default=None)


def correlation_text(d: pd.DataFrame) -> str:
    """The correlation of the yearly changes over all years, and without the years of big wheat swings."""
    d = d.dropna(subset=["pasta_change", "durum_change"])
    calm = d[d["durum_change"].abs() < BIG]
    r = lambda x: an.r_text(float(x["pasta_change"].corr(x["durum_change"])))  # noqa: E731
    return an.say("pasta.analyses.durum", "changes_foot", r=r(d), calm=r(calm), n=len(d))


def _chance(same: int, n: int) -> float:
    """How often ``n`` coin tosses give at least ``same`` heads."""
    return sum(comb(n, k) for k in range(same, n + 1)) / 2**n


def durum_found(d: pd.DataFrame) -> str | None:
    """Whether pasta moved with durum wheat: first in the years of big swings, then in the others."""
    d = d.dropna(subset=["pasta_change", "durum_change"])
    same = (d["pasta_change"] > 0) == (d["durum_change"] > 0)
    big = d["durum_change"].abs() >= BIG
    n, k = int(big.sum()), int(same[big].sum())
    calm, calm_same = int((~big).sum()), int(same[~big].sum())
    if n < 2 or calm < FEW:
        return None
    page = "pasta.analyses.durum"
    first = an.say(page, "found" if k == n else "found_some" if 2 * k > n else "found_not", n=n, k=k,
                   limit=ph.fmt_pct(BIG), years=i18n.join_names([str(y) for y in big_years(d)]))
    if wave := one_wave(big_years(d)):
        first += " " + an.say(page, "wave", first=wave[0], last=wave[1])
    second = an.say(page, "calm_same" if _chance(calm_same, calm) <= op.CLEAR else "calm_unclear", n=calm, k=calm_same)
    return f"{first} {second}"


def running_change(monthly: pd.DataFrame) -> tuple[int, int, float] | None:
    """(year, months, change) of pasta exports in the running year against the same months a year before; None
    if the last year is full."""
    m = monthly[(monthly["flow"] == "export") & (monthly["product"] == "pasta") & (monthly["partner"] == "World")]
    kg = m.set_index("month")["net_kg"].sort_index()
    year, months = int(kg.index[-1][:4]), int(kg.index[-1][5:])
    if months == 12:
        return None
    part = lambda y: kg.reindex([f"{y}-{k:02d}" for k in range(1, months + 1)]).sum(skipna=False)  # noqa: E731
    change = part(year) / part(year - 1) - 1
    return None if pd.isna(change) else (year, months, float(change))


def growth_found(yearly: pd.DataFrame, added: pd.DataFrame, monthly: pd.DataFrame) -> str:
    """How much exports grew, whether they still do, and the least that went to the large African buyers."""
    y = yearly.dropna(subset=["pasta_t"]).set_index("year")["pasta_t"]
    first, last, peak = y.index[0], y.index[-1], y.idxmax()
    page = "pasta.analyses.growth"
    text = [an.say(page, "found", first=ph.fmt_tonnes(y[first]), last=ph.fmt_tonnes(y[last]), first_year=first,
                   last_year=last)]
    text.append(an.say(page, "record") if peak == last else
                an.say(page, "peak", peak=ph.fmt_tonnes(y[peak]), peak_year=peak))
    if now := running_change(monthly):
        text.append(an.say(page, "now_more" if now[2] >= 0 else "now_less", year=now[0], months=now[1],
                           change=ph.fmt_pct(abs(now[2]))))
    grew = added[added["added_t"] > 0]
    if len(grew) > 2 and y[last] > y[first]:
        text.append(an.say(page, "africa", share=ph.fmt_pct(grew["added_t"].sum() / (y[last] - y[first])), n=len(grew),
                           last_year=last,
                           names=i18n.join_names([i18n.country_name(p) for p in grew["partner"][:2]])))
    return " ".join(text)


def rules_found(effects: pd.DataFrame) -> str:
    """How many of the wheat import rules were followed by an unusual year of pasta exports."""
    clear = int((effects["share_as_big"] <= op.CLEAR).sum())
    return an.say("pasta.analyses.wheat_rules", "found_some" if clear else "found_none", n=clear)
