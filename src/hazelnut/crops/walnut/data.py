"""Walnuts: what their site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["walnut"]
INSHELL, KERNEL = "walnut_inshell", "walnut_kernel"
# The headline is the import value in shell. Only Gaziantep's exchange has walnut prices in our data, and it is
# falling silent there: 44 trading days in 2024, 34 in 2025, 12 in 2026.
SPEC = ct.TableSpec(
    price="import_value",
    headline=INSHELL,
    products={"080231": INSHELL, "080232": KERNEL},
    top_export=INSHELL,
    top_import=INSHELL,
    second_export=KERNEL,
    fao_item="Walnuts, in shell",
    farm="walnut",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
FOLDER = Path(__file__).parent
FIRST_VALUE = "2011-03"  # until then most months and sellers stand near one value, it seems a customs minimum
SHELL_FACTOR = 2.0  # kg in shell for 1 kg of kernels: FAO, Technical Conversion Factors, Turkey: 50%


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables without the thin exchange prices, and the two lists copied by hand."""
    tables = ct.load_store(slug, root, today)
    tables.pop("tobb", None)
    return tables | {"usda_harvest": pd.read_csv(FOLDER / "usda_harvest.csv"),
                     "duty_steps": pd.read_csv(FOLDER / "duty_steps.csv")}


def real_values(tables: ct.Tables) -> ct.Tables:
    """The tables without the imports of the years in which their value was a fixed customs one."""
    c = tables["comtrade"]
    fixed = (c["flow"] == "M") & (c["date"].astype(str).str[:7] < FIRST_VALUE)
    return {**tables, "comtrade": c[~fixed]}


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(real_values(tables), CROP, SPEC)


def production_by_year(tables: ct.Tables) -> pd.DataFrame:
    return ct.production_by_year(real_values(tables), CROP, SPEC)


def unit_values(tables: ct.Tables) -> pd.DataFrame:
    """The shared table without the fixed customs values and without months of less than 5 tonnes."""
    t = ct.trade_monthly(real_values(tables), SPEC.products)
    return ct.unit_values(t[t["net_kg"] >= SPEC.min_tonnes * 1000])


def season_supply(tables: ct.Tables) -> pd.DataFrame:
    """Tonnes of every whole season, September to August; ``year`` is the harvest's. ``imported_t`` and ``exported_t``
    are counted in shell (in shell + factor x kernels). ``usda_t`` is the USDA's count of the harvest."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[t["partner"] == "World"]
    month = pd.PeriodIndex(t["month"], freq="M")
    t = t.assign(year=month.year - (month.month < CROP.season_start))
    whole = t.groupby("year")["month"].nunique()
    kg = t.pivot_table(index="year", columns=["flow", "product"], values="net_kg", aggfunc=lambda s: s.sum(skipna=False))
    kg = kg.reindex(columns=[(f, p) for f in ("import", "export") for p in (INSHELL, KERNEL)], fill_value=0.0)
    kg = kg.fillna(0.0)[whole == 12] / 1000
    in_shell = {f: kg[(f, INSHELL)] + SHELL_FACTOR * kg[(f, KERNEL)] for f in ("import", "export")}
    harvest = ct.production_by_year(real_values(tables), CROP, SPEC).set_index("year")["production_t"]
    out = pd.DataFrame({
        "harvest_t": harvest.reindex(kg.index), "inshell_t": kg[("import", INSHELL)], "kernel_t": kg[("import", KERNEL)],
        "imported_t": in_shell["import"], "exported_t": in_shell["export"],
        "usda_t": tables["usda_harvest"].set_index("year")["usda_t"].reindex(kg.index)})
    out["harvest_change"] = out["harvest_t"].pct_change(fill_method=None)
    out["import_change"] = out["imported_t"].pct_change(fill_method=None)
    return out.dropna(subset=["harvest_t"]).reset_index()


def duty_monthly(tables: ct.Tables) -> pd.DataFrame:
    """The import value in shell by month, and the same with the duty: value x (1 + rate) + levy. It starts with the
    first whole month of the rule of July 2021. The lowest value for customs that USDA reported is left out."""
    steps = tables["duty_steps"]
    steps = steps[(steps["currency"] == "USD") & (steps["full_month"] >= "2021-08")].sort_values("full_month")
    p = headline(tables)
    p = p.loc[p["month"] >= steps["full_month"].iloc[0], ["month", "usd_kg"]]
    row = steps["full_month"].searchsorted(p["month"], side="right") - 1
    rate, levy = steps["rate"].to_numpy()[row], steps["levy"].to_numpy()[row] / 1000
    return p.assign(rate=rate, levy_usd_kg=levy, with_duty_usd_kg=p["usd_kg"] * (1 + rate) + levy).reset_index(drop=True)


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "prices_monthly": (headline, PRICED),
    "production_by_year": (production_by_year, ("faostat_crops", *PRICED)),
    "unit_values": (unit_values, TRADED),
    "season_supply": (season_supply, ("faostat_crops", "usda_harvest", *PRICED)),
    "duty_monthly": (duty_monthly, ("duty_steps", *PRICED)),
    "duty_steps": (lambda t: t["duty_steps"], ("duty_steps",)),
}
AS_OF = ct.as_of_overrides(SPEC)

EFFECTS = (ot.Effect("walnut_frost_2025", "import", INSHELL, "2025-05"),
           ot.Effect("walnut_duty_2023", "import", INSHELL, "2023-11"))


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The next walnut harvest from the last ones, the newest estimate included."""
    return ol.harvest_estimate(production_by_year(tables).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, TRADED, ("export", INSHELL), (harvest_estimate, ("faostat_crops", *PRICED)), EFFECTS)

SOURCES = ("comtrade_totals", "farm", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("import", INSHELL), ("export", INSHELL))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
