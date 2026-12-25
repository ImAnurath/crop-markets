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

from hazelnut import crops as crop_folders
from hazelnut.ingest import prices as px
from hazelnut.ingest import comtrade, store, world
from hazelnut.site import sheets
from hazelnut.site.config import CropConfig
from hazelnut.site.labels import partner_label
from hazelnut.site.price_words import VALUE_FLOWS, line_name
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
}
STORE_SOURCES = ("tobb", "comtrade", "world", "izmir", "farm", "trade_yearly")
DAILY_SOURCES = ("tobb", "izmir")  # the running month is not full yet
CORE_OUTPUTS = ("prices_monthly", "stats")
WORLD_CODE = 0  # Comtrade's partner code for the world total
COVERED = 0.99  # share of the value the weighed countries must cover to stand for the world
PRICE_COLUMNS = ("usd_kg", "try_kg", "eur_kg")
MONTHLY_COLUMNS = ["month", "season", "try_kg", "usd_kg", "eur_kg", "usd_try", "eur_try", "exchanges"]
TRADED = ("comtrade", "partners")
# What the headline price is -> the tables it is made from.
PRICE_KINDS = {
    "exchange": ("tobb", "fx_daily"),
    "wholesale": ("izmir", "fx_daily"),
    "export_value": (*TRADED, "fx_daily"),
    "import_value": (*TRADED, "fx_daily"),
    "world": ("world", "fx_daily"),
}
OTHER = "Other"
UNWEIGHED = 9002  # the yearly trade's "other countries" whose weight was not reported
GROUPED = {9001: OTHER, UNWEIGHED: OTHER}


@dataclass(frozen=True)
class TableSpec:
    headline: str               # what the headline price is of: a product, or for "world" a world series
    products: dict[str, str]    # HS code -> product name; codes with one name are added up
    top_export: str             # product ranked in exports_top
    top_import: str             # product ranked in imports_top
    world_series: str | None = None  # series the headline price is compared with; None: no comparison
    fao_item: str | None = None      # None: production comes only from the crop's production.csv
    price: str = "exchange"          # one of PRICE_KINDS
    farm: str | None = None          # product of the TÜİK farm price drawn as a second line
    min_tonnes: float = 5            # an export or import value needs this much trade in a month

    def __post_init__(self):
        if self.price not in PRICE_KINDS:
            raise ValueError(f"price {self.price!r}: must be one of {', '.join(PRICE_KINDS)}")


def exchange_slug(name: str) -> str:
    """"Uzunköprü" -> "uzunkopru": the exchange's table name, and TOBB's name in lower case."""
    return name.translate(_TO_ASCII).lower()


def load_store(slug: str, root: Path = store.STORE, today: dt.date | None = None) -> Tables:
    """The crop's stored tables. Prices stop at the last full month."""
    tables = {source: store.read(source, slug, root) for source in STORE_SOURCES if source != "comtrade"}
    tables["comtrade"] = comtrade.read_corrected(slug, root)
    tables = {source: df for source, df in tables.items() if len(df)}
    this_month = (today or dt.date.today()).strftime("%Y-%m")
    for source in DAILY_SOURCES:
        if source in tables:
            tables[source] = tables[source][tables[source]["date"] < this_month]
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
    return out[MONTHLY_COLUMNS]


def _every_month(df: pd.DataFrame, tables: Tables, start: int, price: str) -> pd.DataFrame:
    """``df`` (month, ``price``) as a ``prices_monthly`` table: every month to the last one with a price.
    A lira price is turned into dollars, a dollar price into lira, with the month's rate."""
    known = df[(df["month"] >= FIRST_MONTH) & df[price].notna()].set_index("month")[price]
    if known.empty:
        raise ValueError("no month has a price")
    months = pd.period_range(FIRST_MONTH, known.index.max(), freq="M").astype(str)
    out = _with_rates(known.reindex(months).rename_axis("month").reset_index(), tables)
    if price == "try_kg":
        out["usd_kg"] = out["try_kg"] / out["usd_try"]
    else:
        out["try_kg"] = out["usd_kg"] * out["usd_try"]
    out["eur_kg"] = out["try_kg"] / out["eur_try"]
    out["season"] = season_labels(pd.PeriodIndex(out["month"], freq="M"), start)
    return out.assign(exchanges=np.nan)[MONTHLY_COLUMNS]


def _wholesale(tables: Tables, spec: TableSpec) -> pd.DataFrame:
    from hazelnut.ingest import izmir

    df = izmir.monthly(tables["izmir"])
    return df[df["product"] == spec.headline]


