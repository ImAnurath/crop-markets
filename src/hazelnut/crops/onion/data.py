"""Onions: what their site tables are built from."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["onion"]
SPEC = ct.TableSpec(
    price="wholesale",
    headline="dry",
    farm="dry",
    products={"070310": "onion"},  # onions and shallots, fresh or chilled: dry onions are nearly all of it
    top_export="onion",
    top_import="onion",
    fao_item="Onions and shallots, dry (excluding dehydrated)",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def flows_monthly(tables: ct.Tables) -> pd.DataFrame:
    """Onions sold and bought abroad, tonnes by month. A month the UN has no row for is empty, not zero."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[t["partner"] == "World"]
    kg = t.pivot_table(index="month", columns="flow", values="net_kg").reindex(columns=["export", "import"])
    months = pd.period_range(kg.index.min(), kg.index.max(), freq="M").astype(str)
    return (kg / 1000).reindex(months).set_axis(["export_t", "import_t"], axis=1).rename_axis("month").reset_index()


def unit_values(tables: ct.Tables) -> pd.DataFrame:
    """USD per kg of the trade, without months under 5 tonnes: a few crates are no border value
    (June 2023: 130 kg at $2.94 per kg)."""
    trade = ct.trade_monthly(tables, SPEC.products)
    return ct.unit_values(trade[trade["net_kg"] >= SPEC.min_tonnes * 1000])


BUILDERS = ct.core_builders(CROP, SPEC) | {"flows_monthly": (flows_monthly, TRADED), "unit_values": (unit_values, TRADED)}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The onion harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, lambda tables: ct.trade_monthly(tables, SPEC.products), PRICED, TRADED, ("export", "onion"),
    (harvest_estimate, ("faostat_crops", *PRICED)), ())

SOURCES = ("izmir", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "onion"),)
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
