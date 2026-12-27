"""Rice: what its site tables are built from."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["rice"]
SPEC = ct.TableSpec(
    price="import_value",
    headline="rice",
    # Heading 1006: paddy, husked, milled and broken rice together. ``kinds`` and ``kinds_un`` tell them apart.
    products={"1006": "rice"},
    top_export="rice",
    top_import="rice",
    fao_item="Rice",  # FAOSTAT and TÜİK count the harvest as paddy
    farm="paddy",
    # No world_series: it would compare levels, and the import value mixes paddy with milled rice.
)

FOLDER = Path(__file__).parent
INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
THAI = "rice_thai5"
# The duty cuts open to every importer, whole months only (days and sources in events.csv), and the duty on milled rice.
CUTS = (("2018-01", "2018-06", 0.15), ("2021-01", "2021-04", 0.15), ("2023-01", "2023-08", 0.0))


def load_store(slug: str, root: Path = store.STORE, today=None) -> ct.Tables:
    """The shared tables, with the World Bank series from 2005 on and the two tables copied by hand."""
    tables = ct.load_store(slug, root, today)
    if "world" in tables:
        tables["world"] = tables["world"][tables["world"]["date"] >= ct.FIRST_MONTH].reset_index(drop=True)
    return tables | {name: pd.read_csv(FOLDER / f"{name}.csv") for name in ("kinds", "kinds_un")}


def headline(tables: ct.Tables) -> pd.DataFrame:
    return ct.headline_monthly(tables, CROP, SPEC)


def imports_monthly(tables: ct.Tables) -> pd.DataFrame:
    """Rice bought abroad each month, in tonnes; a month without a weight is empty."""
    return ot.reported_tonnes(ct.trade_monthly(tables, SPEC.products), "import", "rice").rename(
        "tonnes").rename_axis("month").reset_index().astype({"month": str})


def duty_cuts(tables: ct.Tables) -> pd.DataFrame:
    """For each duty cut: imports during it and in the same months a year before and after (tonnes), its last
    month and the month that followed, the fall between them, how many of all month-to-month changes were at
    least as deep a fall, and the years up to three before or after, without any cut in those months, that
    imported more."""
    s = imports_monthly(tables).set_index("month")["tonnes"]
    s.index = pd.PeriodIndex(s.index, freq="M")
    change = (s / s.shift(1) - 1).dropna()
    in_cuts = {m for first, last, _ in CUTS for m in pd.period_range(first, last, freq="M")}
    rows = []
    for first, last, duty in CUTS:
        a, b = pd.Period(first, "M"), pd.Period(last, "M")
        same = {name: s.loc[a + 12 * k:b + 12 * k].sum(min_count=len(pd.period_range(a, b)))
                for name, k in (("during_t", 0), ("before_t", -1), ("after_t", 1))}
        fall = s[b + 1] / s[b] - 1
        near = [pd.period_range(a + 12 * k, b + 12 * k, freq="M") for k in (-3, -2, -1, 1, 2, 3)]
        higher = [m[0].year for m in near if not in_cuts & set(m) and s.reindex(m).sum(min_count=len(m)) > same["during_t"]]
        rows.append({"first": first, "last": last, "duty": duty, **same, "last_month_t": s[b], "next_month_t": s[b + 1],
                     "change": fall, "as_deep": int((change <= fall).sum()), "changes": len(change),
                     "higher_years": " ".join(map(str, higher))})
    return pd.DataFrame(rows)


def kinds(tables: ct.Tables) -> pd.DataFrame:
    """Paddy and rice (husked, milled and broken) by season, named after its September: tonnes in and out."""
    k = tables["kinds"]
    return pd.DataFrame({"year": k["year"], "paddy_in_t": k["paddy_in_kg"] / 1000,
                         "rice_in_t": k["rice_in_kg"] / 1000, "rice_out_t": k["rice_out_kg"] / 1000})


def kind_shares(tables: ct.Tables) -> pd.DataFrame:
    """Each kind's share of the import weight by calendar year, and the import value per kilo of all kinds
    together, which is how our monthly figure is made, and of all but the paddy."""
    wide = tables["kinds_un"].pivot(index="year", columns="kind", values=["import_kg", "import_usd"]).fillna(0)
    kg, usd = wide["import_kg"], wide["import_usd"]
    out = kg.div(kg.sum(axis=1), axis=0)[["milled", "husked", "paddy", "broken"]]
    return out.assign(all_usd_kg=usd.sum(axis=1) / kg.sum(axis=1), rice_usd_kg=usd.drop(columns="paddy").sum(axis=1)
                      / kg.drop(columns="paddy").sum(axis=1)).reset_index()


def price_changes(tables: ct.Tables) -> pd.DataFrame:
    """The mean farm price of paddy and the mean Thai price of milled rice by calendar year, both in dollars and
    as multiples of their own 2005 mean, and their change on the year before. Full years only."""
    farm = ct.farm_monthly(tables, SPEC.farm, CROP.season_start).set_index("month")["usd_kg"]
    world = tables["world"]
    thai = world[world["series"] == THAI].set_index("date")["value"]
    monthly = pd.concat({"paddy": farm, "thai": thai}, axis=1).dropna()
    by_year = monthly.groupby(monthly.index.str[:4].astype(int))
    yearly = by_year.mean()[by_year.size() == 12]
    out = pd.concat([yearly.add_suffix("_usd_kg"), (yearly / yearly.iloc[0]).add_suffix("_multiple"),
                     yearly.pct_change(fill_method=None).add_suffix("_change")], axis=1)
    return out.rename_axis("year").reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "imports_monthly": (imports_monthly, TRADED),
    "duty_cuts": (duty_cuts, TRADED),
    "kinds": (kinds, ("kinds",)),
    "kind_shares": (kind_shares, ("kinds_un",)),
    "price_changes": (price_changes, ("farm", "world", "fx_daily")),
}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The paddy harvest from the last harvests only."""
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    headline, lambda tables: ct.trade_monthly(tables, SPEC.products), PRICED, TRADED, ("export", "rice"),
    (harvest_estimate, ("faostat_crops", *PRICED)))

SOURCES = ("comtrade_totals", "farm", "worldbank", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("import", "rice"), ("export", "rice"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
