"""Pistachios: what their site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops
from hazelnut.site.seasons import season_start

CROP = load_crops()["pistachio"]
SPEC = ct.TableSpec(
    # In shell and the kernel have a price in about as many months; in shell is what the harvest and
    # the farm price count.
    headline="inshell",
    # Until 2011 one code held both.
    products={"080250": "pistachio_all", "080251": "pistachio_inshell", "080252": "pistachio_kernel"},
    top_export="pistachio_kernel",
    top_import="pistachio_inshell",
    fao_item="Pistachios, in shell",
    farm="pistachio",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

HARVESTS_FROM = 2005
MIN_TRADE_DAYS = 3
# Kilos in shell for one kilo traded. A kernel weighs about half of the nut in its shell: an assumption.
IN_SHELL = {"pistachio_inshell": 1.0, "pistachio_kernel": 2.0}


def enough_days(tobb: pd.DataFrame) -> pd.DataFrame:
    """The sales of the months in which the product was traded on at least ``MIN_TRADE_DAYS`` days:
    one or two days of sales are not a month's price."""
    days = tobb.groupby(["product", tobb["date"].astype(str).str[:7]])["date"].transform("nunique")
    return tobb[days >= MIN_TRADE_DAYS]


def load_store(slug: str, root: Path = ct.store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The stored tables, without the months that have too few trading days for a price."""
    tables = ct.load_store(slug, root, today)
    return tables | {"tobb": enough_days(tables["tobb"])} if "tobb" in tables else tables


def _in_shell_trade(tables: ct.Tables) -> pd.DataFrame:
    """Monthly trade with the world in tonnes as if in shell, one column per flow. Starts where both
    flows have the split codes; a month missing one of the products is empty."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[(t["partner"] == "World") & t["product"].isin(IN_SHELL)]
    wide = (t["net_kg"] * t["product"].map(IN_SHELL) / 1000).groupby([t["month"], t["flow"], t["product"]]).sum(min_count=1)
    return wide.unstack("product").sum(axis=1, min_count=len(IN_SHELL)).unstack("flow").reindex(columns=["import", "export"])


def _full_seasons(monthly: pd.Series, how: str) -> pd.Series:
    """The sum or mean of each season (by the year of its harvest) with all 12 months."""
    known = monthly.dropna()
    seasons = known.groupby(season_start(pd.PeriodIndex(known.index, freq="M"), CROP.season_start))
    return seasons.agg(how)[seasons.size() == 12]


def harvest_years(tables: ct.Tables) -> pd.DataFrame:
    """Each harvest, the exports (as if in shell) and the average farm price from that September to
    the next August, and each one's change on the year before (a share). Estimates are left out."""
    made = ct.production_by_year(tables, CROP, SPEC)
    harvest = made[~made["estimate"].astype(bool)].set_index("year")["production_t"]
    farm = ct.farm_monthly(tables, SPEC.farm, CROP.season_start).set_index("month")["usd_kg"]
    d = pd.DataFrame({"harvest_t": harvest, "export_t": _full_seasons(_in_shell_trade(tables)["export"], "sum"),
                      "farm_usd": _full_seasons(farm, "mean")}).reindex(harvest.index)
    d = d.reindex(range(int(d.index.min()), int(d.index.max()) + 1))
    changes = (d / d.shift(1) - 1).rename(columns=lambda c: c.rsplit("_", 1)[0] + "_change")
    return d.join(changes).loc[HARVESTS_FROM:].rename_axis("year").reset_index()


def nut_balance(tables: ct.Tables) -> pd.DataFrame:
    """Imports and exports per calendar year as if in shell, and the largest share of the exports that
    imported nuts could make up. Only years with all 12 months of both flows."""
    d = _in_shell_trade(tables).dropna()
    years = d.groupby(d.index.str[:4].astype(int))
    y = years.sum()[years.size() == 12]
    return pd.DataFrame({"imported_t": y["import"], "exported_t": y["export"],
                         "ceiling": (y["import"] / y["export"]).clip(upper=1)}).rename_axis("year").reset_index()


def kernel_values(tables: ct.Tables) -> pd.DataFrame:
    """The kernel at the Turkish exchange and the export and import value of a kilo of kernels, in USD."""
    price = ct.prices_monthly(tables, "kernel", CROP.season_start).set_index("month")["usd_kg"]
    units = ct.unit_values(ct.trade_monthly(tables, SPEC.products))
    units = units[units["product"] == "pistachio_kernel"].pivot(index="month", columns="flow", values="usd_per_kg")
    d = pd.DataFrame({"exchange_usd": price, "export_usd": units["export"], "import_usd": units["import"]})
    return d.loc[CROP.gaps_before:].rename_axis("month").reset_index()


def nut_imports(tables: ct.Tables) -> pd.DataFrame:
    """Imports per month in tonnes, as if in shell."""
    d = _in_shell_trade(tables)["import"].dropna()
    return d.reindex(pd.period_range(d.index.min(), d.index.max(), freq="M").astype(str)).rename(
        "import_t").rename_axis("month").reset_index()


PRICED, TRADED = ("tobb", "fx_daily"), ("comtrade", "partners")
BUILDERS = ct.core_builders(CROP, SPEC) | {
    "harvest_years": (harvest_years, ("faostat_crops", "farm", *PRICED, *TRADED)),
    "nut_balance": (nut_balance, TRADED),
    "kernel_values": (kernel_values, (*PRICED, *TRADED)),
    "nut_imports": (nut_imports, TRADED),
}
AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = (
    ot.Effect("pistachio_import_check_dropped", "import", "pistachio_inshell", "2025-10"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The next pistachio harvest from the last ones, the newest estimate included."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, TRADED, ("export", "pistachio_kernel"), (harvest_estimate, ("faostat_crops", *PRICED)), EFFECTS)

SOURCES = ("tobb", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "pistachio_kernel"), ("import", "pistachio_kernel"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
