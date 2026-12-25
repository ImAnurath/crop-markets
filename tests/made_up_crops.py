"""Invented crops, one for each kind of price: a crop folder and its store, written for tests only."""

import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd

MONTHS = pd.period_range("2005-01", "2026-08", freq="M").astype(str)
YEARS = range(2005, 2026)
NAMES = {"export_value": "Invented fig", "import_value": "Invented rice", "wholesale": "Invented pepper",
         "world": "Invented cotton"}
SLUGS = {kind: name.lower().replace(" ", "-") for kind, name in NAMES.items()}
TR_NAMES = {"export_value": "Uydurma incir", "import_value": "Uydurma pirinç", "wholesale": "Uydurma biber",
            "world": "Uydurma pamuk"}
WORLD, FARM = ("import_value", "wholesale"), ("import_value", "wholesale")  # kinds with a second line

CROP_YML = """slug: {slug}
name: {name}
order: {order}
country: Turkey
group: {group}
season_start: 9
exchanges: []
sections: [overview, dashboard, analyses, explorer]
analyses: [seasonality, trade, unusual-months, outlook]
range_currencies: []
local_currency: {{label: TL, column: try_kg}}
max_lag_months: 5
photo: {{author: Nobody, licence: CC0, licence_url: "https://example.org/l", page: "https://example.org/p"}}
outlook: {{export: {key}, clue: clue_past}}
fetch:
  trade: {{codes: ["990100"], detail: totals}}
"""
DATA_PY = '''"""An invented crop: what its site tables are built from."""

from hazelnut.site import crop_tables as ct
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops

CROP = load_crops()["{slug}"]
SPEC = ct.TableSpec(
    price="{kind}",
    headline="{headline}",
    products={{"990100": "{key}"}},
    top_export="{key}",
    top_import="{key}",
    world_series={world!r},
    farm={farm!r},
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality
BUILDERS = ct.core_builders(CROP, SPEC)
AS_OF = ct.as_of_overrides(SPEC)


def harvest_estimate(tables):
    return ol.harvest_estimate(ct.production_by_year(tables, CROP, SPEC).set_index("year")["production_t"])


OUTLOOK_BUILDERS = ot.builders(
    lambda tables: ct.headline_monthly(tables, CROP, SPEC),
    lambda tables: ct.trade_monthly(tables, SPEC.products),
    ct.PRICE_KINDS[SPEC.price], ct.TRADED, ("export", "{key}"),
    (harvest_estimate, ("faostat_crops", *ct.PRICE_KINDS[SPEC.price])) if ct.has_production(CROP, SPEC) else None)

SOURCES = {sources}
UNIT_VALUE_LINES = (("export", "{key}"),)
workbook_values = ct.workbook_values


def workbook_sheets():
    return ct.workbook_sheets(CROP, SPEC)


def workbook_sheet_notes():
    return ct.workbook_sheet_notes(CROP, SPEC)


def workbook_sources():
    return ct.workbook_sources(SOURCES, CROP.slug)


def explorer_sheets():
    return ct.explorer_sheets(CROP, SPEC)
'''
TEXTS = """crop:
  {slug}: {{name: "{name}", country: "{country}", local_name: "TL"}}
crop_data:
  product: {{{key}: "{thing}"}}
  series: {{{key}_world: "{world}"}}
core:
  outlook:
    product: {{{key}: "{name}"}}
    harvest: {{{slug}: "{name}"}}
{slug}:
  page: {{name: "{name}", thing: "{thing}"}}
  overview:
    h1: "{name}."
    h1_em: "{invented}"
    lede: "{invented}"
    analyses_text: "{invented}"
    photo_alt: "{invented}"
    photo_caption: "{invented}"
    world: "{world}"
"""


def write_folder(root: Path, kind: str) -> Path:
    """The crop's folder in ``root``. Only the crops with a world series also have a harvest."""
    slug, name = SLUGS[kind], NAMES[kind]
    key = slug.replace("-", "_")
    folder = Path(root) / key
    folder.mkdir(parents=True)
    main = {"wholesale": ("izmir", "comtrade_totals"), "world": ("worldbank", "comtrade_totals")}.get(kind, ("comtrade_totals",))
    sources = (*main, *(("worldbank",) if kind in WORLD else ()), *(("farm",) if kind in FARM else ()), "ecb")
    files = {
        "__init__.py": "",
        "crop.yml": CROP_YML.format(slug=slug, name=name, key=key, order=50 + list(NAMES).index(kind),
                                    group={"export_value": "fruit", "wholesale": "vegetables", "world": "fibre"}.get(kind, "cereals")),
        "data.py": DATA_PY.format(slug=slug, kind=kind, key=key, sources=sources, farm=key if kind in FARM else None,
                                  headline=f"{key}_world" if kind == "world" else key,
                                  world=f"{key}_world" if kind in WORLD else None),
        "en.yml": TEXTS.format(slug=slug, name=name, key=key, thing=name.lower(), country="Turkey",
                               world="the invented world price", invented="Invented for a test."),
        "tr.yml": TEXTS.format(slug=slug, name=TR_NAMES[kind], key=key, thing=TR_NAMES[kind].lower(), country="Türkiye",
                               world="uydurma dünya fiyatı", invented="Bir test için uyduruldu."),
    }
    if kind in WORLD:
        files["production.csv"] = "year,production_t,stage,source_url\n" + "".join(
            f"{y},{50_000 + 1_000 * (y % 7)},final,https://example.org\n" for y in YEARS)
    for file, text in files.items():
        (folder / file).write_text(text, encoding="utf-8")
    return folder


