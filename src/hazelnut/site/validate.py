"""Validation gate: fail the weekly site build when the data is broken or too old."""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import pandas as pd

from hazelnut.site.config import MAX_LAG_MONTHS, CropConfig  # noqa: F401 - the Methods page reads the default
from hazelnut.site.crops import crop_module
from hazelnut.site.price_words import VALUE_FLOWS, price_kind

FIRST_CONTIGUOUS = pd.Period("2005-01", "M")
VALUE_LAG_MONTHS = 6  # trade figures arrive months later than prices
MAX_STEP = 5  # the largest real step between two priced months in any crop is 1.6 times
NULLABLE_STATS = {"crop_estimate_t", "crop_yoy", "crop_year"}
RANGE_COLS = ("q05", "q10", "q50", "q90", "q95")


def _oldest_allowed(crop: CropConfig, cutoff: pd.Period) -> pd.Period:
    """The month the newest price must reach: ``cutoff``, or on a crop with an export season the last
    month up to it that must have a price. So a closed season is not "too old", and a missed one is."""
    if not crop.season_months:
        return cutoff
    due = (cutoff - back for back in range(12))
    return next((m for m in due if m.month in crop.season_months and not crop.may_be_unpriced(m)), cutoff)


def _finite_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _load_json(path: Path, problems: list[str]):
    if not path.exists():
        problems.append(f"{path.name}: missing")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        problems.append(f"{path.name}: unreadable ({e})")
        return None


def _load_csv(path: Path, problems: list[str]) -> pd.DataFrame | None:
    if not path.exists():
        problems.append(f"{path.name}: missing")
        return None
    try:
        return pd.read_csv(path)
    except Exception as e:  # noqa: BLE001 - any parse failure is a reported problem
        problems.append(f"{path.name}: unreadable ({e})")
        return None


def _check_prices(
    df: pd.DataFrame, as_of: pd.Period | None, price_cols: tuple[str, ...], crop: CropConfig,
    problems: list[str], gaps_allowed: bool = False
) -> None:
    missing = [c for c in ("month", *price_cols) if c not in df.columns]
    if missing:
        problems.append(f"prices_monthly.csv: missing columns {missing}")
        return
    try:
        months = pd.PeriodIndex(df["month"].astype(str), freq="M")
    except Exception:  # noqa: BLE001
        problems.append("prices_monthly.csv: unparseable month values")
        return
    df = df.assign(_m=months)
    if as_of is None:
        return
    span = df[(df["_m"] >= FIRST_CONTIGUOUS) & (df["_m"] <= as_of)]
    expected = pd.period_range(FIRST_CONTIGUOUS, as_of, freq="M")
    # The table starts at its first price: earlier months may be left out if they may have no price.
    absent = [str(m) for m in expected.difference(pd.PeriodIndex(span["_m"]))
              if span.empty or m > span["_m"].min() or not (gaps_allowed or crop.may_be_unpriced(m))]
    if absent:
        problems.append(f"prices_monthly.csv: missing months {', '.join(absent[:6])}")
    if span["_m"].duplicated().any():
        problems.append("prices_monthly.csv: duplicate months")
    for col in price_cols:
        vals = pd.to_numeric(span[col], errors="coerce")
        off_season = vals.isna() & (gaps_allowed | span["_m"].map(crop.may_be_unpriced).astype(bool))
        bad = span.loc[(~(vals > 0) | ~vals.map(_finite_number)) & ~off_season, "_m"]
        if len(bad):
            problems.append(
                f"prices_monthly.csv: {col} missing or <= 0 in {len(bad)} month(s), first {bad.iloc[0]}"
            )


def _check_steps(df: pd.DataFrame, as_of: pd.Period | None, problems: list[str]) -> None:
    """A dollar price many times the last one is a unit error, however long ago the last one was."""
    if as_of is None or not {"month", "usd_kg"} <= set(df.columns):
        return
    usd = pd.to_numeric(df["usd_kg"], errors="coerce")
    priced = df.assign(usd=usd)[(usd > 0) & (df["month"].astype(str) <= str(as_of))].sort_values("month")
    step = priced["usd"] / priced["usd"].shift(1)
    for month, times in zip(priced["month"], step):
        if times > MAX_STEP or times < 1 / MAX_STEP:
            problems.append(f"prices_monthly.csv: usd_kg in {month} is {times:.3g} times the last price")
            return


