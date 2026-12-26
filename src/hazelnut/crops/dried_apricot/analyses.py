"""What the dried apricot analysis pages found."""

from __future__ import annotations

from html import escape

import pandas as pd

from hazelnut.crops import folders
from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import t

POOR_HARVESTS = (2006, 2010)  # poor harvests without a fall like after the frosts
FROSTS = (2014, 2025)  # the spring frosts; the season that starts in August of the year follows
TURKEY, UZBEKISTAN = "Türkiye", "Uzbekistan"
STOCK_URL = ("https://www.ekonomigazetesi.com/sehirler/kuru-kayisi-ihracatinda-yaklasik-35-bin-tonluk-stok-"
             "gecis-donemi-icin-can-simidi-olacak-56183")


def frost_found(seasons: pd.DataFrame) -> str | None:
    """The change of weight, dollars and dollars per kg in the season after each frost. None if a season is
    missing, or if the numbers no longer say "less weight, dollars fell less, each kilogram worth more, and no other
    season fell as much"."""
    d = seasons.set_index("year").sort_index()
    falls = -d["exported_t"].pct_change()
    if not set(POOR_HARVESTS) <= set(falls.index[falls > 0]) or not {*FROSTS} <= set(d.index):
        return None
    if falls.drop(list(FROSTS)).max() >= falls[list(FROSTS)].min() / 2:
        return None
    values = {f"weight_{year}": ph.fmt_pct(falls[year]) for year in POOR_HARVESTS}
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


def exporters() -> pd.DataFrame:
    """The exporters' associations' own figures, copied by hand from the reports they link to."""
    return pd.read_csv(folders()["dried-apricot"] / "exporters.csv")


def exporters_html() -> str:
    """Where the exporters' own figures can be read."""
    k = "dried-apricot.analyses.frost"
    urls = dict(zip(("season", "2025", "2026"), exporters()["source_url"].unique()))
    links = ", ".join(f'<a href="{escape(url)}">{escape(t(f"{k}.report_{name}"))}</a>' for name, url in urls.items())
    return f'<p class="foot">{escape(t(f"{k}.exporters"), quote=False)} {links}</p>'


def stock_html() -> str:
    """The carried-over stock, with its source: why exports did not stop after a lost harvest."""
    return (f'<p class="foot">{escape(t("dried-apricot.analyses.frost.stock"), quote=False)} '
            f'(<a href="{escape(STOCK_URL)}">{escape(t("core.source"))}</a>)</p>')


def world_share_found(shares: pd.DataFrame, wider: pd.DataFrame) -> str | None:
    """Turkey's share of the reported exports in the last two years, the first one also with the sellers that do
    not report, and Uzbekistan's weight. None if a figure is missing or the share did not fall."""
    d = shares.set_index(["year", "partner"])
    years = sorted(shares["year"].unique())[-2:]
    if len(years) < 2 or not all((y, c) in d.index for y in years for c in (TURKEY, UZBEKISTAN)):
        return None
    (before, now), (uz_before, uz_now) = ([d.loc[(y, c)] for y in years] for c in (TURKEY, UZBEKISTAN))
    wide = wider[wider["year"] == years[0]]
    if wide.empty or now["share"] >= before["share"] or now["weight_share"] >= before["weight_share"]:
        return None
    return an.say("dried-apricot.analyses.world_share", "found", year=int(years[1]), before=int(years[0]),
                  share=ph.fmt_pct(now["share"]), share_before=ph.fmt_pct(before["share"]),
                  weight=ph.fmt_pct(now["weight_share"]), weight_before=ph.fmt_pct(before["weight_share"]),
                  wide_share=ph.fmt_pct(wide["share"].iloc[0]), wide_weight=ph.fmt_pct(wide["weight_share"].iloc[0]),
                  uzbek=ph.fmt_tonnes(uz_now["net_kg"] / 1000), uzbek_before=ph.fmt_tonnes(uz_before["net_kg"] / 1000))