def _price(i: int) -> float:
    return 1.0 + 0.2 * np.sin(i / 6) + i / 400


def store_tables(kind: str) -> dict[str, pd.DataFrame]:
    """What the store holds for the crop, by source (dates as in the files)."""
    key = SLUGS[kind].replace("-", "_")
    row = lambda date, flow, partner, kg, usd: {  # noqa: E731
        "date": date, "flow": flow, "hs_code": "990100", "partner": partner, "net_kg": kg, "usd": usd}
    kg = [400_000.0 * (1 + 0.5 * np.sin(i / 2)) for i in range(len(MONTHS))]
    tables = {
        "comtrade": pd.DataFrame([row(m, flow, 0, kg[i] * size, kg[i] * size * _price(i) * 1.2)
                                  for i, m in enumerate(MONTHS) for flow, size in (("X", 1), ("M", 0.8))]),
        "trade_yearly": pd.DataFrame([
            row(y, flow, partner, None if partner == 9002 else share * 5e6, share * 6e6)
            for y in YEARS for flow in "XM"
            for partner, share in ((0, 1), (276, .4), (380, .3 if y != 2015 else None), (643, .15), (9001, .1), (9002, .05))
            if share is not None]),
    }
    if kind in (*WORLD, "world"):
        tables["world"] = pd.DataFrame([{"date": m, "series": f"{key}_world", "currency": "USD", "value": _price(i) * .9,
                                         "unit": "kg"} for i, m in enumerate(MONTHS)])
    if kind == "wholesale":
        tables["izmir"] = pd.DataFrame([
            {"date": f"{m}-{d:02d}", "product": key, "name": "BIBER", "unit": "KG", "low": 1.5 * _price(i) * 1.01 ** i,
             "high": 2.5 * _price(i) * 1.01 ** i} for i, m in enumerate(MONTHS) for d in range(1, 9)])
    if kind in FARM:
        tables["farm"] = pd.DataFrame([{"date": m, "product": key, "try_kg": 1.2 * _price(i) * 1.01 ** i}
                                       for i, m in enumerate(MONTHS) if m <= "2025-12"])
    return tables


def write_store(root: Path, kind: str) -> None:
    for source, df in store_tables(kind).items():
        folder = Path(root) / source / SLUGS[kind]
        folder.mkdir(parents=True, exist_ok=True)
        for year, rows in df.groupby(df["date"].astype(str).str[:4]):
            rows.to_csv(folder / f"{year}.csv", index=False)


def write_shared(store: Path, interim: Path) -> None:
    """Partner names, rates and an empty FAOSTAT table."""
    for folder in (Path(store) / "comtrade", Path(interim)):
        folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"partner": [0, 276, 380, 643], "name": ["World", "Germany", "Italy", "Russian Federation"]}).to_csv(
        Path(store) / "comtrade" / "partners.csv", index=False)
    rate = [1.3 * 1.013 ** i for i in range(len(MONTHS))]
    pd.DataFrame({"date": [f"{m}-02" for m in MONTHS], "usd_try": rate, "eur_try": [r * 1.1 for r in rate],
                  "eur_usd": 1.1}).to_csv(Path(interim) / "fx_daily.csv", index=False)
    pd.DataFrame(columns=["area_code", "area", "item", "element", "year", "unit", "value"]).to_csv(
        Path(interim) / "faostat_crops.csv", index=False)


def ensure_izmir() -> None:
    """A stand-in for ``hazelnut.ingest.izmir`` where that module is not there."""
    try:
        import hazelnut.ingest.izmir  # noqa: F401
    except ImportError:
        import hazelnut.ingest

        def monthly(rows):
            d = rows.assign(month=rows["date"].str[:7], try_kg=(rows["low"] + rows["high"]) / 2)
            return d.groupby(["month", "product"], as_index=False).agg(try_kg=("try_kg", "mean"), days=("date", "nunique"))

        module = types.ModuleType("hazelnut.ingest.izmir")
        module.monthly = monthly
        sys.modules["hazelnut.ingest.izmir"] = hazelnut.ingest.izmir = module