def _check_range(df: pd.DataFrame, problems: list[str]) -> None:
    missing = [c for c in RANGE_COLS if c not in df.columns]
    if missing:
        problems.append(f"price_range.csv: missing columns {missing}")
        return
    q = df[list(RANGE_COLS)].apply(pd.to_numeric, errors="coerce")
    if q.isna().any().any() or (q <= 0).any().any():
        problems.append("price_range.csv: NaN or non-positive quantile")
    elif not (q.diff(axis=1).iloc[:, 1:] >= 0).all().all():
        problems.append("price_range.csv: quantiles not ordered q05 <= ... <= q95")


def _check_stats(stats, nullable: set[str], problems: list[str]) -> None:
    if not isinstance(stats, dict):
        problems.append("stats.json: not an object")
        return
    for key, val in stats.items():
        if key == "as_of" or key == "peak_month":
            continue
        if val is None and key in nullable:
            continue
        if isinstance(val, str):
            continue
        if not _finite_number(val):
            problems.append(f"stats.json: {key} is not a finite number ({val!r})")


def validate_site_data(
    crop: CropConfig, out_dir: Path, today: date, max_lag_months: int | None = None
) -> list[str]:
    """Return human-readable problems with the crop's site data in `out_dir`; empty means OK.

    The price columns checked are the crop module's ``PRICE_COLUMNS``. A month may lack a price
    only where the crop's settings say so; a wholesale price and an export or import value may lack one
    in any month, because a month with few market days or little trade is left empty on purpose.
    ``max_lag_months`` defaults to the crop's own, and to at least ``VALUE_LAG_MONTHS`` for a trade value. A farm price is not looked at: it is copied by
    hand once a year and never makes a crop too old.
    """
    core = crop_module(crop.slug).CORE_OUTPUTS
    kind = price_kind(crop.slug)
    is_value, gaps_allowed = kind in VALUE_FLOWS, kind in (*VALUE_FLOWS, "wholesale")
    if max_lag_months is None:
        max_lag_months = max(crop.max_lag_months, VALUE_LAG_MONTHS) if is_value else crop.max_lag_months
    out_dir = Path(out_dir)
    problems: list[str] = []

    manifest = _load_json(out_dir / "manifest.json", problems)
    stats = _load_json(out_dir / "stats.json", problems)
    prices = _load_csv(out_dir / "prices_monthly.csv", problems)
    prange = _load_csv(out_dir / "price_range.csv", problems) if "price_range" in core else None

    as_of = None
    if manifest is not None:
        try:
            as_of = pd.Period(str(manifest["as_of"]), "M")
        except Exception:  # noqa: BLE001
            problems.append("manifest.json: as_of missing or unparseable")
        outputs = manifest.get("outputs") if isinstance(manifest, dict) else None
        if not isinstance(outputs, dict):
            problems.append("manifest.json: outputs missing or not an object")
            outputs = {}
        for name in core:
            if name not in outputs:
                problems.append(f"manifest.json: no entry for core output {name}")
    if as_of is not None:
        cutoff = _oldest_allowed(crop, pd.Period(today, "M") - max_lag_months)
        if as_of < cutoff:
            problems.append(f"manifest.json: as_of {as_of} is older than {max_lag_months} months before {today}")

    if prices is not None:
        _check_prices(prices, as_of, tuple(crop_module(crop.slug).PRICE_COLUMNS), crop, problems, gaps_allowed)
        _check_steps(prices, as_of, problems)
    if prange is not None:
        _check_range(prange, problems)
    if stats is not None:
        nullable = set(NULLABLE_STATS)
        if as_of is not None and (gaps_allowed or crop.may_be_unpriced(as_of - 1)):
            nullable |= {"usd_mom", crop.local_currency.mom_key}
        _check_stats(stats, nullable, problems)
    return problems
