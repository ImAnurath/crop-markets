"""Site tables shared by every crop whose prices come from the history store.

A crop module describes its products once (``TableSpec``) and gets its builders from
``core_builders``. Builders are pure functions from the loaded tables to tidy frames.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from hazelnut.ingest import prices as px
from hazelnut.ingest import comtrade, store, world
from hazelnut.site import sheets
from hazelnut.site.config import CropConfig
from hazelnut.site.labels import partner_label
from hazelnut.site.seasons import label_of_start, season_labels, season_start

FIRST_MONTH = "2005-01"  # the new lira
FLOWS = {"X": "export", "M": "import"}
TURKEY = 223  # FAOSTAT area code
_TO_ASCII = str.maketrans("ÇĞİÖŞÜçğıöşü", "CGIOSUcgiosu")

Tables = dict[str, pd.DataFrame]
Builders = dict[str, tuple[Callable[[Tables], pd.DataFrame], tuple[str, ...]]]

INPUT_FILES = {
    "fx_daily": ("interim", "fx_daily.csv"),
    "faostat_crops": ("interim", "faostat_crops.csv"),
    "recent_production": ("manual", "recent_production.csv"),
}
STORE_SOURCES = ("tobb", "comtrade", "world")
CORE_OUTPUTS = ("prices_monthly", "stats")
WORLD_CODE = 0  # Comtrade's partner code for the world total
COVERED = 0.99  # share of the value the weighed countries must cover to stand for the world
PRICE_COLUMNS = ("usd_kg", "try_kg", "eur_kg")


@dataclass(frozen=True)
class TableSpec:
    headline: str               # TOBB product behind the headline price
    products: dict[str, str]    # HS code -> product name; codes with one name are added up
    top_export: str             # product ranked in exports_top
    top_import: str             # product ranked in imports_top
    world_series: str           # series the Turkish price is compared with
    fao_item: str


def exchange_slug(name: str) -> str:
    """"Uzunköprü" -> "uzunkopru": the exchange's table name, and TOBB's name in lower case."""
    return name.translate(_TO_ASCII).lower()


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> Tables:
    """The crop's stored tables. Prices stop at the last full month."""
    tables = {source: store.read(source, slug, root) for source in STORE_SOURCES if source != "comtrade"}
    tables["comtrade"] = comtrade.read_corrected(slug, root)
    tables = {source: df for source, df in tables.items() if len(df)}
    if "tobb" in tables:
        this_month = (today or dt.date.today()).strftime("%Y-%m")
        tables["tobb"] = tables["tobb"][tables["tobb"]["date"] < this_month]
    names = Path(root) / "comtrade" / "partners.csv"
    if names.exists():
        tables["partners"] = pd.read_csv(names, keep_default_na=False)
    return tables


def _product_months(tables: Tables, product: str) -> tuple[pd.DataFrame, px.Quality]:
    tobb = tables["tobb"]
    clean, quality = px.clean_daily(tobb[tobb["product"] == product])
    return px.exchange_monthly(clean), quality


def _with_rates(df: pd.DataFrame, tables: Tables) -> pd.DataFrame:
    return df.merge(world.fx_monthly(tables["fx_daily"]), on="month", how="left")


def prices_monthly(tables: Tables, product: str, start: int) -> pd.DataFrame:
    """The headline price, one row for every month; months without trades are empty."""
    ex, _ = _product_months(tables, product)
    ex = ex[ex["month"] >= FIRST_MONTH]
    out = _with_rates(px.headline_monthly(ex, FIRST_MONTH, ex["month"].max()), tables)
    out["usd_kg"] = out["try_kg"] / out["usd_try"]
    out["eur_kg"] = out["try_kg"] / out["eur_try"]
    out["season"] = season_labels(pd.PeriodIndex(out["month"], freq="M"), start)
    return out[["month", "season", "try_kg", "usd_kg", "eur_kg", "usd_try", "eur_try", "exchanges"]]


def exchange_table(tables: Tables, product: str, exchange: str, start: int) -> pd.DataFrame:
    ex, _ = _product_months(tables, product)
    ex = ex[(ex["exchange"].str.lower() == exchange) & (ex["month"] >= FIRST_MONTH)]
    if ex.empty:
        raise ValueError(f"no rows for exchange {exchange!r}")
    out = _with_rates(ex, tables)
    out["usd_kg"] = out["try_kg"] / out["usd_try"]
    out["season"] = season_labels(pd.PeriodIndex(out["month"], freq="M"), start)
    return out[["month", "season", "try_kg", "usd_kg", "trade_days", "quantity_kg"]]


