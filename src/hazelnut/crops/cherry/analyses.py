"""What the cherry analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph

FROST = 2025  # the harvest that followed the big frost
LOCAL_FROSTS = (2014, 2016, 2021)  # frosts that hurt cherries in some places (events.csv)


def ordinary_changes(d: pd.DataFrame) -> pd.DataFrame:
    """The yearly changes without the frost year and the jump back after it: they are so large that the
    two alone would draw the line."""
    return d[~d["year"].isin([FROST, FROST + 1])].dropna(subset=["harvest_change", "export_change"])


def frost_found(d: pd.DataFrame) -> str | None:
    """The frost harvest and its exports against the year before, then the season after. None if a year is
    missing or the numbers no longer say that both fell."""
    y = d.set_index("year")
    if not {FROST - 1, FROST} <= set(y.index) or not (y.loc[FROST, ["harvest_change", "export_change"]] < 0).all():
        return None
    say = lambda key, **values: an.say("cherry.analyses.frost_2025", key, **values)  # noqa: E731
    text = say("found", harvest=ph.fmt_pct(-y.loc[FROST, "harvest_change"]), exports=ph.fmt_pct(-y.loc[FROST, "export_change"]))
    if FROST + 1 in y.index:
        before, after = y.loc[FROST - 1, "export_t"], y.loc[FROST + 1, "export_t"]
        text += " " + say("found_back" if after >= before else "found_not_back", year=FROST + 1,
                          exports=ph.fmt_tonnes(after), before=ph.fmt_tonnes(before))
    return text


def prices_found(seasons: pd.DataFrame) -> str | None:
    """The market price and the export value in the frost season against the season before."""
    y = seasons.set_index("year")
    if not {FROST - 1, FROST} <= set(y.index):
        return None
    now, before = y.loc[FROST], y.loc[FROST - 1]
    return an.say("cherry.analyses.frost_2025", "prices_sub", market=ph.fmt_usd(now["izmir_usd_kg"]),
                  market_before=ph.fmt_usd(before["izmir_usd_kg"]), value=ph.fmt_usd(now["export_usd_kg"]),
                  value_before=ph.fmt_usd(before["export_usd_kg"]))


def local_frosts(d: pd.DataFrame) -> tuple[str, str] | tuple[None, None]:
    """How exports changed in the years of the smaller frosts, beside the size of an ordinary yearly change:
    the panel's title and text."""
    changes = ordinary_changes(d).set_index("year")["export_change"]
    if not set(LOCAL_FROSTS) <= set(changes.index):
        return None, None
    say = lambda key, **values: an.say("cherry.analyses.frost_2025", key, **values)  # noqa: E731
    others = changes.drop(list(LOCAL_FROSTS)).abs()
    each = [say("local_year", year=y, change=i18n.fmt_pct(changes[y], signed=True)) for y in LOCAL_FROSTS]
    usual = all(abs(changes[y]) <= others.max() for y in LOCAL_FROSTS)
    text = say("local_sub", years=i18n.join_names(each)) + " " + say(
        "local_usual" if usual else "local_large", usual=ph.fmt_pct(others.median()))
    return say("local_title" if usual else "local_title_large"), text


def weakest_link(changes: pd.DataFrame) -> float:
    """The correlation of the two changes, without the year that carries it most."""
    link = lambda c: float(c["harvest_change"].corr(c["export_change"]))  # noqa: E731
    without = [link(changes[changes["year"] != y]) for y in changes["year"]]
    return min(without) if link(changes) > 0 else max(without)


def together(changes: pd.DataFrame) -> tuple[int, float]:
    """In how many years harvest and exports moved the same way, and how many chance would give."""
    h, e = changes["harvest_change"] > 0, changes["export_change"] > 0
    n = len(changes)
    return int((h == e).sum()), float((h.sum() * e.sum() + (~h).sum() * (~e).sum()) / n)


def harvest_found(d: pd.DataFrame) -> str:
    """Whether exports follow the harvest from year to year, then the newest year if its harvest is a record
    and its exports are not."""
    changes = ordinary_changes(d)
    say = lambda key, **values: an.say("cherry.analyses.harvest_and_exports", key, **values)  # noqa: E731
    same, _ = together(changes)
    r = weakest_link(changes)
    strength = an.strength(r) if r > 0 else "none"
    text = say(f"found_{strength}", share=ph.fmt_pct(same / len(changes)))
    last, before = d.iloc[-1], d.iloc[:-1]
    if last["production_t"] > before["production_t"].max() and last["export_t"] < before["export_t"].max():
        best = before.loc[before["export_t"].idxmax()]
        text += " " + say("found_record_estimate" if last["estimate"] else "found_record", year=int(last["year"]),
                          gap=ph.fmt_pct(1 - last["export_t"] / best["export_t"]), best=int(best["year"]))
    return text


def scatter_text(d: pd.DataFrame) -> str:
    changes = ordinary_changes(d)
    same, chance = together(changes)
    r = float(changes["harvest_change"].corr(changes["export_change"]))
    return an.say("cherry.analyses.harvest_and_exports", "scatter_sub", n=len(changes), same=same,
                  chance=round(chance), r=an.r_text(r), frost=FROST, next=FROST + 1)


def share_text(d: pd.DataFrame) -> str:
    """The lowest and highest exported share without the frost year, then the frost year's."""
    y = d.set_index("year")["share"]
    usual = y.drop(FROST, errors="ignore")
    text = an.say("cherry.analyses.harvest_and_exports", "share_sub", low=ph.fmt_pct(usual.min()), high=ph.fmt_pct(usual.max()))
    if FROST in y.index:
        text += " " + an.say("cherry.analyses.harvest_and_exports", "share_frost", year=FROST, share=ph.fmt_pct(y[FROST]))
    return text
