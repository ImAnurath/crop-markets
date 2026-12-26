"""Pasta and semolina: what their site tables are built from. There is no harvest: pasta comes from mills."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

from hazelnut.ingest import comtrade, store
from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["pasta"]
SPEC = ct.TableSpec(
    price="export_value",
    headline="pasta",
    products={"190211": "pasta", "190219": "pasta", "110311": "semolina"},  # with egg, without egg; semolina apart
    top_export="pasta",
    top_import="pasta",
    second_export="semolina",
    farm="durum",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
quality = ct.quality

PRICED, TRADED = ct.PRICE_KINDS[SPEC.price], ct.TRADED
WHEAT_FARM = Path(__file__).with_name("wheat_farm.csv")  # TÜİK, copied by hand
PASTA_CODES = [code for code, product in SPEC.products.items() if product == "pasta"]
EGG, PLAIN = "190211", "190219"  # pasta with egg is about 0.1% of the exported weight
# The African countries that have been among the ten largest buyers of a year.
AFRICA = ("Angola", "Benin", "Burkina Faso", "Cameroon", "Congo", "Dem. Rep. of the Congo", "Djibouti", "Ghana", "Kenya",
          "Libya", "Niger", "Senegal", "Somalia", "Togo")


def one_list_of_buyers(yearly: pd.DataFrame) -> pd.DataFrame:
    """Each code has its own ten largest partners. A country named only for egg pasta would look like a tiny buyer
    of all pasta, so its egg pasta goes to the grouped countries: a line then has a gap, not a false zero."""
    egg = (yearly["hs_code"] == EGG) & (yearly["partner"] != comtrade.WORLD)
    keys = ["date", "flow", "partner"]
    plain = pd.MultiIndex.from_frame(yearly.loc[yearly["hs_code"] == PLAIN, keys])
    alone = egg & ~pd.MultiIndex.from_frame(yearly[keys]).isin(plain)
    return yearly.assign(partner=yearly["partner"].mask(alone, comtrade.OTHER_WEIGHED))


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> ct.Tables:
    """The shared tables, TÜİK's farm prices of wheat from this folder until the store has them, and one list of
    buyers for the two pasta codes."""
    tables = ct.load_store(slug, root, today)
    if "farm" not in tables:
        tables["farm"] = pd.read_csv(WHEAT_FARM)
    if "trade_yearly" in tables:
        tables["buyers_by_code"] = tables["trade_yearly"]
        tables["trade_yearly"] = one_list_of_buyers(tables["trade_yearly"])
    return tables


def durum_yearly(tables: ct.Tables) -> pd.DataFrame:
    """Per calendar year, in USD per kg: pasta's export value (dollars divided by kilos of the whole year)
    and the mean of the twelve monthly farm prices; then each one's change from the year before."""
    pasta = ct.world_yearly(ct.trade_monthly(tables, SPEC.products), "export", "pasta")
    out = {"pasta": pasta["usd"] / pasta["net_kg"].where(pasta["net_kg"] > 0)}
    for product in ("durum", "other_wheat"):
        f = ct.farm_monthly(tables, product, CROP.season_start)
        years = f.groupby(f["month"].str[:4].astype(int))["usd_kg"]
        out[product] = years.mean()[years.count() == 12]
    d = pd.DataFrame(out).dropna().rename_axis("year")
    changes = d.pct_change(fill_method=None).where(d.index.to_series().diff() == 1)
    return d.add_suffix("_usd_kg").join(changes.add_suffix("_change")).reset_index()


def growth_yearly(tables: ct.Tables) -> pd.DataFrame:
    """Pasta and semolina sold abroad per year in tonnes; of the pasta, what went to the African countries among
    the ten largest buyers. Smaller African buyers are not known, so ``africa_t`` is the least it can be."""
    t = ct.trade_yearly(tables, SPEC.products)
    t = t[t["flow"] == "export"].assign(t=t["net_kg"] / 1000)
    world = t[t["partner"] == "World"].pivot(index="year", columns="product", values="t")
    africa = t[(t["product"] == "pasta") & t["partner"].isin(AFRICA)].groupby("year")["t"].sum()
    return pd.DataFrame({"pasta_t": world["pasta"], "semolina_t": world["semolina"],
                         "africa_t": africa.reindex(world.index, fill_value=0.0)}).reset_index()


def africa_added(tables: ct.Tables) -> pd.DataFrame:
    """The African buyers named in the last year: the tonnes they bought then, and the most they can have bought
    in the first year. Who was not among the first year's ten largest counts with the smallest weight of the ten.
    The UN's full list for 2005 has every one of them below that."""
    y = tables["buyers_by_code"]
    y = y[(y["flow"] == "X") & y["hs_code"].isin(PASTA_CODES) & (y["partner"] != 0)]
    names = dict(tables["partners"].itertuples(index=False))
    y = y.assign(partner=y["partner"].map(names), t=y["net_kg"] / 1000, year=y["date"].astype(int))
    y = y[y["partner"].notna()]  # the grouped small countries have no name
    first, last = y["year"].min(), y["year"].max()
    then = y[y["year"] == first].pivot_table(index="partner", columns="hs_code", values="t", aggfunc="sum")
    now = y[(y["year"] == last) & y["partner"].isin(AFRICA)].groupby("partner")["t"].sum()
    most = then.reindex(now.index).fillna(then.min()).sum(axis=1)
    out = pd.DataFrame({"first_year": first, "last_year": last, "first_most_t": most, "last_t": now})
    return out.assign(added_t=out["last_t"] - out["first_most_t"]).sort_values("added_t", ascending=False).reset_index()


BUILDERS = ct.core_builders(CROP, SPEC) | {
    "durum_yearly": (durum_yearly, (*TRADED, "farm", "fx_daily")),
    "growth_yearly": (growth_yearly, TRADED),
    "africa_added": (africa_added, ("buyers_by_code", *TRADED)),
}
_YEARLY = ct.as_of_overrides(SPEC)["exports_top"]
AS_OF = ct.as_of_overrides(SPEC) | {"growth_yearly": _YEARLY, "africa_added": _YEARLY}

# The first full month under each rule.
EFFECTS = (
    ot.Effect("pasta_export_first", "export", "pasta", "2023-06"),
    ot.Effect("pasta_wheat_stop", "export", "pasta", "2024-07"),
)

OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.headline_monthly(tables, CROP, SPEC),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    PRICED, TRADED, ("export", "pasta"), None, EFFECTS)

SOURCES = ("comtrade_totals", "farm", "ecb")
# The trade page's unit values: (flow, product), at most two lines.
UNIT_VALUE_LINES = (("export", "pasta"), ("export", "semolina"))
workbook_values = ct.workbook_values


def workbook_sheets() -> dict[str, tuple[str, dict]]:
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes() -> dict[str, str]:
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources() -> list[tuple[str, str, str, str]]:
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets() -> dict[str, str]:
    return ct.explorer_sheets(CROP, SPEC)
