"""Dried figs: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import prices as px
from hazelnut.ingest import store, world
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["dried-fig"]
SPEC = ct.TableSpec(
    headline="dried_fig",             # natural dried figs in Aydın
    products={"080420": "fig"},       # fresh and dried figs share this code
    top_export="fig",
    top_import="fig",
    fao_item="Figs",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

# Until 2009 "natural" also holds sales at the processed price: 1.5 and 9 lira in one month.
FIRST_DAY = "2010-01-01"
# Not joined: in the 37 months both have (2017 to 2026), Nazilli's natural figs cost 1.85 times Aydın's
# in the middle month, and it has no sales from 2020 to 2023.
HEADLINE_EXCHANGE, OTHER_EXCHANGE = "AYDIN", "NAZILLI"
EU_BUYERS = ("Germany", "France", "Italy", "Netherlands")  # among the ten largest buyers in every year


def natural(tobb: pd.DataFrame, exchange: str) -> pd.DataFrame:
    """The natural dried figs of one exchange, without the years that mix grades."""
    keep = (tobb["product"] == "natural") & (tobb["exchange"] == exchange) & (tobb["date"] >= FIRST_DAY)
    return tobb[keep].assign(product=SPEC.headline).reset_index(drop=True)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables: Aydın as the crop's price, Nazilli beside it as a table of its own."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tobb = tables["tobb"]
        tables["tobb"], tables["nazilli"] = natural(tobb, HEADLINE_EXCHANGE), natural(tobb, OTHER_EXCHANGE)
    return tables


def exchange_and_export(tables: ct.Tables) -> pd.DataFrame:
    """Aydın's price, Nazilli's price and the export value of each month, and Aydın's price as a share of
    the export value. A month without one of them stays empty there."""
    aydin = ct.prices_monthly(tables, SPEC.headline, CROP.season_start).set_index("month")["usd_kg"].dropna()
    nazilli = px.exchange_monthly(px.clean_daily(tables["nazilli"])[0]).set_index("month")["try_kg"]
    units = ct.unit_values(ct.trade_monthly(tables, SPEC.products))
    export = units[units["flow"] == "export"].set_index("month")["usd_per_kg"]
    months = pd.period_range(aydin.index.min(), max(aydin.index.max(), nazilli.index.max()), freq="M").astype(str)
    out = pd.DataFrame({"aydin_usd": aydin, "nazilli_try": nazilli, "export_usd": export}).reindex(months)
    fx = world.fx_monthly(tables["fx_daily"]).set_index("month").reindex(months)
    out["nazilli_usd"] = out["nazilli_try"] / fx["usd_try"]
    out["nazilli_eur"] = out["nazilli_try"] / fx["eur_try"]
    out["export_eur"] = out["export_usd"] / fx["eur_usd"]
    out["of_export"] = out["aydin_usd"] / out["export_usd"]
    return out.rename_axis("month").reset_index()


def eu_buyers(tables: ct.Tables) -> pd.DataFrame:
    """Figs sold to the four steady EU buyers and to everyone else per year, in tonnes. A year in which one
    of the four was not among the ten largest stays empty: its weight is not known."""
    t = ct.trade_yearly(tables, SPEC.products)
    t = t[t["flow"] == "export"].pivot(index="year", columns="partner", values="net_kg") / 1000
    four = t.reindex(columns=list(EU_BUYERS)).sum(axis=1, skipna=False)
    return pd.DataFrame({"eu4_t": four, "others_t": t["World"] - four, "total_t": t["World"],
                         "eu4_share": four / t["World"]}).reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "exchange_and_export": (exchange_and_export, ("tobb", "nazilli", "fx_daily", *ct.TRADED)),
    "eu_buyers": (eu_buyers, ct.TRADED),
}

AS_OF = ct.as_of_overrides(SPEC) | {"eu_buyers": ct.as_of_overrides(SPEC)["exports_top"]}

# The first full month under each new share of consignments the EU checks.
EFFECTS = (
    ot.Effect("fig_eu_checks_2019", "export", "fig", "2019-07"),
    ot.Effect("fig_eu_checks_2023", "export", "fig", "2023-03"),
    ot.Effect("fig_eu_checks_2024", "export", "fig", "2024-08"),
    ot.Effect("fig_eu_checks_2025", "export", "fig", "2025-09"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The fig harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ("tobb", "fx_daily"), ct.TRADED, ("export", "fig"),
    (harvest_estimate, ("faostat_crops", "tobb", "fx_daily")), EFFECTS)

SOURCES = ("tobb", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "fig"), ("import", "fig"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
