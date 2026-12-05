"""Modelling dataset: the target price series and an inputs frame aligned by information timing.

Row ``t`` of the inputs frame holds only what was known at the end of month ``t``.
Every timing shift happens here, once, so methods never need to think about it:

- usd_try:          USD/TRY of month t (old-lira rows divided by 1,000,000)
- cpi:              Turkish CPI of month t-1
- exports_kg:       Turkey shelled exports to World (HS 080222) of month t-3
- fao_production_t: FAOSTAT Türkiye production for year Y, visible from December of Y+1
- crop_estimate_t,
  crop_change:      Giresun crop estimate for harvest year Y, visible from August of Y;
                    crop_change = log(est_Y / est_{Y-1})
- frost_days:       March-April days with min temperature < 0, averaged over locations,
                    for year Y, visible from May of Y
- volume_kg:        Giresun registered volume (all buyers) of month t
- nat_crop_estimate_t,
  nat_crop_change:  official national crop estimate for harvest year Y (data/manual), visible from
                    the month in its visible_from column (August of Y unless the announcement is
                    known to be later); nat_crop_change = log(est_Y / est_{Y-1})
- crop_surprise,
  crop_vs_kfmib:    first-published Ministry estimate against last season's, and against the
                    exporters' (KFMİB) figure, from their announcement months
                    (crop_estimate_announcements.csv; see crop_surprise_feature)
- tmo_gap:          TMO purchase price against the market TRY price, from the announcement
                    month, held up to 12 months (tmo_purchase_price.csv; see tmo_feature)
                    The last three appear only when their data/manual file exists.

Lira target (``load_dataset_try``): the same months priced in TRY/kg, old-lira rows divided by
1,000,000, with two extra inputs:
- usd_try_eom:      last daily USD/TRY quote of month t (fx_daily.csv, known at the end of t)
- cpi:              as above (month t-1)

Periods are fixed by target month, not counted back from the end of the data, so a monthly
refresh never moves them: selection 2005-02 to 2014-12, confirmation 2015-01 to 2024-09
(together: the development period), seen 2024-10 to 2026-09 (the old holdout, scored once).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "interim"
MANUAL_DIR = DATA_DIR.parent / "manual"
NATIONAL_CROP_FILE = "national_crop_estimate.csv"
HORIZONS = (1, 3, 6)
FIRST_ORIGIN = pd.Period("2005-01", "M")
SELECTION_START = pd.Period("2005-02", "M")
SELECTION_END = pd.Period("2014-12", "M")
CONFIRMATION_START = pd.Period("2015-01", "M")
CONFIRMATION_END = pd.Period("2024-09", "M")
SEEN_START = pd.Period("2024-10", "M")
SEEN_END = pd.Period("2026-09", "M")
SHOCK_PERIODS: list[tuple[str, str]] = [
    ("2005-01", "2005-12"),
    ("2014-01", "2015-12"),
    ("2025-01", "2025-12"),
]
# Lira crises, by target month, for splitting lira-target scores. Fixed from the history of
# USD/TRY (2018 currency crisis; 2021 rate cuts through the 2022 inflation peak and the
# mid-2023 devaluation), not tuned on forecast errors.
LIRA_CRISES: list[tuple[str, str]] = [
    ("2018-05", "2018-12"),
    ("2021-09", "2023-12"),
]
OLD_LIRA_FACTOR = 1_000_000
TARGET_START = pd.Period("1995-01", "M")

_FILES = {
    "giresun_price": "giresun_monthly_price.csv",
    "giresun_crop": "giresun_crop.csv",
    "giresun_volume": "giresun_monthly_volume.csv",
    "weather": "weather_daily.csv",
    "comtrade": "comtrade_monthly.csv",
    "faostat": "faostat_production.csv",
    "cpi": "cpi_monthly.csv",
}


# Input columns each table feeds; with strict=False a missing table gives these as NaN.
_TABLE_COLUMNS = {
    "cpi": ["cpi"],
    "comtrade": ["exports_kg"],
    "faostat": ["fao_production_t"],
    "giresun_crop": ["crop_estimate_t", "crop_change"],
    "weather": ["frost_days"],
    "giresun_volume": ["volume_kg"],
}


# Optional hand-collected inputs (sprint Wave 2); each row has its publication date.
_MANUAL_FILES = {
    "crop_announcements": "crop_estimate_announcements.csv",
    "tmo": "tmo_purchase_price.csv",
}
_DATED = ("day", "month")  # date_precision values whose announced month is trusted


def load_tables(data_dir: Path = DATA_DIR, manual_dir: Path = MANUAL_DIR,
                strict: bool = True) -> dict[str, pd.DataFrame]:
    """Every interim table. With ``strict=False`` (the live forecasts) only the price table is
    required: a missing input table is left out and its input columns become NaN, so methods
    that need it can't forecast while the others still do."""
    tables = {}
    for key, name in _FILES.items():
        if strict or key == "giresun_price" or (data_dir / name).exists():
            tables[key] = pd.read_csv(data_dir / name)
    if (manual_dir / NATIONAL_CROP_FILE).exists():
        tables["national_crop"] = pd.read_csv(manual_dir / NATIONAL_CROP_FILE)
    for key, name in _MANUAL_FILES.items():
        if (manual_dir / name).exists():
            tables[key] = pd.read_csv(manual_dir / name, dtype={"announced": str},
                                      keep_default_na=False, na_values={"estimate_t": [""],
                                      "price_try_per_kg": [""]})
    return tables


