"""What the tomato analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph

BEFORE, BAN = 2015, 2016  # the last year before Russia's ban, and its first
RUSSIA = "Russian Federation"
ONES = {1: "ini", 2: "sini", 3: "ünü", 4: "ünü", 5: "ini", 6: "sını", 7: "sini", 8: "ini", 9: "unu"}
TENS = {1: "unu", 2: "sini", 3: "unu", 4: "ını", 5: "sini", 6: "ını", 7: "ini", 8: "ini", 9: "ını"}


def part_of(share: float) -> str:
    """A share as the object of a sentence: "62%", in Turkish "%62'sini"."""
    text, n = ph.fmt_pct(share), round(share * 100)
    if i18n.LANG != "tr":
        return text
    return f"{text}'{ONES.get(n % 10) or TENS.get(n // 10 % 10) or 'ünü'}"  # yüz'ünü


def farm_to_export_found(shares: pd.DataFrame) -> str:
    """The farm price beside the other two in the first and last full year, and the lowest year between."""
    d = shares.sort_values("year")
    first, last, low = d.iloc[0], d.iloc[-1], d.loc[d["of_market"].idxmin()]
    say = lambda key, **values: an.say("tomato.analyses.farm_to_export", key, **values)  # noqa: E731
    years = {"year": int(last["year"]), "first": int(first["year"])}
    parts = [say("found", **years, market=ph.fmt_pct(last["of_market"]), first_market=ph.fmt_pct(first["of_market"]))]
    if low["year"] not in years.values():
        parts.append(say("found_low", year=int(low["year"]), market=ph.fmt_pct(low["of_market"])))
    parts.append(say("found_export", export=ph.fmt_pct(last["of_export"]), first_export=ph.fmt_pct(first["of_export"])))
    return " ".join(parts)


def new_buyers(trade: pd.DataFrame) -> list[str] | None:
    """The three countries whose fresh tomato purchases rose most in the ban's first year; None unless they
    took over half of what all countries but Russia added. A country outside a year's ten largest is unknown."""
    t = trade[(trade["flow"] == "export") & (trade["product"] == "tomato_fresh") & trade["year"].isin([BEFORE, BAN])]
    kg = t.pivot_table(index="partner", columns="year", values="net_kg").reindex(columns=[BEFORE, BAN])
    if not {"World", RUSSIA} <= set(kg.index):
        return None
    added = kg.loc["World", BAN] - (kg.loc["World", BEFORE] - kg.loc[RUSSIA, BEFORE])
    rise = (kg[BAN] - kg[BEFORE]).drop(["World", RUSSIA, "Other"], errors="ignore").nlargest(3)
    return list(rise.index) if len(rise) == 3 and added > 0 and rise.sum() > added / 2 else None


def russian_ban_found(yearly: pd.DataFrame, trade: pd.DataFrame) -> str | None:
    """Russia's part before the ban and in the last year, who took its place, and the first ban year's weight
    and dollars. None if the years are not there, or if the numbers no longer say "others filled most of it"."""
    d = yearly.set_index("year")
    if not {BEFORE, BAN} <= set(d.index) or pd.isna(d.loc[BEFORE, "russia_t"]) or pd.notna(d.loc[BAN, "russia_t"]):
        return None
    before, ban, last = d.loc[BEFORE], d.loc[BAN], d.iloc[-1]
    weight, value = ban["total_t"] / before["total_t"] - 1, ban["usd"] / before["usd"] - 1
    if weight >= 0 or value >= 0:
        return None
    say = lambda key, **values: an.say("tomato.analyses.russian_ban", key, **values)  # noqa: E731
    parts = [say("found", share=part_of(before["russia_t"] / before["total_t"]))]
    if names := new_buyers(trade):
        parts.append(say("found_buyers", names=i18n.join_names([i18n.country_name(n) for n in names])))
    parts.append(say("found_total", weight=ph.fmt_pct(-weight), value=ph.fmt_pct(-value)))
    if pd.notna(last["russia_t"]):
        parts.append(say("found_now", year=int(d.index[-1]), share=ph.fmt_pct(last["russia_t"] / last["total_t"])))
    return " ".join(parts)