def _trade_value(tables: Tables, spec: TableSpec) -> pd.DataFrame:
    """Dollars divided by kilos of the month's trade with the world. A month with little trade or
    without a reported weight is left out."""
    t = trade_monthly(tables, spec.products)
    t = t[(t["flow"] == VALUE_FLOWS[spec.price]) & (t["product"] == spec.headline) & (t["partner"] == "World")]
    t = t[(t["net_kg"] >= spec.min_tonnes * 1000) & (t["usd"] > 0)]
    return t.assign(usd_kg=t["usd"] / t["net_kg"])


def _world_price(tables: Tables, spec: TableSpec) -> pd.DataFrame:
    w = world_monthly(tables)
    return w[w["series"] == spec.headline]


def headline_monthly(tables: Tables, crop: CropConfig, spec: TableSpec) -> pd.DataFrame:
    """The crop's headline price in the columns of ``prices_monthly``, whatever kind it is. A second
    series of any kind is the same call with ``dataclasses.replace(spec, price=..., headline=...)``."""
    start = crop.season_start
    if spec.price == "exchange":
        return prices_monthly(tables, spec.headline, start)
    if spec.price == "wholesale":
        return _every_month(_wholesale(tables, spec), tables, start, "try_kg")
    source = _world_price if spec.price == "world" else _trade_value
    return _every_month(source(tables, spec), tables, start, "usd_kg")


def farm_monthly(tables: Tables, product: str, start: int = 9) -> pd.DataFrame:
    """TÜİK's farm price, only the months it has. It is copied by hand about once a year, so its last
    month is often long ago; ``start`` is the season's first month."""
    f = tables["farm"]
    f = f[(f["product"] == product) & (f["date"] >= FIRST_MONTH)].rename(columns={"date": "month"})
    if f.empty:
        raise ValueError(f"no farm price for {product!r}")
    out = _with_rates(f.sort_values("month"), tables)
    out["usd_kg"] = out["try_kg"] / out["usd_try"]
    out["eur_kg"] = out["try_kg"] / out["eur_try"]
    out["season"] = season_labels(pd.PeriodIndex(out["month"], freq="M"), start)
    return out[["month", "season", "try_kg", "usd_kg", "eur_kg"]].reset_index(drop=True)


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


def premium_monthly(tables: Tables, crop: CropConfig, spec: TableSpec) -> pd.DataFrame:
    """The headline price against the world price, for months that have both."""
    local = headline_monthly(tables, crop, spec)[["month", "usd_kg"]]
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
    named = by_partner[by_partner.index != OTHER]
    head, rest = named.iloc[:top], pd.concat([named.iloc[top:], by_partner[by_partner.index == OTHER]])
    if len(rest):
        head = pd.concat([head, rest.sum().to_frame(OTHER).T])
    return head.assign(share=head["net_kg"] / head["net_kg"].sum()).rename_axis("partner").reset_index()


def trade_yearly(tables: Tables, products: dict[str, str]) -> pd.DataFrame:
    """Trade by calendar year, flow, product and partner: the stored yearly rows, or for a crop that
    keeps monthly countries its monthly rows, only years with 12 months of data."""
    keys = ["year", "flow", "product", "partner"]
    if "trade_yearly" not in tables:
        t = trade_monthly(tables, products)
        t = t.assign(year=t["month"].str[:4].astype(int))
        months = t.groupby("year")["month"].nunique()
        t = t[t["year"].isin(months[months == 12].index)]
        return t.groupby(keys)[["net_kg", "usd"]].sum(skipna=False).reset_index()
    c = tables["trade_yearly"]
    names = dict(tables["partners"].itertuples(index=False)) | GROUPED
    df = pd.DataFrame({
        "year": c["date"].astype(str).str[:4].astype(int), "flow": c["flow"].map(FLOWS),
        "product": c["hs_code"].map(products), "partner": [names.get(p, str(p)) for p in c["partner"]],
        "net_kg": c["net_kg"].mask((c["net_kg"] == 0) & (c["usd"] > 0)), "usd": c["usd"]})
    # An unknown weight makes a country's total unknown, but "other countries" is what is known of them.
    grouped = c["partner"].isin(list(GROUPED)).to_numpy()
    parts = [df[~grouped].groupby(keys)[["net_kg", "usd"]].sum(skipna=False),
             df[grouped].groupby(keys)[["net_kg", "usd"]].sum(min_count=1)]
    return pd.concat(parts).sort_index().reset_index()


