"""Chickpeas: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store, world
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["chickpea"]
SPEC = ct.TableSpec(
    headline="chickpea",
    products={"071320": "chickpea"},
    top_export="chickpea",
    top_import="chickpea",
    fao_item="Chick peas, dry",
    farm="chickpea",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

# The exchanges renamed the same goods from "natural" to "standard" or back. Where one month has both,
# the prices match (median natural / standard: Çorum 1.02, Sungurlu 1.02, Alaca 0.99).
JOINED = ("natural", "standard")
# Not here: in Denizli natural costs 0.70 of standard, and both exchanges sell a dearer grade
# (about 1.5 times Çorum's price). Denizli's sales end in 2018.
OTHER_GRADE = ("DENIZLI", "BANDIRMA")


def join_grades(tobb: pd.DataFrame) -> pd.DataFrame:
    """Natural and standard chickpeas as one product, without the exchanges that sell a dearer grade."""
    same = tobb["product"].isin(JOINED) & ~tobb["exchange"].isin(OTHER_GRADE)
    return tobb[same].assign(product=SPEC.headline).reset_index(drop=True)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, with the exchange grades joined."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tables["tobb"] = join_grades(tables["tobb"])
    return tables


def three_prices(tables: ct.Tables) -> pd.DataFrame:
    """The farm price, the exchange price and the export value of each month, in USD per kg, and the last
    two as a multiple of the farm price. A month without one of them stays empty there."""
    farm = ct.farm_monthly(tables, SPEC.farm).set_index("month")["usd_kg"]
    exchange = ct.prices_monthly(tables, SPEC.headline, CROP.season_start).set_index("month")["usd_kg"]
    units = ct.unit_values(ct.trade_monthly(tables, SPEC.products))
    export = units[units["flow"] == "export"].set_index("month")["usd_per_kg"]
    out = pd.DataFrame({"farm_usd": farm, "exchange_usd": exchange, "export_usd": export}).rename_axis("month")
    euro = world.fx_monthly(tables["fx_daily"]).set_index("month")["eur_usd"].reindex(out.index)
    return out.assign(export_eur=out["export_usd"] / euro, exchange_ratio=out["exchange_usd"] / out["farm_usd"],
                      export_ratio=out["export_usd"] / out["farm_usd"]).reset_index()


def in_and_out(tables: ct.Tables) -> pd.DataFrame:
    """Chickpeas bought and sold abroad per calendar year, in tonnes."""
    trade = ct.trade_monthly(tables, SPEC.products)
    bought = ct.world_yearly(trade, "import", "chickpea")["net_kg"] / 1000
    sold = ct.world_yearly(trade, "export", "chickpea")["net_kg"] / 1000
    return pd.DataFrame({"imported_t": bought, "exported_t": sold,
                         "import_export_ratio": bought / sold.where(sold > 0)}).reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "three_prices": (three_prices, ("tobb", "farm", "fx_daily", *ct.TRADED)),
    "in_and_out": (in_and_out, ct.TRADED),
}

AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = (
    ot.Effect("chickpea_export_register", "export", "chickpea", "2021-11"),
    ot.Effect("chickpea_import_check_lifted", "import", "chickpea", "2025-12"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The chickpea harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ("tobb", "fx_daily"), ct.TRADED, ("export", "chickpea"),
    (harvest_estimate, ("faostat_crops", "tobb", "fx_daily")), EFFECTS)

SOURCES = ("tobb", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "chickpea"), ("import", "chickpea"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
