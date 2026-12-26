"""Cherries: what their site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["cherry"]
SPEC = ct.TableSpec(
    price="wholesale",
    headline="cherry",
    farm="cherry",
    # 080920 held sour cherries too; since 2012 they have a code of their own, which is not used here.
    products={"080920": "cherry_fresh", "080929": "cherry_fresh"},
    top_export="cherry_fresh",
    top_import="cherry_fresh",
    fao_item="Cherries",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
MARKET_MONTHS = ("05", "06", "07", "08")
EVERY_YEAR = ("05", "06", "07")  # the months İzmir has a price for in every year


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The stored tables. İzmir's few cherries outside May to August are left out: only some years have them,
    at up to twice the price of the season."""
    tables = ct.load_store(slug, root, today)
    if "izmir" in tables:
        market = tables["izmir"]
        tables["izmir"] = market[market["date"].str[5:7].isin(MARKET_MONTHS)].reset_index(drop=True)
    return tables


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def _trade(tables: ct.Tables) -> pd.DataFrame:
    return ct.trade_monthly(tables, SPEC.products)


def season_values(tables: ct.Tables) -> pd.DataFrame:
    """Each season's exports (tonnes, dollars, dollars per kg) and İzmir's average price from May to July."""
    trade = _trade(tables)
    tonnes = ol.season_totals(ot.reported_tonnes(trade, "export", "cherry_fresh"), CROP.season_months)
    t = trade[(trade["flow"] == "export") & (trade["partner"] == "World")]
    t = t[t["month"].str[5:7].astype(int).isin(CROP.season_months)]
    out = tonnes[["year", "export_t"]].copy()
    out["usd"] = out["year"].map(t.groupby(t["month"].str[:4].astype(int))["usd"].sum(min_count=1))
    out["export_usd_kg"] = out["usd"] / (out["export_t"] * 1000)
    price = headline(tables)
    price = price[price["month"].str[5:7].isin(EVERY_YEAR)].dropna(subset=["usd_kg"])
    years = price.groupby(price["month"].str[:4].astype(int))["usd_kg"]
    out["izmir_usd_kg"] = out["year"].map(years.mean()[years.size() == len(EVERY_YEAR)])
    return out


def harvest_exports(tables: ct.Tables) -> pd.DataFrame:
    """Harvest and season exports by year, the exported share of the harvest, and both changes on the year before."""
    harvest = ct.production_by_year(tables, CROP, SPEC)[["year", "production_t", "estimate"]]
    out = season_values(tables)[["year", "export_t"]].merge(harvest, on="year").sort_values("year")
    after = out["year"].diff() == 1  # a missing year gives no change
    return out.assign(share=out["export_t"] / out["production_t"],
                      harvest_change=out["production_t"].pct_change().where(after),
                      export_change=out["export_t"].pct_change().where(after)).reset_index(drop=True)


def unit_values(tables: ct.Tables) -> pd.DataFrame:
    """Dollars per kilo of the season's months with real trade: the little sold out of season says nothing
    about the value."""
    trade = _trade(tables)
    in_season = trade["month"].str[5:7].astype(int).isin(CROP.season_months)
    return ct.unit_values(trade[in_season & (trade["net_kg"] >= SPEC.min_tonnes * 1000)])


NEEDS_HARVEST = ("faostat_crops", *PRICED, *TRADED)
BUILDERS = ct.core_builders(CROP, SPEC) | {
    "unit_values": (unit_values, TRADED),
    "season_values": (season_values, (*PRICED, *TRADED)),
    "harvest_exports": (harvest_exports, NEEDS_HARVEST),
}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The cherry harvest from the last harvests only. No page shows it (crop.yml, left_out)."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, _trade, PRICED, TRADED, ("export", "cherry_fresh"),
    (harvest_estimate, ("faostat_crops", *PRICED)), season_months=CROP.season_months)

SOURCES = ("izmir", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "cherry_fresh"),)
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