def world_monthly(tables: Tables) -> pd.DataFrame:
    """World prices per kg in both currencies. The Turkish retail series (lira) are left out."""
    w = tables["world"].rename(columns={"date": "month"})
    w = _with_rates(w[w["currency"].isin(["USD", "EUR"])], tables)
    is_usd = w["currency"] == "USD"
    w["usd_kg"] = np.where(is_usd, w["value"], w["value"] * w["eur_usd"])
    w["eur_kg"] = np.where(is_usd, w["value"] / w["eur_usd"], w["value"])
    return w.sort_values(["series", "month"])[["month", "series", "usd_kg", "eur_kg"]].reset_index(drop=True)


def premium_monthly(tables: Tables, spec: TableSpec, start: int) -> pd.DataFrame:
    """The Turkish price against the world price, for months that have both."""
    local = prices_monthly(tables, spec.headline, start)[["month", "usd_kg"]]
    w = world_monthly(tables)
    w = w[w["series"] == spec.world_series][["month", "usd_kg"]]
    both = local.merge(w, on="month", suffixes=("_local", "_world")).dropna()
    out = both.rename(columns={"usd_kg_local": "local_usd", "usd_kg_world": "world_usd"})
    return out.assign(ratio=out["local_usd"] / out["world_usd"]).reset_index(drop=True)


def _with_world_weights(c: pd.DataFrame) -> pd.DataFrame:
    """The trade rows with unreported weights empty (Comtrade writes 0 beside a value). A missing
    world weight is the sum of the countries' when those with a weight cover the value."""
    c = c.assign(net_kg=c["net_kg"].mask((c["net_kg"] == 0) & (c["usd"] > 0)))
    keys = ["date", "flow", "hs_code"]
    weighed = c[(c["partner"] != WORLD_CODE) & c["net_kg"].notna()].groupby(keys)[["net_kg", "usd"]].sum()
    lost = c.index[(c["partner"] == WORLD_CODE) & c["net_kg"].isna()]
    known = weighed.reindex(pd.MultiIndex.from_frame(c.loc[lost, keys]))
    enough = known["usd"].to_numpy() >= COVERED * c.loc[lost, "usd"].to_numpy()
    c.loc[lost, "net_kg"] = known["net_kg"].where(enough).to_numpy()
    return c


def trade_monthly(tables: Tables, products: dict[str, str]) -> pd.DataFrame:
    """Trade by flow, product and partner. A total with an unknown part stays unknown."""
    c = _with_world_weights(tables["comtrade"])
    names = dict(tables["partners"].itertuples(index=False))
    df = pd.DataFrame({
        "month": c["date"], "flow": c["flow"].map(FLOWS), "product": c["hs_code"].map(products),
        "partner": [names.get(p, str(p)) for p in c["partner"]], "usd": c["usd"],
        "net_kg": c["net_kg"]})
    keys = ["month", "flow", "product", "partner"]
    return df.groupby(keys)[["net_kg", "usd"]].sum(skipna=False).reset_index()


def top_partners(trade: pd.DataFrame, flow: str, product: str, months: int = 12, top: int = 10) -> pd.DataFrame:
    """Partners over the last ``months`` months with data, by weight; the rest is "Other"."""
    c = trade[(trade["flow"] == flow) & (trade["product"] == product) & (trade["partner"] != "World")]
    recent = sorted(c["month"].unique())[-months:]
    by_partner = (c[c["month"].isin(recent)].groupby("partner")[["net_kg", "usd"]].sum()
                  .sort_values("net_kg", ascending=False))
    head, rest = by_partner.iloc[:top], by_partner.iloc[top:]
    if len(rest):
        head = pd.concat([head, rest.sum().to_frame("Other").T])
    return head.assign(share=head["net_kg"] / head["net_kg"].sum()).rename_axis("partner").reset_index()


