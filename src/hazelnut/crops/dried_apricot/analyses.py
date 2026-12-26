"""What the dried apricot analysis pages found."""

from __future__ import annotations

from html import escape

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import t

FROSTS = (2014, 2025)  # the spring frosts; the season that starts in August of the year follows
TURKEY, UZBEKISTAN = "Türkiye", "Uzbekistan"
STOCK_URL = ("https://www.ekonomigazetesi.com/sehirler/kuru-kayisi-ihracatinda-yaklasik-35-bin-tonluk-stok-"
             "gecis-donemi-icin-can-simidi-olacak-56183")


def frost_found(seasons: pd.DataFrame) -> str | None:
    """The change of weight, dollars and dollars per kg in the season after each frost. None if a season is
    missing, or if the numbers no longer say "less weight, dollars fell less, each kilogram worth more"."""
    d = seasons.set_index("year")
    values = {}
    for frost in FROSTS:
        if not {frost - 1, frost} <= set(d.index):
            return None
        change = d.loc[frost] / d.loc[frost - 1] - 1
        weight, dollars, kilo = change["exported_t"], change["export_usd"], change["usd_kg"]
        if not (weight < dollars < 0 < kilo):
            return None
        values |= {f"weight_{frost}": ph.fmt_pct(-weight), f"dollars_{frost}": ph.fmt_pct(-dollars),
                   f"kilo_{frost}": ph.fmt_pct(kilo)}
    return an.say("dried-apricot.analyses.frost", "found", **values)


def harvest_note(harvest: pd.DataFrame) -> str:
    """What the harvest counts, and that its last figure is an estimate if it is one."""
    last = harvest.iloc[-1]
    note = an.say("dried-apricot.analyses.frost", "harvest_sub")
    return note + (" " + an.say("dried-apricot.analyses.frost", "harvest_estimate", year=int(last["year"])) if last["estimate"] else "")


def stock_html() -> str:
    """The carried-over stock, with its source: why exports did not stop after a lost harvest."""
    return (f'<p class="foot">{escape(t("dried-apricot.analyses.frost.stock"), quote=False)} '
            f'(<a href="{escape(STOCK_URL)}">{escape(t("core.source"))}</a>)</p>')


def world_share_found(shares: pd.DataFrame) -> str | None:
    """Turkey's share of the reported exports in the last two years, and Uzbekistan's weight."""
    d = shares.set_index(["year", "partner"])
    years = sorted(shares["year"].unique())[-2:]
    if len(years) < 2 or not all((y, c) in d.index for y in years for c in (TURKEY, UZBEKISTAN)):
        return None
    (before, now), (uz_before, uz_now) = ([d.loc[(y, c)] for y in years] for c in (TURKEY, UZBEKISTAN))
    return an.say("dried-apricot.analyses.world_share", "found", year=int(years[1]), before=int(years[0]),
                  share=ph.fmt_pct(now["share"]), share_before=ph.fmt_pct(before["share"]),
                  weight=ph.fmt_pct(now["weight_share"]), weight_before=ph.fmt_pct(before["weight_share"]),
                  uzbek=ph.fmt_tonnes(uz_now["net_kg"] / 1000), uzbek_before=ph.fmt_tonnes(uz_before["net_kg"] / 1000))
