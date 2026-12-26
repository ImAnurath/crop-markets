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
    price="export_value",                 # Aydın has hardly any sales left; Nazilli sells another quality
    headline="dried_fig",
    products={"080420": "dried_fig"},     # fresh and dried figs share this code
    top_export="dried_fig",
    top_import="dried_fig",
    fao_item="Figs",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED

# Until 2009 "natural" also holds sales at the processed price: 1.5 and 9 lira in one month.
FIRST_DAY = "2010-01-01"
# Not joined: in the 27 months both have, Nazilli's natural figs cost 1.92 times Aydın's in the middle
# month, and it has no sales from 2020 to 2023.
EXCHANGES = ("AYDIN", "NAZILLI")
MIN_DAYS = 3  # a month with fewer trading days has no price
EU_BUYERS = ("Germany", "France", "Italy", "Netherlands")  # among the ten largest buyers in every year


def natural(tobb: pd.DataFrame, exchange: str) -> pd.DataFrame:
    """The natural dried figs of one exchange, without the years that mix grades."""
    keep = (tobb["product"] == "natural") & (tobb["exchange"] == exchange) & (tobb["date"] >= FIRST_DAY)
    return tobb[keep].assign(product=SPEC.headline).reset_index(drop=True)


def priced(sales: pd.DataFrame) -> pd.DataFrame:
    """The sales of the months with at least MIN_DAYS trading days."""
    days = sales.groupby(sales["date"].str[:7])["date"].transform("nunique")
    return sales[days >= MIN_DAYS].reset_index(drop=True)


def quiet_spell(sales: pd.DataFrame, until: str) -> pd.DataFrame:
    """The latest months in a row with too few trading days for a price: the first of them, its trading days
    until ``until``, and those of the same days one year before. ``since`` is empty if the last month has a price."""
    days = pd.PeriodIndex(sales["date"].drop_duplicates().sort_values(), freq="D")
    counts = pd.Series(1, index=days.asfreq("M")).groupby(level=0).sum()
    month = last = pd.Period(until, freq="M")
    while month > pd.Period(FIRST_DAY, freq="M") and counts.get(month, 0) < MIN_DAYS:
        month -= 1
    start = (month + 1).strftime("%Y-%m")
    before = sales["date"].between(f"{int(start[:4]) - 1}{start[4:]}-01", f"{int(until[:4]) - 1}{until[4:]}")
    return pd.DataFrame({"since": [start if month < last else None], "until": [until],
                         "days": [sales.loc[sales["date"] >= f"{start}-01", "date"].nunique()],
                         "days_before": [sales.loc[before, "date"].nunique()]})


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, with one table of natural figs per exchange, holding only months with enough
    trading days, and how long Aydın has been quiet."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tobb = tables["tobb"]
        aydin, nazilli = (natural(tobb, exchange) for exchange in EXCHANGES)
        tables["tobb"], tables["nazilli"] = priced(aydin), priced(nazilli)
        tables["aydin_quiet"] = quiet_spell(aydin, tobb["date"].max())
    return tables


def exchange_and_export(tables: ct.Tables) -> pd.DataFrame:
    """The export value, Aydın's price and Nazilli's price of each month, and Aydın's price as a share of
    the export value. A month without one of them stays empty there."""
    money = ["try_kg", "usd_kg", "eur_kg"]
    aydin = ct.prices_monthly(tables, SPEC.headline, CROP.season_start).set_index("month")[money]
    nazilli = px.exchange_monthly(px.clean_daily(tables["nazilli"])[0]).set_index("month")["try_kg"]
    export = ct.headline_monthly(tables, CROP, SPEC).set_index("month")[money]
    months = pd.period_range(aydin.index.min(), max(aydin.index.max(), nazilli.index.max(), export.index.max()),
                             freq="M").astype(str)
    fx = world.fx_monthly(tables["fx_daily"]).set_index("month").reindex(months)
    out = pd.DataFrame({"usd_try": fx["usd_try"]})
    for name, prices in (("aydin", aydin), ("export", export)):
        for column in money:
            out[f"{name}_{column[:3]}"] = prices[column].reindex(months)
    out["nazilli_try"] = nazilli.reindex(months)
    out["nazilli_usd"] = out["nazilli_try"] / fx["usd_try"]
    out["nazilli_eur"] = out["nazilli_try"] / fx["eur_try"]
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
    "exchange_and_export": (exchange_and_export, ("tobb", "nazilli", "fx_daily", *TRADED)),
    "aydin_quiet": (lambda tables: tables["aydin_quiet"], ("tobb",)),
    "eu_buyers": (eu_buyers, TRADED),
}

AS_OF = ct.as_of_overrides(SPEC) | {"eu_buyers": ct.as_of_overrides(SPEC)["exports_top"]}

# The first full month under each new share of consignments the EU checks. 2023 started from 20%: Annex II
# of 2019/1793 as in force on 26 October 2020 (legislation.gov.uk) lists Turkish dried figs at 20.
EFFECTS = (
    ot.Effect("fig_eu_checks_2019", "export", "dried_fig", "2019-07"),
    ot.Effect("fig_eu_checks_2023", "export", "dried_fig", "2023-03"),
    ot.Effect("fig_eu_checks_2024", "export", "dried_fig", "2024-08"),
    ot.Effect("fig_eu_checks_2025", "export", "dried_fig", "2025-09"),
)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The fig harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.headline_monthly(tables, CROP, SPEC),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, TRADED, ("export", "dried_fig"),
    (harvest_estimate, ("faostat_crops", *PRICED)), EFFECTS)

SOURCES = ("comtrade_totals", "tobb", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "dried_fig"), ("import", "dried_fig"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