def _year_month_index(df: pd.DataFrame) -> pd.PeriodIndex:
    return pd.PeriodIndex(
        [pd.Period(year=int(y), month=int(m), freq="M") for y, m in zip(df["year"], df["month"])]
    )


def _lagged(values: pd.Series, months: pd.PeriodIndex, lag: int) -> pd.Series:
    """Row m gets the value of month m - lag (NaN where that month is absent)."""
    shifted = values.copy()
    shifted.index = shifted.index + lag
    return shifted.reindex(months)


def _annual(values: pd.Series, visible_year: np.ndarray, months: pd.PeriodIndex) -> pd.Series:
    """Row m gets ``values[visible_year[m]]`` (NaN where that year is absent)."""
    return pd.Series(values.reindex(visible_year).to_numpy(), index=months)


def target_series(giresun_price: pd.DataFrame) -> pd.Series:
    s = pd.Series(
        giresun_price["price_avg_usd"].to_numpy(dtype=float), index=_year_month_index(giresun_price)
    )
    s = s[s.index >= TARGET_START]
    last = s.last_valid_index()
    idx = pd.period_range(TARGET_START, last, freq="M")
    return s.reindex(idx).rename("price_usd")


def target_series_try(giresun_price: pd.DataFrame) -> pd.Series:
    """Monthly average price in (new) TRY/kg; old-lira rows (pre-2005) divided by 1,000,000."""
    raw = giresun_price["price_avg_try"].to_numpy(dtype=float)
    old = giresun_price["old_lira"].astype(bool).to_numpy()
    s = pd.Series(np.where(old, raw / OLD_LIRA_FACTOR, raw), index=_year_month_index(giresun_price))
    s = s[s.index >= TARGET_START]
    last = s.last_valid_index()
    idx = pd.period_range(TARGET_START, last, freq="M")
    return s.reindex(idx).rename("price_try")


def fx_eom_feature(fx_daily: pd.DataFrame, months: pd.PeriodIndex) -> pd.Series:
    """Row t = the last daily USD/TRY quote dated inside month t (fx_daily is in new lira)."""
    dates = pd.to_datetime(fx_daily["date"])
    rows = fx_daily.assign(_date=dates).dropna(subset=["usd_try"]).sort_values("_date")
    last = rows.groupby(rows["_date"].dt.to_period("M"))["usd_try"].last().astype(float)
    return last.reindex(months).rename("usd_try_eom")


def crop_feature(crop: pd.DataFrame, months: pd.PeriodIndex) -> pd.DataFrame:
    est = crop.set_index("year")["estimate_t"].astype(float).sort_index()
    change = np.log(est / est.reindex(est.index - 1).to_numpy())
    year = np.asarray(months.year)
    visible = np.where(np.asarray(months.month) >= 8, year, year - 1)
    return pd.DataFrame(
        {
            "crop_estimate_t": _annual(est, visible, months),
            "crop_change": _annual(change, visible, months),
        },
        index=months,
    )


def national_crop_feature(national: pd.DataFrame, months: pd.PeriodIndex) -> pd.DataFrame:
    """Row m holds the estimate of the latest harvest year whose ``visible_from`` month is <= m."""
    t = national.sort_values("year")
    est = pd.Series(t["estimate_t"].astype(float).to_numpy(), index=t["year"].astype(int))
    change = np.log(est / est.reindex(est.index - 1).to_numpy())
    visible = pd.PeriodIndex(t["visible_from"], freq="M")
    if not visible.is_monotonic_increasing:
        raise ValueError("visible_from must not go backwards from one year to the next")
    pos = np.searchsorted(visible.asi8, months.asi8, side="right") - 1
    year = np.where(pos >= 0, est.index.to_numpy()[np.clip(pos, 0, None)], -1)
    return pd.DataFrame(
        {
            "nat_crop_estimate_t": _annual(est, year, months),
            "nat_crop_change": _annual(change, year, months),
        },
        index=months,
    )


