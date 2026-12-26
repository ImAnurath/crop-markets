"""Lemons: what their site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops
from hazelnut.site.seasons import season_start

CROP = load_crops()["lemon"]
SPEC = ct.TableSpec(
    price="wholesale",
    headline="lemon",
    farm="lemon",
    products={"080550": "lemon"},  # lemons and limes, fresh or dried
    top_export="lemon",
    top_import="lemon",
    fao_item="Lemons and limes",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
# The market's name for its ordinary lemons, one at a time: DIGER in 2005 and since 2024, DOKME 2006-2021, LIMON
# 2022-2023. At each change the quoted range was the same on both sides, so the join makes no jump (the crop's test).
# The market's own service (openapi.izmir.bel.tr) lists all of them as LİMON DİĞER: 12 of 12 days from 2007 to 2026,
# looked up on 27 December 2026, gave our figures under that name.
ORDINARY = ("LIMON DOKME", "LIMON", "LIMON DIGER")
# Until July 2007 the quote hardly moved (0.35 to 0.40 TL for most of 2006 and 2007) and stood at half the farm price;
# in September 2007, after a month without quotes, it was 1.07 TL and level with the farm price.
FIRST_DAY = "2007-09-01"


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The stored tables. Lamas and Mayer lemons are left out of the price: they are listed apart in some years only,
    and Lamas sold at 2.7 times the ordinary price in 2020. So are the frozen quotes before ``FIRST_DAY``."""
    tables = ct.load_store(slug, root, today)
    if "izmir" in tables:
        market = tables["izmir"]
        tables["izmir"] = market[market["name"].isin(ORDINARY) & (market["date"] >= FIRST_DAY)].reset_index(drop=True)
    return tables


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def _trade(tables: ct.Tables) -> pd.DataFrame:
    return ct.trade_monthly(tables, SPEC.products)


def _exports(tables: ct.Tables) -> pd.DataFrame:
    """Tonnes and dollars sold abroad by month."""
    t = _trade(tables)
    t = t[(t["flow"] == "export") & (t["partner"] == "World")]
    return t.assign(export_t=t["net_kg"] / 1000)[["month", "export_t", "usd"]]


def flows_monthly(tables: ct.Tables) -> pd.DataFrame:
    """Lemons sold and bought abroad, tonnes by month. A month the UN has no row for is empty, not zero."""
    t = _trade(tables)
    t = t[t["partner"] == "World"]
    kg = t.pivot_table(index="month", columns="flow", values="net_kg").reindex(columns=["export", "import"])
    months = pd.period_range(kg.index.min(), kg.index.max(), freq="M").astype(str)
    return (kg / 1000).reindex(months).set_axis(["export_t", "import_t"], axis=1).rename_axis("month").reset_index()


def _by_season(df: pd.DataFrame) -> pd.core.groupby.DataFrameGroupBy:
    return df.groupby(season_start(pd.PeriodIndex(df["month"], freq="M"), CROP.season_start))


def season_values(tables: ct.Tables) -> pd.DataFrame:
    """Each full season from September to August by the year it starts in: exports, their value per kg, İzmir's average
    price, the harvest, and the changes on the season before."""
    sold = _by_season(_exports(tables).dropna())
    out = sold[["export_t", "usd"]].sum()[sold.size() == 12]
    out["export_usd_kg"] = out["usd"] / (out["export_t"] * 1000)
    price = _by_season(headline(tables).dropna(subset=["usd_kg"]))
    for col in ("try_kg", "usd_kg"):
        out[f"izmir_{col}"] = price[col].mean()[price.size() == 12]
    harvest = ct.production_by_year(tables, CROP, SPEC).set_index("year")
    out["production_t"] = harvest["production_t"]
    out = out.rename_axis("year").sort_index()
    changes = {"production_t": "harvest_change", "export_t": "export_change", "export_usd_kg": "value_change"}
    after = out.index.to_series().diff() == 1  # a missing season gives no change
    for col, name in changes.items():
        out[name] = out[col].pct_change(fill_method=None).where(after)
    return out.reset_index()


NEEDS_ALL = ("faostat_crops", *PRICED, *TRADED)
BUILDERS = ct.core_builders(CROP, SPEC) | {
    "flows_monthly": (flows_monthly, TRADED),
    "season_values": (season_values, NEEDS_ALL),
}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The lemon harvest from the last harvests only. No page shows it (crop.yml, left_out)."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, _trade, PRICED, TRADED, ("export", "lemon"), (harvest_estimate, ("faostat_crops", *PRICED)), ())

SOURCES = ("izmir", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "lemon"),)
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
