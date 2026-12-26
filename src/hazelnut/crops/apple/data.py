"""Apples and apple juice: what their site tables are built from."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops
from hazelnut.site.seasons import season_start

CROP = load_crops()["apple"]
SPEC = ct.TableSpec(
    price="wholesale",
    # Golden and Starking both have every month since 2005; Golden has the farm price in more of them.
    headline="golden",
    farm="golden",
    # 200971 is juice as it is drunk (up to 20 Brix), 200979 stronger juice, mostly concentrate.
    products={"080810": "apple_fresh", "200971": "apple_juice", "200979": "apple_juice"},
    top_export="apple_juice",  # earns more than fresh apples, and the only one that is also bought in quantity
    top_import="apple_juice",
    second_export="apple_fresh",
    fao_item="Apples",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
DROUGHT_SOURCE = (
    "https://bianet.org/haber/turkey-sees-sharp-decline-in-fruit-production-in-2025-after-widespread-frost-315029")

# Kilos of apples in a kilo of juice. Agriculture Canada, Working Paper 10/85: apples give 70% of their weight
# as juice, and 6.6 t of apples an hour make 750 kg of 71 Brix concentrate.
FACTOR_SOURCE = "https://ageconsearch.umn.edu/record/243930/files/aafc-mewp-10-85.pdf"
APPLES_PER_KG = {"juice": 1 / 0.70, "concentrate": 6.6 / 0.75}
# The paper's Argentine factories need about 9.8 kg; sweeter apples and better presses need less than 8.8.
CONCENTRATE_RANGE = (7, 10)
STRENGTHS = {"080810": "fresh", "200971": "juice", "200979": "concentrate"}


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def season_trade(tables: ct.Tables) -> pd.DataFrame:
    """Trade from September to August, tonnes, by the year the season starts: fresh apples and juice sold, juice
    bought, and the apples in the juice sold minus those in the juice bought. Only seasons with all twelve
    months of both exports; a month without a weight makes its season unknown. ``juice_low_t`` and ``juice_high_t``
    are those apples at the ends of ``CONCENTRATE_RANGE``; ``juice_gross_t`` leaves the imports in."""
    t = ct.trade_monthly(tables, STRENGTHS)
    t = t[t["partner"] == "World"]
    t = t.assign(year=season_start(pd.PeriodIndex(t["month"], freq="M"), CROP.season_start))
    months = t[t["flow"] == "export"].groupby(["year", "product"])["month"].nunique().unstack()
    kg = t.groupby(["year", "flow", "product"])["net_kg"].sum(skipna=False)

    def tonnes(flow: str, product: str) -> pd.Series:
        """No row at all is no trade; a row without a weight stays unknown."""
        part = kg[kg.index.isin([flow], level="flow") & kg.index.isin([product], level="product")]
        return part.droplevel(["flow", "product"]).reindex(months.index, fill_value=0.0) / 1000

    def apples(per_concentrate: float, imports: int = 1) -> pd.Series:
        factors = APPLES_PER_KG | {"concentrate": per_concentrate}
        return sum(f * (tonnes("export", p) - imports * tonnes("import", p)) for p, f in factors.items())

    out = pd.DataFrame({
        "fresh_t": tonnes("export", "fresh"),
        "juice_t": tonnes("export", "juice") + tonnes("export", "concentrate"),
        "juice_import_t": tonnes("import", "juice") + tonnes("import", "concentrate"),
        "juice_apples_t": apples(APPLES_PER_KG["concentrate"]),
        "juice_low_t": apples(CONCENTRATE_RANGE[0]), "juice_high_t": apples(CONCENTRATE_RANGE[1]),
        "juice_gross_t": apples(APPLES_PER_KG["concentrate"], imports=0)})
    full = (months["fresh"] == 12) & (months["concentrate"] == 12)
    return out[full].rename_axis("year").reset_index()


def harvest_use(tables: ct.Tables) -> pd.DataFrame:
    """Each harvest's parts: fresh exports, the apples in exported juice after taking off imported juice, the rest;
    and the juice part at the ends of its range and with the imports left in."""
    p = ct.production_by_year(tables, CROP, SPEC)[["year", "production_t"]]
    d = season_trade(tables).merge(p, on="year").dropna()
    fresh, juice, low, high, gross = (d[f"{c}_t"] / d["production_t"] for c in (
        "fresh", "juice_apples", "juice_low", "juice_high", "juice_gross"))
    return pd.DataFrame({"year": d["year"], "production_t": d["production_t"], "fresh": fresh, "juice": juice,
                         "rest": 1 - fresh - juice, "juice_low": low, "juice_high": high,
                         "juice_gross": gross}).reset_index(drop=True)


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "season_trade": (season_trade, TRADED),
    "harvest_use": (harvest_use, ("faostat_crops", *PRICED, *TRADED)),
}
AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = tuple(ot.Effect("apple_april_frost", "export", product, "2025-05")
                for product in ("apple_fresh", "apple_juice"))


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The apple harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, lambda tables: ct.trade_monthly(tables, SPEC.products), PRICED, TRADED, ("export", "apple_juice"),
    (harvest_estimate, ("faostat_crops", *PRICED)), EFFECTS)

SOURCES = ("izmir", "farm", "comtrade_totals", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "apple_fresh"), ("export", "apple_juice"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