def world_yearly(trade: pd.DataFrame, flow: str, product: str) -> pd.DataFrame:
    """Trade with the world by calendar year, only years with 12 months of data.
    A flow without rows in such a year is zero; a year with an unknown weight stays unknown."""
    months = pd.Series(trade["month"].unique()).str[:4].astype(int).value_counts()
    w = trade[(trade["flow"] == flow) & (trade["product"] == product) & (trade["partner"] == "World")]
    totals = w.groupby(w["month"].str[:4].astype(int))[["net_kg", "usd"]].sum(skipna=False)
    return totals.reindex(sorted(months[months == 12].index), fill_value=0.0).rename_axis("year")


def unit_values(trade: pd.DataFrame) -> pd.DataFrame:
    """USD per kg of all trade with the world. Months without a weight are left out."""
    w = trade[(trade["partner"] == "World") & (trade["net_kg"] > 0)]
    return (w.assign(usd_per_kg=w["usd"] / w["net_kg"])[["month", "flow", "product", "usd_per_kg"]]
            .reset_index(drop=True))


def production_by_year(tables: Tables, crop: CropConfig, spec: TableSpec) -> pd.DataFrame:
    """Turkey's production and world rank, then newer national figures FAOSTAT lacks."""
    f = tables["faostat_crops"]
    f = f[(f["item"] == spec.fao_item) & (f["element"] == "Production")]
    rank = f.groupby("year")["value"].rank(ascending=False, method="min")
    fao = f.assign(rank=rank)[f["area_code"] == TURKEY]
    out = pd.DataFrame({"year": fao["year"].astype(int), "production_t": fao["value"].astype(float),
                        "rank": fao["rank"], "estimate": False})
    recent = tables.get("recent_production")
    if recent is not None:
        r = recent[(recent["crop"] == crop.slug) & (recent["year"] > out["year"].max())]
        if len(r):
            out = pd.concat([out, pd.DataFrame({
                "year": r["year"].astype(int), "production_t": r["production_t"].astype(float),
                "rank": np.nan, "estimate": r["stage"] != "final"})])
    out = out.sort_values("year").reset_index(drop=True)
    p = prices_monthly(tables, spec.headline, crop.season_start).dropna(subset=["usd_kg"])
    avg = p.groupby(season_start(pd.PeriodIndex(p["month"], freq="M"), crop.season_start))["usd_kg"].mean()
    out.insert(1, "season", [label_of_start(y) for y in out["year"]])
    out["season_avg_usd"] = avg.reindex(out["year"]).to_numpy()
    return out


def source_change_year(production: pd.DataFrame) -> int | None:
    """The first year whose figure is newer than FAOSTAT's: only FAOSTAT years carry a rank."""
    newer = production.loc[production["year"] > production.loc[production["rank"].notna(), "year"].max(), "year"]
    return None if newer.empty else int(newer.min())


def quality(tables: Tables) -> dict:
    """What cleaning did to each product; months missing are counted from ``FIRST_MONTH``."""
    out = {}
    for product in tables["tobb"]["product"].unique():
        ex, q = _product_months(tables, product)
        span = pd.period_range(FIRST_MONTH, ex["month"].max(), freq="M").astype(str)
        out[product] = asdict(replace(q, months_missing=len(set(span) - set(ex["month"]))))
    return out


def core_builders(crop: CropConfig, spec: TableSpec) -> Builders:
    """The tables every crop has: {output: (builder, tables it needs)}."""
    start = crop.season_start

    def trade(tables: Tables) -> pd.DataFrame:
        return trade_monthly(tables, spec.products)

    priced, traded = ("tobb", "fx_daily"), ("comtrade", "partners")
    builders: Builders = {
        "prices_monthly": (lambda t: prices_monthly(t, spec.headline, start), priced),
        "world_monthly": (world_monthly, ("world", "fx_daily")),
        "premium_monthly": (lambda t: premium_monthly(t, spec, start), (*priced, "world")),
        "trade_monthly": (trade, traded),
        "exports_top": (lambda t: top_partners(trade(t), "export", spec.top_export), traded),
        "imports_top": (lambda t: top_partners(trade(t), "import", spec.top_import), traded),
        "unit_values": (lambda t: unit_values(trade(t)), traded),
        "production_by_year": (lambda t: production_by_year(t, crop, spec), ("faostat_crops", *priced)),
    }
    for name in crop.exchanges:
        slug = exchange_slug(name)
        builders[f"ex_{slug}"] = (lambda t, slug=slug: exchange_table(t, spec.headline, slug, start), priced)
    return builders


