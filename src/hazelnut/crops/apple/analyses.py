"""What the apple analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.crops.apple.data import APPLES_PER_KG, CONCENTRATE_RANGE
from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.outlook_pages import CLEAR

FROST = 2025  # the harvest that followed the frost


def frost_found(trade: pd.DataFrame, harvests: pd.DataFrame) -> str | None:
    """The frost harvest, its exports and its price against the year before, and where the falls started
    from. None if a season is missing, or
    if the numbers no longer say that the harvest and both exports fell."""
    d = trade.set_index("year")[["fresh_t", "juice_t"]].join(
        harvests.set_index("year")[["production_t", "season_avg_usd"]])
    if not {FROST - 1, FROST} <= set(d.index):
        return None
    change = d.loc[FROST] / d.loc[FROST - 1] - 1
    falls = change[["production_t", "fresh_t", "juice_t"]]
    if not (falls < 0).all():  # also when one is unknown
        return None
    text = an.say("apple.analyses.frost_2025", "found", harvest=ph.fmt_pct(-change["production_t"]),
                  fresh=ph.fmt_pct(-change["fresh_t"]), juice=ph.fmt_pct(-change["juice_t"]))
    if change["season_avg_usd"] > 0:
        text += " " + an.say("apple.analyses.frost_2025", "found_price", price=ph.fmt_pct(change["season_avg_usd"]))
    if FROST - 2 in d.index and d.loc[FROST - 1, "fresh_t"] < d.loc[FROST - 2, "fresh_t"]:
        before = 1 - d.loc[FROST - 1, "fresh_t"] / d.loc[FROST - 2, "fresh_t"]
        text += " " + an.say("apple.analyses.frost_2025", "found_before", fresh=ph.fmt_pct(before))
    past = d.loc[d.index < FROST, "juice_t"]
    if len(past) > 1 and past.idxmax() == FROST - 1:
        text += " " + an.say("apple.analyses.frost_2025", "found_record")
    return text


def frost_compared(effects: pd.DataFrame) -> str:
    """Why the lower charts can say something else than the finding."""
    swings = " " + an.say("apple.analyses.frost_2025", "swings") if (effects["share_as_big"] > CLEAR).all() else ""
    return an.say("apple.analyses.frost_2025", "compared") + swings


def harvest_use_found(use: pd.DataFrame, trade: pd.DataFrame) -> str:
    """The parts of the last harvest, and how much juice was bought beside the juice sold."""
    last = use.sort_values("year").iloc[-1]
    juice = trade.set_index("year").loc[last["year"]]
    say = lambda key, **values: an.say("apple.analyses.harvest_use", key, **values)
    if last["juice"] <= 0:
        return say("found_net_import", year=int(last["year"]), fresh=ph.fmt_pct(last["fresh"]))
    parts = {part: ph.fmt_pct(last[part]) for part in ("fresh", "juice", "rest")}
    ratio = ph.fmt_pct(juice["juice_import_t"] / juice["juice_t"])
    return say("found", year=int(last["year"]), **parts) + " " + say("found_import", ratio=ratio)


def factor_text() -> str:
    """The kilos of apples assumed in a kilo of juice."""
    return an.say("apple.analyses.harvest_use", "factor",
                  **{kind: i18n.fmt_number(kilos, 1) for kind, kilos in APPLES_PER_KG.items()})


def juice_range(use: pd.DataFrame) -> str:
    """How far the last harvest's juice part moves with the assumed kilos, and without taking off imports."""
    last = use.sort_values("year").iloc[-1]
    low, high = CONCENTRATE_RANGE
    return an.say("apple.analyses.harvest_use", "range", few=low, many=high, low=ph.fmt_pct(last["juice_low"]),
                  high=i18n.fmt_number(100 * last["juice_high"], 0), gross=ph.fmt_pct(last["juice_gross"]))
