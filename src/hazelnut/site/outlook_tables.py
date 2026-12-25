"""The outlook tables of every crop: normal and unusual months, the export outlook and its test,
event effects and harvest estimates. Each crop names its series; the method is the same."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import pandas as pd

from hazelnut.site import outlook as ol

Tables = dict[str, pd.DataFrame]


@dataclass(frozen=True)
class Effect:
    """One event and one trade flow it may have changed; ``first_month`` is its first full month."""

    event_key: str
    flow: str
    product: str
    first_month: str


def world_tonnes(trade: pd.DataFrame, flow: str | None = None, product: str | None = None) -> pd.Series:
    """Monthly tonnes to or from the world; a month without a weight is missing."""
    d = trade[trade["partner"] == "World"]
    if flow:
        d = d[d["flow"] == flow]
    if product:
        d = d[d["product"] == product]
    kg = d.groupby("month")["net_kg"].sum(min_count=1)
    return pd.Series(kg.to_numpy() / 1000, index=pd.PeriodIndex(kg.index, freq="M"))


def price_series(prices: pd.DataFrame) -> pd.Series:
    return pd.Series(prices["usd_kg"].to_numpy(dtype=float), index=pd.PeriodIndex(prices["month"], freq="M"))


def event_tables(series: Callable[[str, str], pd.Series], effects: Sequence[Effect]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(one row per effect, one row per effect and month)."""
    rows, paths = [], []
    for e in effects:
        found = ol.event_effect(series(e.flow, e.product), e.first_month)
        if found is None:
            continue
        key = {"event_key": e.event_key, "flow": e.flow, "product": e.product}
        rows.append(key | {"first_month": e.first_month} | found[0])
        paths.append(found[1].assign(**key))
    if not rows:
        raise ValueError("no event has enough months around it")
    return pd.DataFrame(rows), pd.concat(paths, ignore_index=True)


def _filled(name: str, build: Callable[[Tables], pd.DataFrame]) -> Callable[[Tables], pd.DataFrame]:
    """An empty table is a failure of that table, so its last good file stays."""
    def checked(tables: Tables) -> pd.DataFrame:
        out = build(tables)
        if out.empty:
            raise ValueError(f"{name}: not enough history")
        return out
    return checked


def builders(prices: Callable[[Tables], pd.DataFrame], trade: Callable[[Tables], pd.DataFrame],
             needs_prices: Sequence[str], needs_trade: Sequence[str], export: tuple[str | None, str | None],
             harvest: tuple[Callable[[Tables], pd.DataFrame], Sequence[str]], effects: Sequence[Effect] = ()) -> dict:
    """OUTLOOK_BUILDERS entries. ``harvest`` builds the estimates: (builder, tables it needs). ``export`` is the (flow, product) of the crop's main export."""
    exports = lambda tables: world_tonnes(trade(tables), *export)  # noqa: E731

    def events(tables: Tables) -> tuple[pd.DataFrame, pd.DataFrame]:
        rows = trade(tables)
        return event_tables(lambda flow, product: world_tonnes(rows, flow, product), effects)

    out = {
        "price_moves": (lambda tables: ol.price_moves(price_series(prices(tables))), tuple(needs_prices)),
        "export_normal": (lambda tables: ol.unusual_exports(exports(tables)), tuple(needs_trade)),
        "export_outlook": (lambda tables: ol.outlook(exports(tables)), tuple(needs_trade)),
        "export_test": (lambda tables: ol.outlook_test(exports(tables)), tuple(needs_trade)),
        "harvest_estimate": (harvest[0], tuple(harvest[1])),
    }
    if effects:
        out["event_effects"] = (lambda tables: events(tables)[0], tuple(needs_trade))
        out["event_paths"] = (lambda tables: events(tables)[1], tuple(needs_trade))
    return {name: (_filled(name, build), needs) for name, (build, needs) in out.items()}
