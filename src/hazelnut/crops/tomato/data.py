"""Tomatoes and paste: what their site tables are built from."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd

from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["tomato"]
SPEC = ct.TableSpec(
    price="wholesale",
    headline="tomato",
    farm="tomato",
    # 200290 is every preserved tomato except whole ones and pieces: paste and purée.
    products={"070200": "tomato_fresh", "200290": "tomato_paste"},
    top_export="tomato_fresh",
    second_export="tomato_paste",
    top_import="tomato_fresh",  # the pages set imports beside exports, so both are the same product
    fao_item="Tomatoes",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
RUSSIA = "Russian Federation"
VINE = "DOMATES SALKIM"  # the kind İzmir lists in almost every month; the others come and go


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def price_chain(tables: ct.Tables) -> pd.DataFrame:
    """The table tomato in USD per kg at three points: farm, İzmir market (vine tomatoes only), border (the
    export value of fresh tomatoes). A month one of them lacks is empty there."""
    market = tables["izmir"]
    vine = headline({**tables, "izmir": market[market["name"] == VINE]})
    export = ct.headline_monthly(tables, CROP, replace(SPEC, price="export_value", headline="tomato_fresh"))
    points = {"farm_usd": ct.farm_monthly(tables, SPEC.farm), "vine_usd": vine, "export_usd": export}
    joined = pd.concat({name: df.set_index("month")["usd_kg"] for name, df in points.items()}, axis=1)
    return joined.sort_index().rename_axis("month").reset_index()


def farm_shares(tables: ct.Tables) -> pd.DataFrame:
    """The farm price as a share of the other two, by calendar year. Only years with all three in
    every month: tomatoes cost far less in summer, so half a year is not comparable."""
    full = price_chain(tables).dropna()
    years = full.groupby(full["month"].str[:4].astype(int))
    mean = years[["farm_usd", "vine_usd", "export_usd"]].mean()[years.size() == 12]
    if mean.empty:
        raise ValueError("no year has all three prices in every month")
    return pd.DataFrame({"of_market": mean["farm_usd"] / mean["vine_usd"],
                         "of_export": mean["farm_usd"] / mean["export_usd"]}).rename_axis("year").reset_index()


def russia_yearly(tables: ct.Tables) -> pd.DataFrame:
    """Fresh tomato exports to Russia and to everyone else, tonnes. Only each year's ten largest buyers
    are stored, so a year without Russia among them is empty for Russia, not zero."""
    t = ct.trade_yearly(tables, SPEC.products)
    t = t[(t["flow"] == "export") & (t["product"] == "tomato_fresh")]
    kg = t.pivot_table(index="year", columns="partner", values="net_kg").reindex(columns=["World", RUSSIA])
    usd = t[t["partner"] == "World"].set_index("year")["usd"]
    return pd.DataFrame({"russia_t": kg[RUSSIA] / 1000, "others_t": (kg["World"] - kg[RUSSIA].fillna(0)) / 1000,
                         "total_t": kg["World"] / 1000, "usd": usd}).reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "price_chain": (price_chain, ("farm", *PRICED, *TRADED)),
    "farm_shares": (farm_shares, ("farm", *PRICED, *TRADED)),
    "russia_yearly": (russia_yearly, TRADED),
}
AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = (ot.Effect("tomato_russian_ban", "export", "tomato_fresh", "2016-01"),)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The tomato harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, lambda tables: ct.trade_monthly(tables, SPEC.products), PRICED, TRADED, ("export", "tomato_paste"),
    (harvest_estimate, ("faostat_crops", *PRICED)), EFFECTS)

SOURCES = ("izmir", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "tomato_fresh"), ("export", "tomato_paste"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
