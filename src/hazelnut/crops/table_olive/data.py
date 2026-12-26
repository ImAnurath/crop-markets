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

# Aydın sells the same grades about 13% cheaper (median of the shared months, both colours) and only in
# some months, so its months would look like price falls. The large black grade is a dearer product.
EXCHANGE = "EDREMIT"
GREEN, BLACK = "green_table_olive", "black_table_olive"
COLOURS = {"green": GREEN, "black": BLACK}
MIN_DAYS = 3  # one or two trading days are a sale, not a month's price


def one_exchange(tobb: pd.DataFrame) -> pd.DataFrame:
    """Green and black olives at Edremit, in the months with enough trading days."""
    out = tobb[(tobb["exchange"] == EXCHANGE) & tobb["product"].isin(COLOURS)]
    out = out.assign(product=out["product"].map(COLOURS))
    days = out.groupby(["product", out["date"].str[:7]])["date"].transform("nunique")
    return out[days >= MIN_DAYS].reset_index(drop=True)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, with one exchange, two colours and no thin months."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tables["tobb"] = one_exchange(tables["tobb"])
    return tables


def green_black(tables: ct.Tables) -> pd.DataFrame:
    """The black price beside the green one, and how much dearer black is (a share; negative: cheaper).
    A month in which only one has a price has no gap."""
    start, columns = CROP.season_start, ["usd_kg", "eur_kg", "try_kg"]
    green, black = (ct.prices_monthly(tables, p, start).set_index("month") for p in (GREEN, BLACK))
    months = green.index.union(black.index)
    out = green[columns].reindex(months).add_prefix("green_").join(black[columns].reindex(months).add_prefix("black_"))
    out["usd_try"] = green["usd_try"].reindex(months).fillna(black["usd_try"].reindex(months))
    return out.assign(gap_pct=out["black_usd_kg"] / out["green_usd_kg"] - 1).rename_axis("month").reset_index()


def harvest_seasons(tables: ct.Tables) -> pd.DataFrame:
    """Each harvest and the October to September after it: tonnes exported, export value and average farm
    price, in USD per kg. A season needs all 12 months."""
    start = CROP.season_start
    harvest = ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"]
    trade = ct.trade_monthly(tables, SPEC.products)
    sold = trade[(trade["flow"] == "export") & (trade["partner"] == "World")]
    farm = ct.farm_monthly(tables, SPEC.farm, start).dropna(subset=["usd_kg"])

    def by_season(df: pd.DataFrame):
        return df.groupby(season_start(pd.PeriodIndex(df["month"], freq="M"), start))

    out = by_season(sold)[["net_kg", "usd"]].sum(skipna=False)[by_season(sold)["month"].nunique() == 12]
    farm_usd = by_season(farm)["usd_kg"].mean()[by_season(farm)["month"].nunique() == 12]
    out = pd.DataFrame({"harvest_t": harvest, "export_t": out["net_kg"] / 1000,
                        "export_usd_kg": out["usd"] / out["net_kg"].where(out["net_kg"] > 0), "farm_usd_kg": farm_usd})
    out = out[out["harvest_t"].notna()].rename_axis("year").reset_index()
    out.insert(1, "season", [label_of_start(y) for y in out["year"]])
    return out


PRICED = (*ct.TRADED, "fx_daily")
BUILDERS = ct.core_builders(CROP, SPEC) | {
    "green_black": (green_black, ("tobb", "fx_daily")),
    "harvest_seasons": (harvest_seasons, ("faostat_crops", *PRICED, "farm")),
}

AS_OF = ct.as_of_overrides(SPEC)

# No event effects: exports ran 21% under the expected line in the year from August 2023, but the bulk oil stop
# did not cover table olives and the small harvest came in the same months.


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
