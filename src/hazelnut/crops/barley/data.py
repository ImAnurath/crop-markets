"""Barley: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site import sheets
from hazelnut.site.config import load_crops

CROP = load_crops()["barley"]
SPEC = ct.TableSpec(
    headline="barley",
    products={"1003": "barley"},
    top_export="barley",
    top_import="barley",
    world_series="rouen_barley",
    fao_item="Barley",
    farm="barley",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

# Feed barley and white barley are one price here. Where an exchange sold both in one month, white cost
# 0 to 2% more at six of the eight exchanges with a year or more of such months (median month),
# 4% at Kütahya and 6% at Ankara. Feed barley alone rests on a single exchange in some months.
JOINED = ("feed", "white")
MIN_TONNES = 100  # a trade value per kg needs this much trade in the month


def join_grades(tobb: pd.DataFrame) -> pd.DataFrame:
    """Feed and white barley as one product."""
    return tobb[tobb["product"].isin(JOINED)].assign(product=SPEC.headline).reset_index(drop=True)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, with the exchange grades joined."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tables["tobb"] = join_grades(tables["tobb"])
    return tables


def monthly_tonnes(trade: pd.DataFrame, flow: str) -> pd.Series:
    """Tonnes traded with the world in every month. A month without a row had no trade (the months add up
    to the UN's own year totals), so it is zero; a month of unknown weight is empty."""
    w = trade[(trade["partner"] == "World") & (trade["flow"] == flow)]
    out = pd.Series(0.0, index=pd.period_range(trade["month"].min(), trade["month"].max(), freq="M"))
    out[pd.PeriodIndex(w["month"], freq="M")] = w["net_kg"].to_numpy(dtype=float) / 1000
    return out


def season_tonnes(trade: pd.DataFrame, flow: str) -> pd.Series:
    """Tonnes in the 12 months from each June, by the year of that June. Seasons the data does not cover
    in full are left out; one with a month of unknown weight is empty."""
    months = monthly_tonnes(trade, flow)
    seasons = months.groupby(months.index.year - (months.index.month < CROP.season_start))
    return seasons.sum(min_count=12).where(seasons.count() == 12)[seasons.size() == 12]


def unit_values(tables: ct.Tables) -> pd.DataFrame:
    """Trade value per kg, without the months of tiny shipments: one of them came to 18 dollars a kilo."""
    trade = ct.trade_monthly(tables, SPEC.products)
    return ct.unit_values(trade[~(trade["net_kg"] < MIN_TONNES * 1000)])


def harvest_trade(tables: ct.Tables) -> pd.DataFrame:
    """Each harvest beside the barley bought and sold abroad in the 12 months from that June, in tonnes."""
    trade = ct.trade_monthly(tables, SPEC.products)
    harvest = ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"]
    out = pd.DataFrame({"imported_t": season_tonnes(trade, "import"), "exported_t": season_tonnes(trade, "export")})
    out.insert(0, "harvest_t", harvest.reindex(out.index))
    return out.rename_axis("year").reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "unit_values": (unit_values, ct.TRADED),
    "harvest_trade": (harvest_trade, ("faostat_crops", *ct.TRADED)),
}

AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = (
    ot.Effect("barley_duty_130", "import", "barley", "2023-05"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The barley harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ("tobb", "fx_daily"), ct.TRADED, ("export", "barley"),
    (harvest_estimate, ("faostat_crops", "tobb", "fx_daily")), EFFECTS)

SOURCES = ("tobb", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# Not among the shared sources yet, so credited here.
ROUEN_URL = "https://agridata.ec.europa.eu/extensions/DashboardCereals/ExtCerealsPrice.html"
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "barley"), ("import", "barley"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    rows = ct.workbook_sources(SOURCES, CROP.slug)
    rouen = tuple(sheets.t(f"barley.source.ec_cereal_{part}") for part in ("name", "what", "terms"))
    return [*rows[:2], (*rouen[:2], ROUEN_URL, rouen[2]), *rows[2:]]


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
