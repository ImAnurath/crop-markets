"""Wheat and flour: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

from hazelnut.crops import fetch_specs
from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["wheat"]
SPEC = ct.TableSpec(
    headline="bread",
    products={"1001": "wheat", "1101": "flour"},
    top_export="flour",
    top_import="wheat",
    world_series="russia_fob",
    fao_item="Wheat",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

WHEAT_PER_FLOUR = 1.33  # kg of wheat behind one kg of flour
RAIN_MONTHS = (10, 11, 12, 1, 2, 3, 4, 5)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, and the weather at the wheat places."""
    tables = ct.load_store(slug, root, today)
    if len(weather := store.read("weather", slug, root)):
        tables["weather"] = weather
    return tables


def milling_yearly(tables: ct.Tables) -> pd.DataFrame:
    """Wheat bought and flour sold abroad per calendar year, in tonnes and USD per kg."""
    trade = ct.trade_monthly(tables, SPEC.products)
    wheat = ct.world_yearly(trade, "import", "wheat")
    flour = ct.world_yearly(trade, "export", "flour")
    return pd.DataFrame({
        "wheat_import_t": wheat["net_kg"] / 1000,
        "flour_export_t": flour["net_kg"] / 1000,
        "flour_wheat_equiv_t": flour["net_kg"] / 1000 * WHEAT_PER_FLOUR,
        "wheat_usd_kg": wheat["usd"] / wheat["net_kg"].where(wheat["net_kg"] > 0),
        "flour_usd_kg": flour["usd"] / flour["net_kg"].where(flour["net_kg"] > 0),
    }).reset_index()


def season_rain(weather: pd.DataFrame) -> pd.Series:
    """October-May rain in mm by harvest year, the mean of the places.
    A year counts only if every place has every day."""
    days = pd.PeriodIndex(weather["date"], freq="D")
    w = weather.assign(year=days.year + (days.month >= 10))[days.month.isin(RAIN_MONTHS)]
    by_place = w.groupby(["year", "location"])["precipitation_sum"].agg(["sum", "count"])
    places = list(fetch_specs()["wheat"].weather)
    total = by_place["sum"].unstack().reindex(columns=places)
    count = by_place["count"].unstack().reindex(columns=places)
    needed = [len(pd.period_range(f"{y - 1}-10-01", f"{y}-05-31", freq="D")) for y in total.index]
    return total[count.eq(needed, axis=0).all(axis=1)].mean(axis=1)


def rain_yield(tables: ct.Tables) -> pd.DataFrame:
    """Turkey's wheat yield (kg/ha) beside the rain before harvest.
    ``yield_vs_trend`` is the share above or below a straight line through these years."""
    f = tables["faostat_crops"]
    f = f[(f["area_code"] == ct.TURKEY) & (f["item"] == SPEC.fao_item) & (f["element"] == "Yield")]
    out = (season_rain(tables["weather"]).rename("rain_mm").rename_axis("year").reset_index()
           .merge(f[["year", "value"]].rename(columns={"value": "yield"}), on="year"))
    if out.empty:
        raise ValueError("no year with full rain and a yield")
    trend = np.polyval(np.polyfit(out["year"], out["yield"], 1), out["year"])
    return out.assign(yield_vs_trend=out["yield"] / trend - 1)


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "milling_yearly": (milling_yearly, ("comtrade", "partners")),
    "rain_yield": (rain_yield, ("weather", "faostat_crops")),
}
AS_OF = ct.as_of_overrides(SPEC)


EFFECTS = (
    ot.Effect("processing_import_suspension", "import", "wheat", "2024-07"),
    ot.Effect("processing_import_suspension", "export", "flour", "2024-07"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The wheat harvest from the last harvests and the October-May rain before it."""
    harvest = ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"]
    return ol.harvest_estimate(harvest, season_rain(tables["weather"]).rename("rain_mm").to_frame())


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ("tobb", "fx_daily"), ("comtrade", "partners"), ("export", "flour"), (harvest_estimate, ("weather", "faostat_crops", "tobb", "fx_daily")), EFFECTS)

SOURCES = ("tobb", "comtrade", "fpma", "faostat", "tuik", "open_meteo", "ecb")
# The trade page's unit values: (flow, product), at most two lines. With one, the Turkish
# exchange price is the other.
UNIT_VALUE_LINES = (("export", "flour"), ("import", "wheat"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
