"""What a normal month and a normal harvest look like, from earlier data only.

One method for every crop: monthly exports are forecast with the mean of three simple methods in
logs (damped exponential smoothing with a season; the recent level plus the usual season; the
average of the last three years). The same forecasts, made at every past month, give the test
against "same month last year", the range, the unusual months and the ordinary gaps an event is
compared with. Harvests start from the five-year average, corrected by the two-year cycle and, if
given, the weather.
"""

from __future__ import annotations

import warnings
from collections.abc import Sequence
from functools import lru_cache

import numpy as np
import pandas as pd

from hazelnut.site.seasons import check_export_season

HORIZON = 12
FIRST_ORIGIN = 60  # months of history before the first forecast
MIN_ERRORS = 24  # past errors a range needs
UNUSUAL = 0.95  # a month is unusual when its error beats this share of the earlier ones
RANGE = (0.1, 0.9)  # the 80% range of the outlook
PASS_HORIZONS = 6  # the outlook is judged over these months
MARGIN = 0.9  # shown only with an error at least 10% below the simple rule's
EVENT_MONTHS = 12  # an event is followed this long, and at least MIN_EVENT_MONTHS
MIN_EVENT_MONTHS = 6
AVERAGE_YEARS = 5
SEASON_ERRORS = 8  # earlier seasons needed to call one unusual: there is only one a year
MIN_TRAIN = 12  # harvests to learn from before the first estimate
RIDGE = 3.0  # keeps the correction small while there are few harvests


def _level_and_season(y: np.ndarray) -> np.ndarray:
    n, years = len(y), range(1, 5)
    middle = {k: y[n - 12 * k - 6:n - 12 * k + 6].mean() for k in years}
    season = np.mean([y[n - 12 * k:n - 12 * k + 12] - middle[k] for k in years], axis=0)
    recent = np.mean([y[n - 12 * k - 3:n - 12 * k] - middle[k] for k in years], axis=0)
    return season + (y[-3:] - recent).mean()


def _smoothing(y: np.ndarray) -> np.ndarray:
    from statsmodels.tsa.holtwinters import ExponentialSmoothing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="add", seasonal_periods=12)
        return np.asarray(model.fit().forecast(HORIZON))


def _forecast(y: np.ndarray) -> np.ndarray:
    """The next 12 log values after ``y``."""
    average = np.mean([y[len(y) - 12 * k:len(y) - 12 * k + 12] for k in (1, 2, 3)], axis=0)
    return np.mean([_smoothing(y), _level_and_season(y), average], axis=0)


@lru_cache(maxsize=32)
def _forecasts(values: tuple[float, ...]) -> np.ndarray:
    """Row i: the forecast made after the first FIRST_ORIGIN + i months. Gaps in the history are
    bridged with the last known value, so no later month is used."""
    y = pd.Series(np.log(np.array(values))).ffill().to_numpy()
    return np.array([_forecast(y[:i]) for i in range(FIRST_ORIGIN, len(y) + 1)])


def _monthly(series: pd.Series) -> pd.Series:
    """One row a month from the first real value to the last; zero counts as not reported."""
    s = series.where(series > 0).dropna()
    return s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M")).astype(float)


def _made(s: pd.Series) -> np.ndarray:
    return _forecasts(tuple(s.to_numpy()))


def backtest(series: pd.Series) -> pd.DataFrame:
    """Every past forecast with what happened: origin (months known), horizon and log values."""
    s = _monthly(series)
    logs, made = np.log(s.to_numpy()), _made(s)
    rows = [(o, h + 1, made[o - FIRST_ORIGIN, h], logs[o - 12 + h], logs[o + h])
            for o in range(FIRST_ORIGIN, len(s)) for h in range(min(HORIZON, len(s) - o))]
    return pd.DataFrame(rows, columns=["origin", "horizon", "forecast", "last_year", "actual"])


def outlook(series: pd.Series) -> pd.DataFrame:
    """The next 12 months with the 80% range of past errors at the same distance."""
    s, past = _monthly(series), backtest(series)
    errors = (past["actual"] - past["forecast"]).groupby(past["horizon"])
    low, high = (errors.quantile(q).to_numpy() for q in RANGE)
    middle = _made(s)[-1]
    return pd.DataFrame({
        "month": pd.period_range(s.index[-1] + 1, periods=HORIZON, freq="M").astype(str),
        "horizon": range(1, HORIZON + 1), "expected_t": np.exp(middle),
        "low_t": np.exp(middle + np.minimum(low, 0)), "high_t": np.exp(middle + np.maximum(high, 0)),
        "last_year_t": s.to_numpy()[-12:]})