def partner_ranking(tables: Tables, spec: TableSpec, flow: str, product: str) -> pd.DataFrame:
    """The largest partners: of the latest year where countries are stored by year, else of the last 12 months."""
    if "trade_yearly" in tables:
        by_year = trade_yearly(tables, spec.products).rename(columns={"year": "month"})
        return top_partners(by_year, flow, product, months=1)
    return top_partners(trade_monthly(tables, spec.products), flow, product)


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
    """Turkey's production and world rank, then newer national figures FAOSTAT lacks (all of them for a
    crop without a ``fao_item``)."""
    f = tables["faostat_crops"]
    f = f[(f["item"] == spec.fao_item) & (f["element"] == "Production")]
    rank = f.groupby("year")["value"].rank(ascending=False, method="min")
    fao = f.assign(rank=rank)[f["area_code"] == TURKEY]
    out = pd.DataFrame({"year": fao["year"].astype(int), "production_t": fao["value"].astype(float),
                        "rank": fao["rank"], "estimate": False})
    recent = tables.get("recent_production")
    if recent is not None:
        r = recent[(recent["crop"] == crop.slug) & ~(recent["year"] <= out["year"].max())]
        if len(r):
            out = pd.concat([out, pd.DataFrame({
                "year": r["year"].astype(int), "production_t": r["production_t"].astype(float),
                "rank": np.nan, "estimate": r["stage"] != "final"})])
    out = out.sort_values("year").reset_index(drop=True)
    p = headline_monthly(tables, crop, spec).dropna(subset=["usd_kg"])
    avg = p.groupby(season_start(pd.PeriodIndex(p["month"], freq="M"), crop.season_start))["usd_kg"].mean()
    out.insert(1, "season", [label_of_start(y) for y in out["year"]])
    out["season_avg_usd"] = avg.reindex(out["year"]).to_numpy()
    return out


def source_change_year(production: pd.DataFrame) -> int | None:
    """The first year whose figure is newer than FAOSTAT's: only FAOSTAT years carry a rank."""
    newer = production.loc[production["year"] > production.loc[production["rank"].notna(), "year"].max(), "year"]
    return None if newer.empty else int(newer.min())


def quality(tables: Tables) -> dict:
    """What cleaning did to each exchange product; months missing are counted from ``FIRST_MONTH``."""
    out = {}
    if "tobb" not in tables:
        return out
    for product in tables["tobb"]["product"].unique():
        ex, q = _product_months(tables, product)
        span = pd.period_range(FIRST_MONTH, ex["month"].max(), freq="M").astype(str)
        out[product] = asdict(replace(q, months_missing=len(set(span) - set(ex["month"]))))
    return out


def has_production(crop: CropConfig, spec: TableSpec) -> bool:
    return spec.fao_item is not None or len(crop_folders.table("production", crop.slug)) > 0


def core_builders(crop: CropConfig, spec: TableSpec) -> Builders:
    """The tables every crop has: {output: (builder, tables it needs)}. What a crop does not have (a world
    price, a harvest, a farm price) gets no builder, so it never counts as missing."""
    start = crop.season_start
    if crop.exchanges and spec.price != "exchange":
        raise ValueError(f"{crop.slug}: 'exchanges' in crop.yml is only for an exchange price, not {spec.price!r}")

    def trade(tables: Tables) -> pd.DataFrame:
        return trade_monthly(tables, spec.products)

    priced = PRICE_KINDS[spec.price]
    builders: Builders = {"prices_monthly": (lambda t: headline_monthly(t, crop, spec), priced)}
    if spec.world_series or spec.price == "world":
        builders["world_monthly"] = (world_monthly, ("world", "fx_daily"))
    if spec.world_series:
        builders["premium_monthly"] = (lambda t: premium_monthly(t, crop, spec), (*priced, "world"))
    builders |= {
        "trade_monthly": (trade, TRADED),
        "trade_yearly": (lambda t: trade_yearly(t, spec.products), TRADED),
        "exports_top": (lambda t: partner_ranking(t, spec, "export", spec.top_export), TRADED),
        "imports_top": (lambda t: partner_ranking(t, spec, "import", spec.top_import), TRADED),
        "unit_values": (lambda t: unit_values(trade(t)), TRADED),
    }
    if has_production(crop, spec):
        builders["production_by_year"] = (lambda t: production_by_year(t, crop, spec), ("faostat_crops", *priced))
    if spec.farm:
        builders["farm_monthly"] = (lambda t: farm_monthly(t, spec.farm, start), ("farm", "fx_daily"))
    for name in crop.exchanges:
        slug = exchange_slug(name)
        builders[f"ex_{slug}"] = (lambda t, slug=slug: exchange_table(t, spec.headline, slug, start), priced)
    return builders


