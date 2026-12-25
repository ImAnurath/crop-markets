"""What the tomato analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph

BEFORE, BAN = 2015, 2016  # the last year before Russia's ban, and its first


def farm_to_export_found(shares: pd.DataFrame) -> str:
    """The farmer's part in the first and the last full year."""
    d = shares.sort_values("year")
    first, last = d.iloc[0], d.iloc[-1]
    return an.say("tomato.analyses.farm_to_export", "found", year=int(last["year"]), first=int(first["year"]),
                  market=ph.fmt_pct(last["of_market"]), export=ph.fmt_pct(last["of_export"]),
                  first_market=ph.fmt_pct(first["of_market"]), first_export=ph.fmt_pct(first["of_export"]))


def russian_ban_found(yearly: pd.DataFrame) -> str | None:
    """Russia's part before the ban and in the last year, and the first ban year's weight and dollars.
    None if the years are not there, or if the numbers no longer say "others filled most of it"."""
    d = yearly.set_index("year")
    if not {BEFORE, BAN} <= set(d.index) or pd.isna(d.loc[BEFORE, "russia_t"]) or pd.notna(d.loc[BAN, "russia_t"]):
        return None
    before, ban, last = d.loc[BEFORE], d.loc[BAN], d.iloc[-1]
    weight, value = ban["total_t"] / before["total_t"] - 1, ban["usd"] / before["usd"] - 1
    if weight >= 0 or value >= 0:
        return None
    text = an.say("tomato.analyses.russian_ban", "found", share=ph.fmt_pct(before["russia_t"] / before["total_t"]),
                  weight=ph.fmt_pct(-weight), value=ph.fmt_pct(-value))
    if pd.isna(last["russia_t"]):
        return text
    return text + " " + an.say("tomato.analyses.russian_ban", "found_now", year=int(d.index[-1]),
                               share=ph.fmt_pct(last["russia_t"] / last["total_t"]))