def outlook_test(series: pd.Series) -> pd.DataFrame:
    """Mean absolute log error by horizon, beside "same month last year", and how often the 80%
    range, set from forecasts already checked by then, held the real figure."""
    rows = []
    past = backtest(series).dropna()
    for h, d in past.groupby("horizon"):
        error = (d["actual"] - d["forecast"]).reset_index(drop=True)
        inside = []
        for i in range(MIN_ERRORS + h, len(error)):  # the last h forecasts were still open
            low, high = error.iloc[:i - h].quantile(list(RANGE))
            inside.append(min(low, 0) <= error.iloc[i] <= max(high, 0))
        rows.append((h, error.abs().mean(), (d["actual"] - d["last_year"]).abs().mean(), len(d),
                     np.mean(inside) if inside else np.nan))
    return pd.DataFrame(rows, columns=["horizon", "error", "last_year_error", "n", "covered"])


def passes(test: pd.DataFrame) -> bool:
    d = test[test["horizon"] <= PASS_HORIZONS]
    return bool(d["error"].mean() < MARGIN * d["last_year_error"].mean())


def _flags(change: np.ndarray, fewest: int = MIN_ERRORS) -> tuple[np.ndarray, np.ndarray]:
    """(limit, flag) per row: the limit is the 95% quantile of the earlier sizes, once there are ``fewest``."""
    limit, flag = np.full(len(change), np.nan), np.full(len(change), "", dtype=object)
    for i, value in enumerate(change):
        earlier = np.abs(change[:i])
        earlier = earlier[~np.isnan(earlier)]
        if len(earlier) < fewest:
            continue
        limit[i] = np.quantile(earlier, UNUSUAL)
        if abs(value) > limit[i]:
            flag[i] = "high" if value > 0 else "low"
    return limit, flag


def unusual_exports(series: pd.Series) -> pd.DataFrame:
    """Each month's exports beside what the months before it pointed to."""
    s, made = _monthly(series), _made(_monthly(series))
    middle = made[:len(s) - FIRST_ORIGIN, 0]
    actual = np.log(s.to_numpy()[FIRST_ORIGIN:])
    limit, flag = _flags(actual - middle)
    out = pd.DataFrame({"month": s.index[FIRST_ORIGIN:].astype(str), "export_t": np.exp(actual),
                        "expected_t": np.exp(middle), "low_t": np.exp(middle - limit),
                        "high_t": np.exp(middle + limit), "flag": flag})
    return out[out["low_t"].notna()].reset_index(drop=True)


def season_totals(series: pd.Series, season_months: Sequence[int]) -> pd.DataFrame:
    """Each season's exports beside the mean of the five seasons before it. A season counts only when
    every one of its months is in ``series`` with a figure; zero is a figure here, a gap is not."""
    check_export_season(season_months)
    s = series[series.index.month.isin(season_months)].astype(float)
    by_year = s.groupby(s.index.year)
    total = by_year.sum().where(by_year.count() == len(season_months))
    total = total.reindex(range(total.index.min(), total.index.max() + 1))
    average = total.shift(1).rolling(AVERAGE_YEARS).mean()
    average = average.where(average > 0)
    # Sizes are compared in logs, as for months; a season below 1% of the average counts as 1%.
    logs = np.log(total.clip(lower=average * 0.01) / average).to_numpy()
    out = pd.DataFrame({"year": total.index, "export_t": total.to_numpy(), "average_t": average.to_numpy(),
                        "change": (total / average - 1).to_numpy(), "flag": _flags(logs, SEASON_ERRORS)[1]})
    return out[out["export_t"].notna()].reset_index(drop=True)


def price_moves(prices: pd.Series) -> pd.DataFrame:
    """Each month's price change (a share) and whether it was large for the months before it."""
    s = _monthly(prices)
    change = np.log(s).diff().to_numpy()
    limit, flag = _flags(change)
    return pd.DataFrame({"month": s.index.astype(str), "change": np.expm1(change),
                         "low": np.expm1(-limit), "high": np.expm1(limit), "flag": flag}).iloc[1:].reset_index(drop=True)


