"""Raisins: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["raisin"]
# No ``fao_item``: FAOSTAT has only all grapes, and the shared pages would show them as raisins.
SPEC = ct.TableSpec(
    price="export_value",
    headline="raisin",
    products={"080620": "raisin"},
    top_export="raisin",
    top_import="raisin",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
FOLDER = Path(__file__).parent
MIN_DAYS = 3  # trading days a month's exchange price needs


def seedless_at_izmir(tobb: pd.DataFrame) -> pd.DataFrame:
    """Seedless raisins at İzmir, the exchange with 99.7% of their weight. The other rows are a few seeded raisins."""
    return tobb[(tobb["product"] == "seedless") & (tobb["exchange"] == "IZMIR")].reset_index(drop=True)


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, with one exchange product, and TÜİK's harvests of seedless drying grapes, copied by hand."""
    tables = ct.load_store(slug, root, today)
    if "tobb" in tables:
        tables["tobb"] = seedless_at_izmir(tables["tobb"])
    return tables | {"drying_grapes": pd.read_csv(FOLDER / "drying_grapes.csv")}


def harvest_and_exports(tables: ct.Tables) -> pd.DataFrame:
    """The harvest of seedless drying grapes (fresh weight) and the exports of the season after it, September to
    August; ``year`` is the harvest's. Only whole seasons; one with an unknown weight has no weight. The changes
    are against the year before and need both years."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[(t["partner"] == "World") & (t["flow"] == "export")]
    month = pd.PeriodIndex(t["month"], freq="M")
    by = t.assign(year=month.year - (month.month < CROP.season_start)).groupby("year")
    whole = by.size() == 12
    if not whole.any():
        raise ValueError("no season has 12 months of exports")
    kg, usd = by["net_kg"].sum(min_count=12), by["usd"].sum()
    sold = pd.DataFrame({"exported_t": kg / 1000, "usd_kg": usd / kg})[whole]
    out = sold.assign(harvest_t=tables["drying_grapes"].set_index("year")["fresh_t"].reindex(sold.index).astype(float))
    before = out.reindex(out.index - 1).to_numpy()
    out[["export_change", "value_change", "harvest_change"]] = out.to_numpy() / before - 1
    return out.reset_index()


def exchange_and_export(tables: ct.Tables) -> pd.DataFrame:
    """The export value beside İzmir's price, which ends in 2017. A month with fewer than ``MIN_DAYS`` trading days
    has no exchange price."""
    export = ct.headline_monthly(tables, CROP, SPEC).drop(columns=["season", "exchanges"])
    days = ct.exchange_table(tables, "seedless", "izmir", CROP.season_start).set_index("month")["trade_days"]
    izmir = ct.prices_monthly(tables, "seedless", CROP.season_start).set_index("month")[list(PRICE_COLUMNS)]
    izmir = izmir[days.reindex(izmir.index) >= MIN_DAYS]
    out = export.merge(izmir.add_prefix("exchange_"), left_on="month", right_index=True, how="left")
    return out.assign(of_exchange=out["usd_kg"] / out["exchange_usd_kg"])


def exchange_sales(tables: ct.Tables) -> pd.DataFrame:
    """Per calendar year: İzmir's trading days and tonnes, and the date of the year's last sale."""
    sales = tables["tobb"]
    by = sales[sales["date"] >= ct.FIRST_MONTH].groupby(sales["date"].str[:4].astype(int).rename("year"))
    return pd.DataFrame({"sold_t": by["quantity_kg"].sum() / 1000, "days": by["date"].nunique(),
                         "last_sale": by["date"].max()}).reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "harvest_and_exports": (harvest_and_exports, (*TRADED, "drying_grapes")),
    "exchange_and_export": (exchange_and_export, (*PRICED, "tobb")),
    "exchange_sales": (exchange_sales, ("tobb",)),
}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The harvest of seedless drying grapes from the harvests before it."""
    return ol.harvest_estimate(tables["drying_grapes"].set_index("year")["fresh_t"].astype(float))


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.headline_monthly(tables, CROP, SPEC), lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, TRADED, ("export", "raisin"),
    (harvest_estimate, ("drying_grapes",)))

SOURCES = ("comtrade_totals", "tobb", "tuik", "faostat", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "raisin"), ("import", "raisin"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