def as_of_overrides(spec: TableSpec) -> dict[str, Callable[[Tables], str | None]]:
    """The two rankings have no month column, so their date is the last traded month."""
    def last(flow: str, product: str):
        def as_of(tables: Tables) -> str | None:
            c = tables["comtrade"]
            codes = [code for code, name in spec.products.items() if name == product]
            months = c.loc[(c["flow"] == flow) & c["hs_code"].isin(codes), "date"]
            return str(months.max()) if len(months) else None
        return as_of
    return {"exports_top": last("X", spec.top_export), "imports_top": last("M", spec.top_import)}


# --- workbook, data explorer and sources: words are "crop_data.*" in site/i18n ---------------

PRICE, KG, TONNES, SHARE = "0.000", "#,##0", "#,##0", "0.0%"
WORDS = "crop_data"
_PARTNERS = {"partner": None, "net_kg": KG, "usd": KG, "share": SHARE}
LAYOUT = {
    "prices": ("prices_monthly.csv", {"month": None, "season": None, "try_kg": PRICE, "usd_kg": PRICE,
                                      "eur_kg": PRICE, "usd_try": "0.0000", "eur_try": "0.0000", "exchanges": "0"}),
    "world": ("world_monthly.csv", {"month": None, "series": None, "usd_kg": PRICE, "eur_kg": PRICE}),
    "premium": ("premium_monthly.csv", {"month": None, "local_usd": PRICE, "world_usd": PRICE, "ratio": "0.00"}),
    "trade": ("trade_monthly.csv", {"month": None, "flow": None, "product": None, "partner": None,
                                    "net_kg": KG, "usd": KG}),
    "exports_top": ("exports_top.csv", _PARTNERS),
    "imports_top": ("imports_top.csv", _PARTNERS),
    "unit_values": ("unit_values.csv", {"month": None, "flow": None, "product": None, "usd_per_kg": PRICE}),
    "production": ("production_by_year.csv", {"year": "0", "season": None, "production_t": TONNES, "rank": "0",
                                              "estimate": None, "season_avg_usd": PRICE}),
}
EXCHANGE_COLUMNS = {"month": None, "season": None, "try_kg": PRICE, "usd_kg": PRICE, "trade_days": "0",
                    "quantity_kg": KG}
SOURCE_URLS = {
    "tobb": "https://borsa.tobb.org.tr/",
    "comtrade": "https://comtradeplus.un.org/",
    "fpma": "https://fpma.fao.org/",
    "ec_olive": "https://agridata.ec.europa.eu/extensions/DashboardOliveOil/OliveOilPrices.html",
    "imf": "https://data.imf.org/",
    "faostat": "https://www.fao.org/faostat/",
    "tuik": "https://data.tuik.gov.tr/",
    "ioc": "https://www.internationaloliveoil.org/",
    "open_meteo": "https://open-meteo.com/",
    "ecb": "https://data.ecb.europa.eu/",
}


def workbook_sheets(crop: CropConfig) -> dict[str, tuple[str, dict]]:
    """The shared sheets, then one sheet per exchange, named after it."""
    names = sheets.named_sheets(WORDS, LAYOUT)
    _, columns = sheets.named_sheets(WORDS, {"prices": ("", EXCHANGE_COLUMNS)}).popitem()[1]
    return names | {ex: (f"ex_{exchange_slug(ex)}.csv", columns) for ex in crop.exchanges}


def workbook_sheet_notes(crop: CropConfig) -> dict[str, str]:
    return sheets.notes(WORDS, LAYOUT) | {
        ex: sheets.t(f"{WORDS}.sheet.exchange.note", exchange=ex) for ex in crop.exchanges}


def workbook_values() -> dict[str, Callable[[str], str]]:
    return {"partner": partner_label, **{
        column: (lambda code, kind=kind: sheets.word(WORDS, kind, code))
        for column, kind in (("product", "product"), ("flow", "flow"), ("series", "series"))}}


def workbook_sources(keys: tuple[str, ...]) -> list[tuple[str, str, str, str]]:
    return sheets.sources(WORDS, {k: SOURCE_URLS[k] for k in keys})
