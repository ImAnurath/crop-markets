"""Olive oil: what its site tables are built from."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd

from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["olive-oil"]
SPEC = ct.TableSpec(
    headline="extra_virgin",
    products={"1509": "olive_oil"},
    top_export="olive_oil",
    top_import="olive_oil",
    world_series="jaen_ev",
    fao_item="Olive oil",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality


def adjust_stats(stats: dict, production: pd.DataFrame) -> dict:
    """No change on the year before when only the newer figure is the olive council's: it counts
    higher than FAOSTAT (451,000 t against 302,400 t for 2022)."""
    crossed = ct.source_change_year(production) == stats["crop_year"]
    return {**stats, "crop_yoy": None} if crossed else stats


def spain_gap(tables: ct.Tables) -> pd.DataFrame:
    """Turkish and Spanish extra virgin in EUR per kg, one row for every month of Turkish prices.
    ``gap_pct`` is a share; negative means Turkey is cheaper."""
    turkey = ct.prices_monthly(tables, SPEC.headline, CROP.season_start)[["month", "eur_kg"]]
    w = ct.world_monthly(tables)
    spain = w.loc[w["series"] == SPEC.world_series, ["month", "eur_kg"]]
    out = (turkey.rename(columns={"eur_kg": "tr_eur_kg"})
           .merge(spain.rename(columns={"eur_kg": "es_eur_kg"}), on="month", how="left"))
    return out.assign(gap_pct=out["tr_eur_kg"] / out["es_eur_kg"] - 1)


def bearing(tables: ct.Tables) -> pd.DataFrame:
    """Turkey's olive harvest, its change on the year before (a share) and the season's average price."""
    # The newer national figures are for oil, so only FAOSTAT is used.
    fao_only = {name: df for name, df in tables.items() if name != "recent_production"}
    out = ct.production_by_year(fao_only, CROP, replace(SPEC, fao_item="Olives"))
    olives = out.set_index("year")["production_t"]
    before = olives.reindex(out["year"] - 1).to_numpy()
    return pd.DataFrame({"year": out["year"], "olives_t": out["production_t"],
                         "change_pct": out["production_t"] / before - 1, "season_avg_usd": out["season_avg_usd"]})


def cycle_correlation(harvests: pd.DataFrame) -> float:
    """How closely each yearly change follows the one before it (``bearing`` table).
    Near -1: good and bad years take turns. Near 0: no two-year cycle."""
    return float(harvests["change_pct"].autocorr(lag=1))


def export_events(tables: ct.Tables) -> pd.DataFrame:
    """Olive oil exports to the world in tonnes, beside the gap to Spain. Months without data are empty."""
    trade = ct.trade_monthly(tables, SPEC.products)
    w = trade[(trade["flow"] == "export") & (trade["partner"] == "World")].set_index("month")["net_kg"]
    months = pd.period_range(w.index.min(), w.index.max(), freq="M").astype(str)
    out = (w.reindex(months) / 1000).rename("export_t").rename_axis("month").reset_index()
    return out.merge(spain_gap(tables)[["month", "gap_pct"]], on="month", how="left")


PRICED = ("tobb", "fx_daily")
BUILDERS = ct.core_builders(CROP, SPEC) | {
    "spain_gap": (spain_gap, (*PRICED, "world")),
    "bearing": (bearing, ("faostat_crops", *PRICED)),
    "export_events": (export_events, ("comtrade", "partners", *PRICED, "world")),
}
AS_OF = ct.as_of_overrides(SPEC)


EFFECTS = (
    ot.Effect("bulk_export_ban", "export", "olive_oil", "2023-08"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The olive harvest from the two-year cycle."""
    return ol.harvest_estimate(bearing(tables).set_index("year")["olives_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ("tobb", "fx_daily"), ("comtrade", "partners"), ("export", "olive_oil"), (harvest_estimate, ("faostat_crops", "tobb", "fx_daily")), EFFECTS)

SOURCES = ("tobb", "comtrade", "ec_olive", "imf", "faostat", "ioc", "ecb")
# The trade page's unit values: (flow, product), at most two lines. With one, the Turkish
# exchange price is the other.
UNIT_VALUE_LINES = (("export", "olive_oil"),)
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
