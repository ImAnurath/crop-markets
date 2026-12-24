"""The home page's catalogue and the compare page's prices, for all published crops.

Built only from each crop's published site data, so the numbers match the crop's own
pages. A missing file, month or role is ``None``; a crop without prices is left out.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from hazelnut.site.config import CropConfig

SPARK_MONTHS = 60
CURRENCIES = ("try", "usd", "eur")
PRICE_COLUMNS = [f"{cur}_kg" for cur in CURRENCIES]
# Where a crop's production is, best first: (table, column). Hazelnut has the second.
PRODUCTION = (("production_by_year", "production_t"), ("crop_by_year", "national_estimate_t"))


def _num(value) -> float | None:
    """A finite float, else ``None``: JSON has no NaN."""
    return float(value) if pd.notna(value) and math.isfinite(value) else None


def _read(path: Path) -> pd.DataFrame | None:
    try:
        return pd.read_csv(path)
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return None


def _prices(crop: CropConfig, data_dir: Path, fx: pd.DataFrame | None) -> pd.DataFrame | None:
    """The crop's monthly prices in the three currencies, by month; ``None`` if it has none."""
    df = _read(Path(data_dir) / crop.slug / "prices_monthly.csv")
    if df is None:
        return None
    df = df.rename(columns={crop.local_currency.column: "try_kg"}).set_index("month").sort_index()
    if df[["usd_kg", "try_kg"]].dropna().empty:
        return None
    if "eur_kg" not in df:
        df["eur_kg"] = float("nan") if fx is None else df["usd_kg"] / fx.set_index("month")["eur_usd"]
    return df[PRICE_COLUMNS]


def _change(now: float | None, before: float | None) -> float | None:
    return now / before - 1 if now is not None and before else None


def _role(slug: str, roles: pd.DataFrame | None) -> dict | None:
    if roles is None or roles.empty:
        return None
    row = roles[(roles["crop"] == slug) & (roles["headline"] == 1)].dropna(subset=["rank", "year"])
    if row.empty:
        return None
    first = row.iloc[0]
    return {"key": str(first["role"]), "rank": int(first["rank"]), "year": int(first["year"])}


def _top_buyer(folder: Path) -> dict | None:
    top = _read(folder / "exports_top.csv")
    if top is None:
        return None
    named = top[top["partner"].notna() & (top["partner"] != "Other")]
    if named.empty:
        return None
    return {"partner": str(named["partner"].iloc[0]), "share": _num(named["share"].iloc[0])}


def _production(folder: Path) -> dict | None:
    for table, column in PRODUCTION:
        df = _read(folder / f"{table}.csv")
        if df is None or column not in df:
            continue
        known = df.dropna(subset=[column]).sort_values("year")
        if len(known):
            last = known.iloc[-1]
            # Hazelnut's figure is always its exchange's own estimate.
            return {"t": _num(last[column]), "year": int(last["year"]), "estimate": bool(last.get("estimate", True))}
    return None


def _entry(crop: CropConfig, folder: Path, prices: pd.DataFrame, roles: pd.DataFrame | None) -> dict:
    as_of = pd.Period(prices.dropna(subset=["usd_kg", "try_kg"]).index[-1], "M")  # as in stats.json
    months = pd.period_range(end=as_of, periods=SPARK_MONTHS, freq="M").astype(str)
    spark = prices.reindex(months)
    values = {cur: [_num(v) for v in spark[f"{cur}_kg"]] for cur in CURRENCIES}
    return {
        "slug": crop.slug,
        "group": crop.group,
        "as_of": str(as_of),
        "price": {cur: v[-1] for cur, v in values.items()},
        "change_1y": {cur: _change(v[-1], v[-13]) for cur, v in values.items()},
        "spark": {"months": list(months), **values},
        "role": _role(crop.slug, roles),
        "top_buyer": _top_buyer(folder),
        "production": _production(folder),
    }


def build_catalogue(crops: Mapping[str, CropConfig], data_dir: Path, fx: pd.DataFrame | None,
                    roles: pd.DataFrame | None) -> dict:
    """``{"crops": [...]}``: one entry per crop with prices, in the order of ``crops``.

    ``fx`` is ``world.fx_monthly``; ``roles`` is data/manual/turkey_roles.csv."""
    entries = []
    for crop in crops.values():
        prices = _prices(crop, data_dir, fx)
        if prices is not None:
            entries.append(_entry(crop, Path(data_dir) / crop.slug, prices, roles))
    return {"crops": entries}


def catalogue_prices(crops: Mapping[str, CropConfig], data_dir: Path, fx: pd.DataFrame | None) -> pd.DataFrame:
    """Every crop's published months, one row each; months without trades stay empty."""
    columns = ["month", "crop", *PRICE_COLUMNS]
    frames = [prices.reset_index().assign(crop=crop.slug)[columns] for crop in crops.values()
              if (prices := _prices(crop, data_dir, fx)) is not None]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=columns)


def write_catalogue(crops: Mapping[str, CropConfig], data_dir: Path, fx: pd.DataFrame | None,
                    roles: pd.DataFrame | None) -> None:
    """Write ``catalogue.json`` and ``catalogue_prices.csv`` into ``data_dir``."""
    data_dir = Path(data_dir)
    text = json.dumps(build_catalogue(crops, data_dir, fx, roles), indent=2, allow_nan=False)
    prices = catalogue_prices(crops, data_dir, fx)
    (data_dir / "catalogue.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    prices.to_csv(data_dir / "catalogue_prices.csv", index=False, lineterminator="\n")