def _announced_month(row) -> pd.Period | None:
    """The announcement month if its date is trusted (precision day or month), else None."""
    text = str(row["announced"]).strip()
    if row["date_precision"] in _DATED and text:
        return pd.Period(text[:7], "M")
    return None


def _first_dated(rows: pd.DataFrame, value_col: str) -> tuple[float, pd.Period] | None:
    """(value, month) of the earliest dated row with a value, or None."""
    dated = [(m, float(v)) for (_, r), v in zip(rows.iterrows(), rows[value_col])
             if pd.notna(v) and (m := _announced_month(r)) is not None]
    if not dated:
        return None
    month, value = min(dated, key=lambda t: t[0])
    return value, month


def _current_season(known: dict[int, pd.Period], month: pd.Period) -> int | None:
    seen = [y for y, k in known.items() if k <= month]
    return max(seen) if seen else None


def crop_surprise_feature(announcements: pd.DataFrame, national: pd.DataFrame,
                          months: pd.PeriodIndex) -> pd.DataFrame:
    """Crop-estimate surprise per month, from first-published figures.

    Each season's estimate is the Ministry's first-published national figure, known from its
    announcement month (precision day or month). A Ministry figure without a trusted date, or a
    season with no Ministry row, uses ``national`` (the exchange's record), known from its
    ``visible_from`` month + 1. Row m holds the latest season known by m:

    - crop_surprise: log(estimate / last season's estimate)
    - crop_vs_kfmib: log(Ministry estimate / KFMİB estimate) for that season, once both are
      known (the later of the two months); NaN without a dated KFMİB figure.
    - crop_season: the harvest year those two columns belong to (NaN before any).
    """
    nat = {int(y): (float(v), pd.Period(str(vis), "M") + 1)
           for y, v, vis in zip(national["year"], national["estimate_t"],
                                national["visible_from"])}
    ann = announcements[announcements["scope"] == "national"]
    ministry = ann[ann["source"].str.contains("Ministry")]
    kfmib = ann[ann["source"].str.contains("KFMİB")]
    est: dict[int, float] = {}
    known: dict[int, pd.Period] = {}
    for year in sorted(set(nat) | set(ministry["year"].astype(int))):
        rows = ministry[ministry["year"].astype(int) == year]
        first = _first_dated(rows, "estimate_t")
        if first is None and year in nat:
            values = rows["estimate_t"].dropna()
            first = (float(values.iloc[0]) if len(values) else nat[year][0], nat[year][1])
        if first is not None:
            est[year], known[year] = first
    exporters = {}
    for year in set(kfmib["year"].astype(int)):
        got = _first_dated(kfmib[kfmib["year"].astype(int) == year], "estimate_t")
        if got is not None:
            exporters[year] = got
    surprise, versus, seasons = [], [], []
    for m in months:
        y = _current_season(known, m)
        s = v = np.nan
        seasons.append(np.nan if y is None else float(y))
        if y is not None:
            if y - 1 in est and known[y - 1] <= m:
                s = float(np.log(est[y] / est[y - 1]))
            if y in exporters and exporters[y][1] <= m:
                v = float(np.log(est[y] / exporters[y][0]))
        surprise.append(s)
        versus.append(v)
    return pd.DataFrame({"crop_surprise": surprise, "crop_vs_kfmib": versus,
                         "crop_season": seasons}, index=months)


TMO_HOLD = 12  # months a TMO price stays current (a season with no purchase has none)


def tmo_feature(tmo: pd.DataFrame, price_try: pd.Series, months: pd.PeriodIndex) -> pd.Series:
    """tmo_gap: log(TMO purchase price / market TRY price in the announcement month), from the
    first dated announcement of each season, held for TMO_HOLD months or until the next one."""
    events = []
    for season in sorted(set(tmo["season"].astype(int))):
        rows = tmo[tmo["season"].astype(int) == season]
        first = _first_dated(rows, "price_try_per_kg")
        if first is None:
            continue
        price, month = first
        market = price_try.get(month, np.nan)
        events.append((month, float(np.log(price / market)) if pd.notna(market) else np.nan))
    events.sort(key=lambda e: e[0])
    out = []
    for m in months:
        live = [(a, g) for a, g in events if a <= m and (m - a).n < TMO_HOLD]
        out.append(live[-1][1] if live else np.nan)
    return pd.Series(out, index=months, name="tmo_gap")


