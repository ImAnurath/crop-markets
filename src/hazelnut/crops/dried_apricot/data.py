"""Dried apricots: what its site tables are built from."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["dried-apricot"]
# No ``fao_item`` and no ``farm``: both are of fresh apricots, and the shared pages would show them as dried ones.
SPEC = ct.TableSpec(
    price="export_value",
    headline="dried_apricot",
    products={"081310": "dried_apricot"},
    top_export="dried_apricot",
    top_import="dried_apricot",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
FOLDER = Path(__file__).parent
HARVEST_MONTHS = ("06", "07", "08")
SHOWN = 8  # exporting countries named in the world chart


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, and three copied by hand: every reporting country's yearly exports (UN Comtrade, 081310),
    what all countries bought from the sellers that do not report, and the newest fresh harvests, which FAOSTAT
    does not have yet."""
    return ct.load_store(slug, root, today) | {
        name: pd.read_csv(FOLDER / f"{name}.csv") for name in ("world_exports", "not_reporting", "fresh_harvest")}


def season_trade(tables: ct.Tables) -> pd.DataFrame:
    """Exports by season (August to July; ``year`` is the one it starts in), whole seasons only, beside the farm
    price of the fresh apricots picked just before: the mean of June, July and August, empty if one is missing."""
    t = ct.trade_monthly(tables, SPEC.products)
    t = t[t["partner"] == "World"]
    month = pd.PeriodIndex(t["month"], freq="M")
    t = t.assign(year=month.year - (month.month < CROP.season_start))
    by = t.groupby(["flow", "year"])
    whole = by.sum(numeric_only=True, min_count=1)[by.size() == 12]
    whole["net_kg"] = by["net_kg"].sum(min_count=12)
    sold = whole.xs("export", level="flow")
    if sold.empty:
        raise ValueError("no season has 12 months of exports")
    farm = ct.farm_monthly(tables, "fresh")
    farm = farm[farm["month"].str[5:].isin(HARVEST_MONTHS)].dropna(subset=["usd_kg"])
    picked = farm.groupby(farm["month"].str[:4].astype(int))["usd_kg"]
    fresh = picked.mean()[picked.size() == len(HARVEST_MONTHS)]
    return pd.DataFrame({"exported_t": sold["net_kg"] / 1000, "export_usd": sold["usd"], "usd_kg": sold["usd"] / sold["net_kg"],
                         "fresh_usd_kg": fresh.reindex(sold.index)}).reset_index()


def fresh_harvest(tables: ct.Tables) -> pd.DataFrame:
    """Turkey's harvest of fresh apricots, for eating and drying together."""
    f = tables["faostat_crops"]
    f = f[(f["item"] == "Apricots") & (f["element"] == "Production") & (f["area_code"] == ct.TURKEY)]
    fao = pd.DataFrame({"year": f["year"].astype(int), "fresh_t": f["value"].astype(float), "estimate": False})
    newer = tables["fresh_harvest"]
    newer = newer[newer["year"] > fao["year"].max()][["year", "fresh_t", "estimate"]]
    return pd.concat([fao, newer]).sort_values("year").reset_index(drop=True)


def recent_harvest(tables: ct.Tables) -> pd.DataFrame:
    """The harvests since the export data starts, for the chart."""
    return fresh_harvest(tables).query(f"year >= {ct.FIRST_MONTH[:4]}").reset_index(drop=True)


def world_shares(tables: ct.Tables) -> pd.DataFrame:
    """Each year's largest exporters and "Other": their share of all reported dollars and of the weight."""
    parts = []
    for year, d in tables["world_exports"].groupby("year"):
        top = ct.with_other(d.set_index("partner")[["net_kg", "usd"]].sort_values("usd", ascending=False), SHOWN)
        parts.append(top.assign(year=year, share=top["usd"] / top["usd"].sum(), weight_share=top["net_kg"] / top["net_kg"].sum(),
                                countries=len(d)).rename_axis("partner").reset_index())
    return pd.concat(parts, ignore_index=True)[["year", "partner", "net_kg", "usd", "share", "weight_share", "countries"]]


def wider_share(tables: ct.Tables) -> pd.DataFrame:
    """Turkey's share if what others bought from the sellers that do not report counts as their exports."""
    more = tables["not_reporting"].groupby("year")[["net_kg", "usd"]].sum()
    w = tables["world_exports"][tables["world_exports"]["year"].isin(more.index)]
    turkey = w[w["partner"] == "Türkiye"].set_index("year")[["net_kg", "usd"]]
    out = turkey / (w.groupby("year")[["net_kg", "usd"]].sum() + more)
    return out.rename(columns={"usd": "share", "net_kg": "weight_share"})[["share", "weight_share"]].reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "season_trade": (season_trade, (*TRADED, "farm", "fx_daily")),
    "fresh_harvest": (recent_harvest, ("faostat_crops", "fresh_harvest")),
    "world_shares": (world_shares, ("world_exports",)),
    "wider_share": (wider_share, ("world_exports", "not_reporting")),
}
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables: ct.Tables) -> pd.DataFrame:
    """The harvest of fresh apricots from all harvests before (its range needs a long history)."""
    return ol.harvest_estimate(fresh_harvest(tables).set_index("year")["fresh_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.headline_monthly(tables, CROP, SPEC), lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, TRADED, ("export", "dried_apricot"),
    (harvest_estimate, ("faostat_crops", "fresh_harvest")))

SOURCES = ("comtrade_totals", "farm", "faostat", "tuik", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "dried_apricot"), ("import", "dried_apricot"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
