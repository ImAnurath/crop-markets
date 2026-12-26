"""What the chickpea analysis pages found."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from hazelnut.site import analyses as an
from hazelnut.site import charts, i18n
from hazelnut.site import page_helpers as ph

RATIOS = ["exchange_ratio", "export_ratio"]


def yearly_ratios(prices: pd.DataFrame) -> pd.DataFrame:
    """The median month of each year with enough months: both prices as a share of the farm price."""
    p = prices.dropna(subset=RATIOS)
    years = p.groupby(p["month"].astype(str).str[:4].astype(int).rename("year"))[RATIOS]
    return years.median()[years.size() >= an.FULL_YEAR]


def ratio_lines(ratios: pd.DataFrame, columns: dict[str, str]) -> go.Figure:
    """Shares of the farm price by year, in percent as the text gives them, from zero."""
    fig = charts.yearly_lines(ratios.reset_index(), columns)
    for trace in fig.data:
        trace.update(charts._pct_hover(list(trace.y)))
    axis = charts._pct_axis(0, ratios.max().max())
    fig.update_yaxes({"ticksuffix": "", "tickformat": "", **axis})
    return fig


def three_prices_found(prices: pd.DataFrame) -> str | None:
    """Both prices as a share of the farm price: the median month of all, and of the last full year."""
    p, full = prices.dropna(subset=RATIOS), yearly_ratios(prices)
    if full.empty:
        return None
    exchange, export = p[RATIOS].median()
    exchange_last, export_last = full.iloc[-1]
    return an.say("chickpea.analyses.three_prices", "found", first=str(p["month"].min())[:4],
                  exchange=ph.fmt_pct(exchange), export=ph.fmt_pct(export), year=full.index[-1],
                  exchange_last=ph.fmt_pct(exchange_last), export_last=ph.fmt_pct(export_last))


def _known(flows: pd.DataFrame) -> pd.DataFrame:
    return flows.dropna(subset=["imported_t", "exported_t"]).sort_values("year")


def in_and_out_found(flows: pd.DataFrame) -> str | None:
    """The last year, and in how many years imports were larger since the first time they were."""
    f = _known(flows)
    if f.empty:
        return None
    last, larger = f.iloc[-1], f.loc[f["imported_t"] > f["exported_t"], "year"]
    say = lambda key, **values: an.say("chickpea.analyses.in_and_out", key, **values)  # noqa: E731
    now = say("found", year=int(last["year"]), imported=ph.fmt_tonnes(last["imported_t"]),
              exported=ph.fmt_tonnes(last["exported_t"]), ratio=ph.fmt_pct(last["imported_t"] / last["exported_t"]))
    if larger.empty:
        return f"{now} {say('never_larger', first=int(f['year'].iloc[0]))}"
    since = int(larger.iloc[0])
    key = "larger" if since > f["year"].iloc[0] else "larger_from_start"
    return f"{now} " + say(key, since=since, years=int((f["year"] >= since).sum()), n=len(larger))
