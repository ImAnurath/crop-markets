"""Maize: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["maize"]
SPEC = ct.TableSpec(
    headline="maize",
    products={"1005": "maize"},
    top_export="maize",
    top_import="maize",
    world_series="maize_us",
    fao_item="Maize (corn)",
    farm="maize",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

MIN_TRADE_DAYS = 3
# The low-duty quotas open to every importer (sources in events.csv). Outside them the duty is 130%.
QUOTAS = (("2024-10-10", "2024-12-31"), ("2025-03-19", "2025-07-31"), ("2026-04-20", "2026-07-31"))
RULES_CHECKED = "2026-12"  # the last month QUOTAS was checked for; later months have no rule yet
DUTY_FROM, FULL_DUTY = "2022-01", "2023-05"
UNIT_VALUES_FROM = "2012-01"


def one_grade(tobb: pd.DataFrame) -> pd.DataFrame:
    """Yellow and dry maize as one product, without the months of an exchange with fewer than
    ``MIN_TRADE_DAYS`` trading days: one or two sales are not a month's price.

    They are two names for the same goods: most exchanges use only one, and Adana wrote "dry" until 2010
    and "yellow" in 2012. In the 19 months in which one exchange has both, the median price ratio is 1.01."""
    days = tobb.groupby(["exchange", tobb["date"].astype(str).str[:7]])["date"].transform("nunique")
    return tobb[days >= MIN_TRADE_DAYS].assign(product=SPEC.headline).reset_index(drop=True)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables with one grade of maize. The World Bank series starts in 1960, the rest in 2005."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tables["tobb"] = one_grade(tables["tobb"])
    if "world" in tables:
        tables["world"] = tables["world"][tables["world"]["date"] >= ct.FIRST_MONTH].reset_index(drop=True)
    return tables


def quota_open(month: pd.Period) -> bool:
    """Whether a low-duty quota was open for at least half of the month."""
    first, last = month.start_time.normalize(), month.end_time.normalize()
    days = max((min(last, pd.Timestamp(end)) - max(first, pd.Timestamp(start))).days + 1 for start, end in QUOTAS)
    return 2 * days >= month.days_in_month


def unit_values(tables: ct.Tables) -> pd.DataFrame:
    """The export and import value per kilo from 2012 on: before, a few small loads, likely seed, were worth
    up to $3.50 a kilo and hide every later change."""
    values = ct.unit_values(ct.trade_monthly(tables, SPEC.products))
    return values[values["month"].astype(str) >= UNIT_VALUES_FROM].reset_index(drop=True)


def duty_months(tables: ct.Tables) -> pd.DataFrame:
    """Maize bought and sold abroad each month, in tonnes, and the import duty that applied: "before"
    May 2023, "full" (130%), "quota" (a low-duty quota was open), or empty where it was not checked."""
    trade = ct.trade_monthly(tables, SPEC.products)
    out = pd.DataFrame({name: ot.reported_tonnes(trade, flow, "maize")
                        for name, flow in (("imported_t", "import"), ("exported_t", "export"))})
    out = out[out.index >= pd.Period(DUTY_FROM, "M")]
    rule = lambda m: ("before" if m < pd.Period(FULL_DUTY, "M") else None if m > pd.Period(RULES_CHECKED, "M")  # noqa: E731
                      else "quota" if quota_open(m) else "full")
    out["rule"] = [rule(m) for m in out.index]
    return out.rename_axis("month").reset_index().astype({"month": str})


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "duty_months": (duty_months, ct.TRADED), "unit_values": (unit_values, ct.TRADED)}

AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = (ot.Effect("maize_duty_130", "import", "maize", "2023-05"),)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The maize harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.prices_monthly(tables, SPEC.headline, CROP.season_start),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ("tobb", "fx_daily"), ct.TRADED, ("export", "maize"),
    (harvest_estimate, ("faostat_crops", "tobb", "fx_daily")), EFFECTS)

SOURCES = ("tobb", "farm", "comtrade_totals", "worldbank", "faostat", "tuik", "ecb")
# The trade page's unit values. The other line is the exchange price: exports were small before 2013 and
# often worth $2 to $3 a kilo (code 1005 includes seed), far from a grain price.
UNIT_VALUE_LINES = (("import", "maize"),)
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