def frost_feature(weather: pd.DataFrame, months: pd.PeriodIndex) -> pd.Series:
    dates = pd.to_datetime(weather["date"])
    spring = weather[dates.dt.month.isin([3, 4])].assign(year=dates.dt.year)
    per_location = (
        spring.assign(frost=spring["temperature_2m_min"] < 0)
        .groupby(["year", "location"])["frost"]
        .sum()
    )
    per_year = per_location.groupby(level="year").mean().astype(float)
    year = np.asarray(months.year)
    visible = np.where(np.asarray(months.month) >= 5, year, year - 1)
    return _annual(per_year, visible, months).rename("frost_days")


def fao_feature(fao: pd.DataFrame, months: pd.PeriodIndex) -> pd.Series:
    rows = fao[(fao["area"] == "Türkiye") & (fao["element"] == "Production")]
    prod = rows.set_index("year")["value"].astype(float)
    year = np.asarray(months.year)
    visible = np.where(np.asarray(months.month) == 12, year - 1, year - 2)
    return _annual(prod, visible, months).rename("fao_production_t")


def exports_feature(comtrade: pd.DataFrame, months: pd.PeriodIndex) -> pd.Series:
    rows = comtrade[(comtrade["partner"] == "World") & (comtrade["product"] == "shelled")]
    kg = rows.groupby(pd.PeriodIndex(rows["month"], freq="M"))["net_kg"].sum().astype(float)
    return _lagged(kg, months, 3).rename("exports_kg")


def fx_feature(giresun_price: pd.DataFrame, months: pd.PeriodIndex) -> pd.Series:
    rate = giresun_price["usd_try"].astype(float).to_numpy()
    old = giresun_price["old_lira"].astype(bool).to_numpy()
    s = pd.Series(np.where(old, rate / OLD_LIRA_FACTOR, rate), index=_year_month_index(giresun_price))
    return s.reindex(months).rename("usd_try")


def cpi_feature(cpi: pd.DataFrame, months: pd.PeriodIndex) -> pd.Series:
    s = pd.Series(cpi["cpi"].astype(float).to_numpy(), index=pd.PeriodIndex(cpi["month"], freq="M"))
    return _lagged(s, months, 1).rename("cpi")


def volume_feature(volume: pd.DataFrame, months: pd.PeriodIndex) -> pd.Series:
    kg = volume.groupby(_year_month_index(volume))["quantity_kg"].sum().astype(float)
    return kg.reindex(months).rename("volume_kg")


def build_inputs(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    months = target_series(tables["giresun_price"]).index
    features = {
        "cpi": cpi_feature, "comtrade": exports_feature, "faostat": fao_feature,
        "giresun_crop": crop_feature, "weather": frost_feature, "giresun_volume": volume_feature,
    }
    parts = [fx_feature(tables["giresun_price"], months)]
    for key, feature in features.items():
        if key in tables:
            parts.append(feature(tables[key], months))
        else:
            parts.append(pd.DataFrame(np.nan, index=months, columns=_TABLE_COLUMNS[key]))
    if "national_crop" in tables:
        parts.append(national_crop_feature(tables["national_crop"], months))
    if "crop_announcements" in tables:
        national = tables.get("national_crop",
                              pd.DataFrame(columns=["year", "estimate_t", "visible_from"]))
        parts.append(crop_surprise_feature(tables["crop_announcements"], national, months))
    if "tmo" in tables:
        price_try = target_series_try(tables["giresun_price"])
        parts.append(tmo_feature(tables["tmo"], price_try, months))
    return pd.concat(parts, axis=1)


def load_dataset(data_dir: Path = DATA_DIR, strict: bool = True) -> tuple[pd.Series, pd.DataFrame]:
    tables = load_tables(data_dir, strict=strict)
    return target_series(tables["giresun_price"]), build_inputs(tables)


def load_dataset_try(data_dir: Path = DATA_DIR,
                     strict: bool = True) -> tuple[pd.Series, pd.DataFrame]:
    """Lira target (TRY/kg) and the USD inputs plus ``usd_try_eom``, on the same months."""
    tables = load_tables(data_dir, strict=strict)
    target = target_series_try(tables["giresun_price"])
    inputs = build_inputs(tables).reindex(target.index)
    fx_path = data_dir / "fx_daily.csv"
    if strict or fx_path.exists():
        inputs["usd_try_eom"] = fx_eom_feature(pd.read_csv(fx_path), target.index)
    else:
        inputs["usd_try_eom"] = np.nan
    return target, inputs
