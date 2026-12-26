"""Table olives: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops
from hazelnut.site.seasons import label_of_start, season_start

CROP = load_crops()["table-olive"]
# The headline is the export value, which every month since 2005 has. The Edremit exchange is going quiet: it sold
# 6,789 t of green olives in 2017, 958 t in 2025 and 118 t to November 2026, and only 5 of those 11 months had more
# than two trading days. FAOSTAT counts only all olives together, oil olives included, so the harvest is TÜİK's own
# table olive figure (production.csv).
SPEC = ct.TableSpec(
    price="export_value",
    headline="table_olive",
    products={"200570": "table_olive", "071120": "table_olive"},
    top_export="table_olive",
    top_import="table_olive",
    farm="table_olive",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

# Aydın sells the same grade cheaper and only in some months, so its months would look like price falls.
EXCHANGE, GREEN = "EDREMIT", "green_table_olive"
MIN_DAYS = 3  # one or two trading days are a sale, not a month's price


def one_exchange(tobb: pd.DataFrame) -> pd.DataFrame:
    """Green olives at Edremit, in the months with enough trading days."""
    out = tobb[(tobb["exchange"] == EXCHANGE) & (tobb["product"] == "green")].assign(product=GREEN)
    days = out.groupby(out["date"].str[:7])["date"].transform("nunique")
    return out[days >= MIN_DAYS].reset_index(drop=True)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, with one exchange, green olives only and no thin months."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tables["tobb"] = one_exchange(tables["tobb"])
    return tables


def adjust_stats(stats: dict, production: pd.DataFrame) -> dict:
    """No change on the year before: TÜİK and the olive council disagree on it (2025: -44% against -1%)."""
    return {**stats, "crop_yoy": None}


def edremit_green(tables: ct.Tables) -> pd.DataFrame:
    return ct.prices_monthly(tables, GREEN, CROP.season_start)


def june_november(tables: ct.Tables) -> pd.DataFrame:
    """The export value in June beside the November before it and the one after, one row per season that has
    the first two. ``year`` is the year the season began in."""
    value = ct.headline_monthly(tables, CROP, SPEC).set_index("month")["usd_kg"]
    years = range(int(value.index.min()[:4]), int(value.index.max()[:4]) + 1)
    out = pd.DataFrame({"year": y, "november_usd": value.get(f"{y}-11"), "june_usd": value.get(f"{y + 1}-06"),
                        "next_november_usd": value.get(f"{y + 1}-11")} for y in years).astype({"next_november_usd": float})
    return out.dropna(subset=["november_usd", "june_usd"]).reset_index(drop=True)


def harvest_seasons(tables: ct.Tables) -> pd.DataFrame:
    """Each harvest and the October to September after it: tonnes exported, export value and average farm
    price, in USD per kg (the farm price in lira too). A season needs all 12 months."""
    start = CROP.season_start
    harvest = ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"]
    trade = ct.trade_monthly(tables, SPEC.products)
    sold = trade[(trade["flow"] == "export") & (trade["partner"] == "World")]
    farm = ct.farm_monthly(tables, SPEC.farm, start).dropna(subset=["usd_kg"])

    def by_season(df: pd.DataFrame):
        return df.groupby(season_start(pd.PeriodIndex(df["month"], freq="M"), start))

    out = by_season(sold)[["net_kg", "usd"]].sum(skipna=False)[by_season(sold)["month"].nunique() == 12]
    farm_avg = by_season(farm)[["usd_kg", "try_kg"]].mean()[by_season(farm)["month"].nunique() == 12]
    out = pd.DataFrame({"harvest_t": harvest, "export_t": out["net_kg"] / 1000,
                        "export_usd_kg": out["usd"] / out["net_kg"].where(out["net_kg"] > 0), "farm_usd_kg": farm_avg["usd_kg"], "farm_try_kg": farm_avg["try_kg"]})
    out = out[out["harvest_t"].notna()].rename_axis("year").reset_index()
    out.insert(1, "season", [label_of_start(y) for y in out["year"]])
    return out


PRICED = (*ct.TRADED, "fx_daily")
BUILDERS = ct.core_builders(CROP, SPEC) | {
    "edremit_green": (edremit_green, ("tobb", "fx_daily")),
    "june_november": (june_november, PRICED),
    "harvest_seasons": (harvest_seasons, ("faostat_crops", *PRICED, "farm")),
}

AS_OF = ct.as_of_overrides(SPEC)

# No event effects: exports ran 21% under the expected line in the year from August 2023, but the bulk oil stop
# did not cover table olives and the harvest drop came in the same months.


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The table olive harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.headline_monthly(tables, CROP, SPEC),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, ct.TRADED, ("export", "table_olive"),
    (harvest_estimate, ("faostat_crops", *PRICED)))

SOURCES = ("comtrade_totals", "farm", "tobb", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "table_olive"),)
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
