"""Potatoes: what their site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import izmir, store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["potato"]
SPEC = ct.TableSpec(
    price="wholesale",
    headline="potato",
    farm="potato",
    products={"0701": "potato"},  # fresh or chilled, seed potatoes (0701.10) included; frozen ones are 0710 and 2004
    top_export="potato",
    top_import="potato",
    fao_item="Potatoes",
    min_tonnes=100,  # a few trucks are no border value: 12.5 t left in July 2026, at $1.53 per kg
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
# The one market name listed in every year since 2005. The others cannot fill its gap of March to June 2025: they are
# cheaper, by 4% in the months before it and by a third after it, so any join would make a jump (the crop's test).
# The yearly files say PATATES from 2006 to 2021 where the market's own service (openapi.izmir.bel.tr) says
# PATATES DİĞER, "other potatoes": 3 of 3 days, looked up on 27 December 2026.
MAIN = "PATATES CALMA"


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The stored tables with one market name for the price, and the onion prices of the same market."""
    tables = ct.load_store(slug, root, today)
    if "izmir" in tables:
        market = tables["izmir"]
        tables["izmir"] = market[market["name"] == MAIN].reset_index(drop=True)
    if "izmir" in (onion := ct.load_store("onion", root, today)):
        tables["onion_izmir"] = onion["izmir"]
    return tables


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def flows_monthly(tables: ct.Tables) -> pd.DataFrame:
    """Potatoes sold and bought abroad, tonnes by month. A month without a row or a weight is empty, not zero."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[t["partner"] == "World"]
    kg = t.pivot_table(index="month", columns="flow", values="net_kg").reindex(columns=["export", "import"])
    kg = kg.where(kg > 0)
    months = pd.period_range(kg.index.min(), kg.index.max(), freq="M").astype(str)
    return (kg / 1000).reindex(months).set_axis(["export_t", "import_t"], axis=1).rename_axis("month").reset_index()


def unit_values(tables: ct.Tables) -> pd.DataFrame:
    """USD per kg of the trade, without months under 100 tonnes."""
    trade = ct.trade_monthly(tables, SPEC.products)
    return ct.unit_values(trade[trade["net_kg"] >= SPEC.min_tonnes * 1000])


def with_onion(tables: ct.Tables) -> pd.DataFrame:
    """The İzmir prices of potatoes and dry onions, USD per kg by month."""
    onion = izmir.monthly(tables["onion_izmir"])
    onion = onion[onion["product"] == "dry"].set_index("month")["try_kg"]
    prices = headline(tables)
    return pd.DataFrame({"month": prices["month"], "potato_usd": prices["usd_kg"],
                         "onion_usd": prices["month"].map(onion) / prices["usd_try"]})


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "flows_monthly": (flows_monthly, TRADED),
    "unit_values": (unit_values, TRADED),
    "with_onion": (with_onion, (*PRICED, "onion_izmir")),
}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The potato harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, lambda tables: ct.trade_monthly(tables, SPEC.products), PRICED, TRADED, ("export", "potato"),
    (harvest_estimate, ("faostat_crops", *PRICED)), ())

SOURCES = ("izmir", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "potato"),)
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