def event_effect(series: pd.Series, first_month: str) -> tuple[dict, pd.DataFrame] | None:
    """The year from ``first_month`` against the forecast made just before it, and how often an
    ordinary starting month had a total gap at least as big. None without enough months."""
    s, made = _monthly(series), _made(_monthly(series))
    values, start = s.to_numpy(), s.index.get_indexer([pd.Period(first_month, "M")])[0]
    months = min(EVENT_MONTHS, len(s) - start)
    if start < FIRST_ORIGIN + MIN_ERRORS or months < MIN_EVENT_MONTHS:
        return None

    def gap(i: int) -> float:
        real, expected = values[i:i + months], np.exp(made[i - FIRST_ORIGIN][:months])
        known = ~np.isnan(real)
        return np.log(real[known].sum() / expected[known].sum()) if known.any() else np.nan

    # Ordinary starts: their window ends before the event, or they start after it is over.
    ordinary = [i for i in range(FIRST_ORIGIN, len(s) - months + 1)
                if i + months <= start or i >= start + months]
    gaps = np.array([gap(i) for i in ordinary])
    gaps = gaps[~np.isnan(gaps)]
    effect = gap(start)
    past = backtest(series)
    past = past[past["origin"] + past["horizon"] <= start]
    errors = (past["actual"] - past["forecast"]).groupby(past["horizon"])
    middle = made[start - FIRST_ORIGIN][:months]
    low, high = (errors.quantile(q).to_numpy()[:months] for q in RANGE)
    path = pd.DataFrame({"month": s.index[start:start + months].astype(str), "actual_t": values[start:start + months],
                         "expected_t": np.exp(middle), "low_t": np.exp(middle + np.minimum(low, 0)),
                         "high_t": np.exp(middle + np.maximum(high, 0))})
    return ({"months": months, "gap": float(np.expm1(effect)), "ordinary": len(gaps),
             "share_as_big": float(np.mean(np.abs(gaps) >= abs(effect)))}, path)


def harvest_estimate(harvest: pd.Series, weather: pd.DataFrame | None = None) -> pd.DataFrame:
    """One estimate a year from earlier harvests (and that year's weather), the next year included
    when its weather is known. It has to beat the five-year average (``average``) and the last
    harvest (``last``)."""
    y = np.log(harvest.dropna().sort_index())
    y = y.reindex(range(y.index.min(), y.index.max() + 2))
    average = y.shift(1).rolling(AVERAGE_YEARS).mean()
    clues = pd.DataFrame({"last_gap": y.shift(1) - y.shift(1).rolling(AVERAGE_YEARS).mean()})
    if weather is not None:
        clues = clues.join(weather)
    gap = y - average
    usable = clues.notna().all(axis=1) & average.notna()
    rows, errors = [], []
    for year in clues.index[usable]:
        train = usable & gap.notna() & (clues.index < year)
        if train.sum() < MIN_TRAIN:
            continue
        x, target = clues[train], gap[train]
        mean, spread = x.mean(), x.std().replace(0, 1.0)
        z = ((x - mean) / spread).to_numpy()
        weights = np.linalg.solve(z.T @ z + RIDGE * np.eye(z.shape[1]), z.T @ (target - target.mean()).to_numpy())
        middle = average[year] + target.mean() + float(((clues.loc[year] - mean) / spread).to_numpy() @ weights)
        known = np.quantile(np.abs(errors), 0.8) if len(errors) >= 8 else np.nan
        rows.append((year, np.exp(y[year]), np.exp(middle), np.exp(middle - known), np.exp(middle + known),
                     np.exp(average[year]), np.exp(y[year - 1])))
        if not np.isnan(y[year]):
            errors.append(y[year] - middle)
    return pd.DataFrame(rows, columns=["year", "actual", "estimate", "low", "high", "average", "last"])


def harvest_score(estimates: pd.DataFrame) -> dict:
    """Mean absolute log errors on the same years; ``simple_error`` is the better simple rule's."""
    d = estimates.dropna(subset=["actual"])
    error, average, last = (float(np.abs(np.log(d["actual"] / d[c])).mean()) for c in ("estimate", "average", "last"))
    simple = min(average, last)
    return {"years": len(d), "error": error, "simple_error": simple, "passes": error < MARGIN * simple}