def as_of_overrides(spec: TableSpec) -> dict[str, Callable[[Tables], str | None]]:
    """The two rankings have no month column, so their date is the last traded month, or the last year
    where countries are stored by year."""
    def last(flow: str, product: str):
        def as_of(tables: Tables) -> str | None:
            yearly = tables.get("trade_yearly")
            c = tables["comtrade"] if yearly is None else yearly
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
    "trade_yearly": ("trade_yearly.csv", {"year": "0", "flow": None, "product": None, "partner": None,
                                          "net_kg": KG, "usd": KG}),
    "exports_top": ("exports_top.csv", _PARTNERS),
    "imports_top": ("imports_top.csv", _PARTNERS),
    "unit_values": ("unit_values.csv", {"month": None, "flow": None, "product": None, "usd_per_kg": PRICE}),
    "farm": ("farm_monthly.csv", {"month": None, "season": None, "try_kg": PRICE, "usd_kg": PRICE, "eur_kg": PRICE}),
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
    "worldbank": "https://www.worldbank.org/en/research/commodity-markets",
    "izmir": "https://acikveri.bizizmir.com/",
    "farm": "https://biruni.tuik.gov.tr/medas/?kn=92&locale=tr",
    "comtrade_totals": "https://comtradeplus.un.org/",
    "faostat": "https://www.fao.org/faostat/",
    "tuik": "https://data.tuik.gov.tr/",
    "ioc": "https://www.internationaloliveoil.org/",
    "open_meteo": "https://open-meteo.com/",
    "ecb": "https://data.ecb.europa.eu/",
}


def _layout(crop: CropConfig, spec: TableSpec) -> dict[str, tuple[str, dict]]:
    """The shared sheets this crop has. A renamed one is the same sheet in other words
    (``crop_data.sheet.<name>``): what the price is, or yearly instead of monthly countries."""
    has = {"world": spec.world_series or spec.price == "world", "premium": spec.world_series, "farm": spec.farm,
           "production": has_production(crop, spec), "trade_yearly": crop.yearly_partners}
    renamed = {}
    if spec.price != "exchange":
        renamed["prices"] = f"prices_{spec.price}"
    if spec.price in VALUE_FLOWS:
        renamed |= {"premium": "premium_value", "production": "production_value"}
    if crop.yearly_partners:
        renamed |= {"trade": "trade_totals", "exports_top": "exports_top_year", "imports_top": "imports_top_year"}
    left_out = {"prices": "exchanges", "trade": "partner"}  # the column a renamed sheet does not have
    out = {}
    for key, (csv, columns) in LAYOUT.items():
        if has.get(key, True):
            unused = left_out.get(key) if key in renamed else None
            out[renamed.get(key, key)] = (csv, {c: fmt for c, fmt in columns.items() if c != unused})
    return out


def workbook_sheets(crop: CropConfig, spec: TableSpec) -> dict[str, tuple[str, dict]]:
    """The shared sheets, then one sheet per exchange, named after it."""
    names = sheets.named_sheets(WORDS, _layout(crop, spec))
    _, columns = sheets.named_sheets(WORDS, {"prices": ("", EXCHANGE_COLUMNS)}).popitem()[1]
    return names | {ex: (f"ex_{exchange_slug(ex)}.csv", columns) for ex in crop.exchanges}


def workbook_sheet_notes(crop: CropConfig, spec: TableSpec) -> dict[str, str]:
    return sheets.notes(WORDS, _layout(crop, spec)) | {
        ex: sheets.t(f"{WORDS}.sheet.exchange.note", exchange=ex) for ex in crop.exchanges}


def workbook_values() -> dict[str, Callable[[str], str]]:
    return {"partner": partner_label, **{
        column: (lambda code, kind=kind: sheets.word(WORDS, kind, code))
        for column, kind in (("product", "product"), ("flow", "flow"), ("series", "series"))}}


def workbook_sources(keys: tuple[str, ...], slug: str = "") -> list[tuple[str, str, str, str]]:
    """The credits, the headline price's source first. A crop can say in its own words what it takes
    from a shared source: ``<slug>.source.<key>``."""
    rows = sheets.sources(WORDS, {k: SOURCE_URLS[k] for k in keys})
    own = [f"{slug}.source.{key}" for key in keys]
    return [(name, sheets.t(key) if sheets.has(key) else what, url, terms)
            for key, (name, what, url, terms) in zip(own, rows)]


def explorer_sheets(crop: CropConfig, spec: TableSpec) -> dict[str, str]:
    """The data explorer's choices and their sheets: each exchange, or the one headline price; then the
    farm price if the crop has one."""
    named = {csv: name for name, (csv, _) in workbook_sheets(crop, spec).items()}
    choices = {ex: ex for ex in crop.exchanges} or {line_name(spec): named["prices_monthly.csv"]}
    if spec.farm:
        choices[sheets.t("core.price.farm.local_name")] = named["farm_monthly.csv"]
    return choices
