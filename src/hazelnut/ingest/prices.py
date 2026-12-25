"""From raw exchange rows to one monthly price: fix units, drop outliers, take the median."""

from dataclasses import dataclass

import pandas as pd

PER_TONNE = (300, 3000)       # a row this many times the reference is quoted per tonne
KEEP = (0.6, 1.67)            # a row outside this range of the month's median is dropped
NEIGHBOURS = 3                # months on each side used to check a month's own median
THIN_MONTH = 3  # fewer sales than this cannot show a month's usual price


@dataclass
class Quality:
    rows: int
    unit_fixed: int
    dropped: int
    dropped_kg_share: float
    months_missing: int


def _near(medians: pd.Series, m: pd.Period) -> float:
    """The median of the months around ``m``, without ``m`` itself (NaN when there are none)."""
    return medians[(medians.index >= m - NEIGHBOURS) & (medians.index <= m + NEIGHBOURS)].drop(m).median()


def _month_medians(price: pd.Series, month: pd.Series) -> pd.Series:
    medians = price.groupby(month).median()
    medians.index = pd.PeriodIndex(medians.index, freq="M")
    return medians


def _references(price: pd.Series, month: pd.Series) -> pd.Series:
    """Each month's median, or a usual price from other months when the whole month is per tonne.

    That is the last priced months before it, however long ago and already corrected: a season
    can reopen after months without trades. The neighbours stand in at the start of a series."""
    medians = _month_medians(price, month)
    refs = {}
    for m, own in medians.items():
        before = pd.Series(list(refs.values())[-NEIGHBOURS:], dtype=float).median()
        usual = [ref for ref in (before, _near(medians, m)) if own > PER_TONNE[0] * ref]
        refs[str(m)] = usual[0] if usual else own
    return month.map(refs)


def _usual(price: pd.Series, month: pd.Series) -> pd.Series:
    """The price a sale is compared with: its month's median, or the neighbours' median when
    the month has too few sales to show what is usual."""
    medians, sales = _month_medians(price, month), month.value_counts()
    refs = {}
    for m, own in medians.items():
        near = _near(medians, m)
        refs[str(m)] = near if sales[str(m)] < THIN_MONTH and near > 0 else own
    return month.map(refs)


def clean_daily(df: pd.DataFrame) -> tuple[pd.DataFrame, Quality]:
    """Rows in TRY per kg without outliers, and the counts of what was changed."""
    df = df[(df["quantity_kg"] > 0) & (df["price_avg"] > 0)].copy()
    month = df["date"].str[:7]

    times = df["price_avg"] / _references(df["price_avg"], month)
    per_tonne = times.between(*PER_TONNE)
    price_columns = [c for c in ("price_min", "price_max", "price_avg") if c in df]
    df.loc[per_tonne, price_columns] /= 1000

    times = df["price_avg"] / _usual(df["price_avg"], month)
    keep = times.between(*KEEP)
    months = pd.PeriodIndex(month[keep].unique(), freq="M")
    span = (months.max() - months.min()).n + 1 if len(months) else 0
    quality = Quality(
        rows=len(df), unit_fixed=int(per_tonne.sum()), dropped=int((~keep).sum()),
        dropped_kg_share=float(df.loc[~keep, "quantity_kg"].sum() / df["quantity_kg"].sum()) if len(df) else 0.0,
        months_missing=span - len(months),
    )
    return df[keep].reset_index(drop=True), quality


def exchange_monthly(clean: pd.DataFrame) -> pd.DataFrame:
    """One volume-weighted price per exchange and month."""
    df = clean.assign(month=clean["date"].str[:7], value=clean["price_avg"] * clean["quantity_kg"])
    out = df.groupby(["month", "exchange"], as_index=False).agg(
        value=("value", "sum"), quantity_kg=("quantity_kg", "sum"), trade_days=("date", "nunique"))
    out["try_kg"] = out["value"] / out["quantity_kg"]
    return out[["month", "exchange", "try_kg", "quantity_kg", "trade_days"]]


def headline_monthly(ex_monthly: pd.DataFrame, first: str, last: str) -> pd.DataFrame:
    """The median of the exchanges. Months without trades stay in the table, empty."""
    months = pd.period_range(first, last, freq="M").astype(str)
    grouped = ex_monthly.groupby("month")["try_kg"].agg(["median", "count"]).reindex(months)
    return pd.DataFrame({"month": months, "try_kg": grouped["median"].to_numpy(),
                         "exchanges": grouped["count"].fillna(0).astype(int).to_numpy()})
