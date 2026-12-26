"""What the chickpea analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph


def three_prices_found(prices: pd.DataFrame) -> str | None:
    """Both prices as a share of the farm price: the middle month of all, and of the last year with
    enough months."""
    p = prices.dropna(subset=["exchange_ratio", "export_ratio"])
    years = p.groupby(p["month"].astype(str).str[:4])[["exchange_ratio", "export_ratio"]]
    full = years.median()[years.size() >= an.FULL_YEAR]
    if full.empty:
        return None
    return an.say("chickpea.analyses.three_prices", "found", first=str(p["month"].min())[:4],
                  exchange=ph.fmt_pct(p["exchange_ratio"].median()), export=ph.fmt_pct(p["export_ratio"].median()),
                  year=full.index[-1], exchange_last=ph.fmt_pct(full["exchange_ratio"].iloc[-1]),
                  export_last=ph.fmt_pct(full["export_ratio"].iloc[-1]))


def in_and_out_found(flows: pd.DataFrame) -> str | None:
    f = flows.dropna(subset=["import_export_ratio"]).sort_values("year")
    if f.empty:
        return None
    first, last = f.iloc[0], f.iloc[-1]
    return an.say("chickpea.analyses.in_and_out", "found", year=int(last["year"]),
                  imported=ph.fmt_tonnes(last["imported_t"]), exported=ph.fmt_tonnes(last["exported_t"]),
                  ratio=ph.fmt_pct(last["import_export_ratio"]), first_year=int(first["year"]),
                  first_ratio=ph.fmt_pct(first["import_export_ratio"]))
