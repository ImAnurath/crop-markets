"""From raw exchange rows to one monthly price: fix units, drop outliers, take the median."""

from dataclasses import dataclass

import pandas as pd

PER_TONNE = (300, 3000)       # a row this many times the reference is quoted per tonne
KEEP = (0.6, 1.67)            # a row outside this range of the month's median is dropped
NEIGHBOURS = 3                # months on each side used to check a month's own median


@dataclass
class Quality:
    rows: int
    unit_fixed: int
    dropped: int
    dropped_kg_share: float
    months_missing: int


def _references(price: pd.Series, month: pd.Series) -> pd.Series:
    """Each month's median, or its neighbours' median when the whole month is per tonne."""
    medians = price.groupby(month).median()
    medians.index = pd.PeriodIndex(medians.index, freq="M")
    refs = {}
    for m, own in medians.items():
        near = medians[(medians.index >= m - NEIGHBOURS) & (medians.index <= m + NEIGHBOURS)].drop(m)
        refs[str(m)] = near.median() if len(near) and own > PER_TONNE[0] * near.median() else own
    return month.map(refs)


def clean_daily(df: pd.DataFrame) -> tuple[pd.DataFrame, Quality]:
    """Rows in TRY per kg without outliers, and the counts of what was changed."""
    df = df[(df["quantity_kg"] > 0) & (df["price_avg"] > 0)].copy()
    month = df["date"].str[:7]

    times = df["price_avg"] / _references(df["price_avg"], month)
    per_tonne = times.between(*PER_TONNE)
    price_columns = [c for c in ("price_min", "price_max", "price_avg") if c in df]
    df.loc[per_tonne, price_columns] /= 1000

    times = df["price_avg"] / df.groupby(month)["price_avg"].transform("median")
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
