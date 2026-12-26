"""Lentils: what their site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut import crops as crop_folders
from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops
from hazelnut.site.labels import OTHER_PARTNER

CROP = load_crops()["lentil"]
# The headline is the export value. Split red lentils, the only lentil sold every year since 2023 at a Turkish
# exchange in our data, had 23 to 42 trading days a year there.
SPEC = ct.TableSpec(
    price="export_value",
    headline="lentil",
    products={"071340": "lentil"},
    top_export="lentil",
    top_import="lentil",
    fao_item="Lentils, dry",
    farm="lentil_red",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
FOLDER = Path(__file__).parent
NOTICE = "2026-04"  # the first full month after the ministry's notice


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables without the thin exchange prices, the farm price under this crop's own name, and the
    ministry's balance of red lentils, copied by hand."""
    tables = ct.load_store(slug, root, today)
    tables.pop("tobb", None)
    if "farm" in tables:
        tables["farm"] = tables["farm"].replace({"product": {"red": "lentil_red", "green": "lentil_green"}})
    return tables | {"red_balance": pd.read_csv(FOLDER / "red_balance.csv")}


def without_half_harvests(faostat: pd.DataFrame, national: pd.DataFrame) -> pd.DataFrame:
    """FAOSTAT without Turkey's lentil harvests of the years ``national`` has. FAOSTAT's 405,000 t for 2024 are the
    red lentils alone; the ministry has 71,000 t of green ones beside them. Earlier years count both."""
    double = (faostat["item"] == SPEC.fao_item) & (faostat["area_code"] == ct.TURKEY) & faostat["year"].isin(national["year"])
    return faostat[~double]


def production_by_year(tables: ct.Tables) -> pd.DataFrame:
    """The shared table, red and green lentils in every year."""
    fao = without_half_harvests(tables["faostat_crops"], crop_folders.table("production", CROP.slug))
    return ct.production_by_year({**tables, "faostat_crops": fao}, CROP, SPEC)


def season_flows(tables: ct.Tables) -> pd.DataFrame:
    """Harvest, imports and exports in tonnes of every whole season, June to May; ``year`` is the harvest's."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[t["partner"] == "World"]
    month = pd.PeriodIndex(t["month"], freq="M")
    t = t.assign(year=month.year - (month.month < CROP.season_start))
    whole = t.groupby("year")["month"].nunique()
    kg = t.pivot_table(index="year", columns="flow", values="net_kg", aggfunc=lambda s: s.sum(skipna=False))
    kg = kg.reindex(columns=["import", "export"], fill_value=0.0)[whole == 12] / 1000
    harvest = production_by_year(tables).set_index("year")["production_t"]
    out = pd.DataFrame({"harvest_t": harvest.reindex(kg.index), "imported_t": kg["import"], "exported_t": kg["export"]})
    return out.dropna().reset_index()


def after_notice(tables: ct.Tables) -> pd.DataFrame:
    """Exports in tonnes from April to the last month of 2026 with data, and in the same months of every year before.
    The ministry said on 18 March 2026 that lentil exports were not allowed. A year with an unknown weight has none."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[(t["partner"] == "World") & (t["flow"] == "export")]
    last = t.loc[t["month"].str[:4] == NOTICE[:4], "month"].max()
    if not isinstance(last, str) or last < NOTICE:
        raise ValueError(f"no exports since {NOTICE}")
    t = t[(t["month"] <= last) & t["month"].str[5:].between(NOTICE[5:], last[5:])]
    kg = t.groupby(t["month"].str[:4].astype(int).rename("year"))["net_kg"].sum(skipna=False)
    return (kg / 1000).rename("exported_t").reset_index().assign(last_month=last)


def supplier_shares(tables: ct.Tables) -> pd.DataFrame:
    """Share of Turkey's lentil imports by weight, per calendar year, of the countries that were ever the largest
    seller or sold a tenth of the latest year. Empty: not among the year's ten largest."""
    t = ct.trade_yearly(tables, SPEC.products)
    t = t[t["flow"] == "import"].pivot_table(index="year", columns="partner", values="net_kg")
    shares = t.drop(columns=["World", OTHER_PARTNER], errors="ignore").div(t["World"], axis=0)
    first = shares.idxmax(axis=1).unique()
    keep = [c for c in shares if c in first or shares[c].iloc[-1] >= 0.1]
    return shares[keep].melt(ignore_index=False, var_name="partner", value_name="share").dropna().reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "production_by_year": (production_by_year, ("faostat_crops", *PRICED)),
    "season_flows": (season_flows, ("faostat_crops", *PRICED)),
    "after_notice": (after_notice, TRADED),
    "supplier_shares": (supplier_shares, TRADED),
    "red_balance": (lambda tables: tables["red_balance"].drop(columns="source_url"), ("red_balance",)),
}
AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = (ot.Effect("lentil_red_ban", "export", "lentil", "2022-03"),)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The lentil harvest from the last harvests only."""
    return ol.harvest_estimate(production_by_year(tables).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.headline_monthly(tables, CROP, SPEC), lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, TRADED, ("export", "lentil"), (harvest_estimate, ("faostat_crops", *PRICED)), EFFECTS)

SOURCES = ("comtrade_totals", "farm", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "lentil"), ("import", "lentil"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
