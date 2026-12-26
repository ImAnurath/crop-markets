"""Cotton and yarn: what their site tables are built from."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["cotton"]
SPEC = ct.TableSpec(
    price="world",
    headline="cotton_a",
    farm="seed_cotton",
    # 5205 is yarn of at least 85% cotton, 5206 yarn with less. Neither is packed for shops.
    products={"5201": "cotton_lint", "5205": "cotton_yarn", "5206": "cotton_yarn"},
    top_export="cotton_yarn",
    top_import="cotton_lint",
    fao_item="Seed cotton, unginned",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
LAG = 3          # months between the world price and the import value; ``lag_fit`` tests it
LAGS = range(7)


def load_store(slug: str, root: Path = store.STORE, today=None) -> ct.Tables:
    """The World Bank series starts in 1960; everything else on these pages starts in 2005."""
    tables = ct.load_store(slug, root, today)
    if "world" in tables:
        tables["world"] = tables["world"][tables["world"]["date"] >= ct.FIRST_MONTH].reset_index(drop=True)
    return tables


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def flows_yearly(tables: ct.Tables) -> pd.DataFrame:
    """Cotton and yarn, bought and sold, by calendar year: tonnes, and dollars per kilo for the cotton
    that comes in and the yarn that goes out."""
    t = ct.trade_yearly(tables, SPEC.products)
    w = t[t["partner"] == "World"].set_index(["flow", "product", "year"]).sort_index()
    names = {"cotton_in": ("import", "cotton_lint"), "cotton_out": ("export", "cotton_lint"),
             "yarn_in": ("import", "cotton_yarn"), "yarn_out": ("export", "cotton_yarn")}
    out = pd.DataFrame({f"{name}_t": w.loc[key, "net_kg"] / 1000 for name, key in names.items()})
    for name in ("cotton_in", "yarn_out"):
        out[f"{name}_usd_kg"] = w.loc[names[name], "usd"] / w.loc[names[name], "net_kg"]
    return out.rename_axis("year").reset_index()


def yarn_imports(tables: ct.Tables) -> pd.DataFrame:
    """Yarn bought abroad each month, in tonnes; a month without a weight is empty."""
    return ot.reported_tonnes(ct.trade_monthly(tables, SPEC.products), "import", "cotton_yarn").rename(
        "tonnes").rename_axis("month").reset_index().astype({"month": str})


def import_price(tables: ct.Tables) -> pd.DataFrame:
    """The import value of cotton, the world price of the same month and that of ``LAG`` months earlier
    (USD per kg), and the gap between the import value and the earlier world price."""
    imports = ct.headline_monthly(tables, CROP, replace(SPEC, price="import_value", headline="cotton_lint"))
    joined = pd.concat({"import_usd": imports.set_index("month")["usd_kg"],
                        "world_usd": headline(tables).set_index("month")["usd_kg"]}, axis=1).sort_index()
    joined.index = pd.PeriodIndex(joined.index, freq="M")
    joined = joined.asfreq("M")
    joined["world_before_usd"] = joined["world_usd"].shift(LAG)
    joined["gap"] = joined["import_usd"] / joined["world_before_usd"] - 1
    joined = joined[joined["import_usd"].notna()]
    joined.index = joined.index.astype(str)
    return joined.rename_axis("month").reset_index()


def lag_fit(tables: ct.Tables) -> pd.DataFrame:
    """How closely the import value follows the world price of 0 to 6 months earlier: the correlation of
    their changes over 12 months, every lag on the same months."""
    prices = import_price(tables).set_index("month")[["import_usd", "world_usd"]]
    prices.index = pd.PeriodIndex(prices.index, freq="M")
    change = np.log(prices.asfreq("M")).diff(12)
    lagged = pd.DataFrame({lag: change["world_usd"].shift(lag) for lag in LAGS})
    both = lagged.assign(own=change["import_usd"]).dropna()
    if len(both) < 24:
        raise ValueError("too few months to compare the import value with the world price")
    return pd.DataFrame({"lag": list(LAGS), "r": [both["own"].corr(both[lag]) for lag in LAGS], "months": len(both)})


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "flows_yearly": (flows_yearly, TRADED),
    "yarn_imports": (yarn_imports, TRADED),
    "import_price": (import_price, (*PRICED, *TRADED)),
    "lag_fit": (lag_fit, (*PRICED, *TRADED)),
}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The harvest of seed cotton from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, lambda tables: ct.trade_monthly(tables, SPEC.products), PRICED, TRADED, ("export", "cotton_yarn"),
    (harvest_estimate, ("faostat_crops", *PRICED)))

SOURCES = ("worldbank", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("import", "cotton_lint"), ("export", "cotton_yarn"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
