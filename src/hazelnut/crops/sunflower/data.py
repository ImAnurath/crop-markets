"""Sunflower seed and oil: what its site tables are built from."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["sunflower"]
SPEC = ct.TableSpec(
    headline="oilseed",
    # 1512 also covers cottonseed oil, so the two six-digit codes are used (they include safflower).
    products={"1206": "seed", "151211": "oil", "151219": "oil"},
    top_export="oil",
    top_import="oil",
    world_series="eu_seed",
    fao_item="Sunflower seed",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality

SHARES_FROM = "2020-01"
TOP_SUPPLIERS = 5


def oil_flows(tables: ct.Tables) -> pd.DataFrame:
    """Sunflower oil bought and sold abroad per calendar year, in tonnes."""
    trade = ct.trade_monthly(tables, SPEC.products)
    bought = ct.world_yearly(trade, "import", "oil")["net_kg"] / 1000
    sold = ct.world_yearly(trade, "export", "oil")["net_kg"] / 1000
    return pd.DataFrame({"imported_t": bought, "exported_t": sold,
                         "export_import_ratio": sold / bought.where(bought > 0)}).reset_index()


def oil_partners(tables: ct.Tables) -> pd.DataFrame:
    """Where the oil comes from and goes to, over each flow's last 12 months with data."""
    trade = ct.trade_monthly(tables, SPEC.products)
    return pd.concat([ct.top_partners(trade, flow, "oil").assign(flow=flow) for flow in ("import", "export")],
                     ignore_index=True)[["flow", "partner", "net_kg", "usd", "share"]]


def supplier_shares(tables: ct.Tables) -> pd.DataFrame:
    """Each supplier's share of the import weight per quarter. The largest suppliers of the whole
    period are named in every quarter; the rest is "Other". Rows without a weight are not counted."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[(t["flow"] == "import") & (t["partner"] != "World") & (t["month"] >= SHARES_FROM)]
    rank = (t[t["partner"] != "Other"].groupby(["product", "partner"])["net_kg"].sum()
            .groupby("product").rank(ascending=False, method="first").rename("rank"))
    t = t.join(rank, on=["product", "partner"])
    t = t.assign(quarter=pd.PeriodIndex(t["month"], freq="M").asfreq("Q").astype(str),
                 partner=t["partner"].where(t["rank"] <= TOP_SUPPLIERS, "Other"))
    kg = t.groupby(["quarter", "product", "partner"])["net_kg"].sum()
    kg = kg[kg > 0]
    return (kg / kg.groupby(["quarter", "product"]).transform("sum")).rename("share").reset_index()


TRADED = ("comtrade", "partners")
BUILDERS = ct.core_builders(CROP, SPEC) | {
    "oil_flows": (oil_flows, TRADED),
    "oil_partners": (oil_partners, TRADED),
    "supplier_shares": (supplier_shares, TRADED),
}


EFFECTS = (
    ot.Effect("war_start", "export", "oil", "2022-03"),
    ot.Effect("war_start", "import", "oil", "2022-03"),
    ot.Effect("war_start", "import", "seed", "2022-03"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The sunflower harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ("tobb", "fx_daily"), ("comtrade", "partners"), ("export", "oil"), (harvest_estimate, ("faostat_crops", "tobb", "fx_daily")), EFFECTS)


def _last_import(tables: ct.Tables) -> str:
    c = tables["comtrade"]
    return str(c.loc[c["flow"] == "M", "date"].max())


AS_OF = ct.as_of_overrides(SPEC)
AS_OF |= {"oil_partners": AS_OF["exports_top"], "supplier_shares": _last_import}

SOURCES = ("tobb", "comtrade", "fpma", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines. With one, the Turkish
# exchange price is the other.
UNIT_VALUE_LINES = (("export", "oil"), ("import", "oil"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
