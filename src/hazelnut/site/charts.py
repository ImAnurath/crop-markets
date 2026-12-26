"""Plotly chart helpers for the portfolio site (rendered by Quarto at build time).

In a page cell, build a figure with a helper below and pass it to ``show(fig)``. That
writes the figure as JSON into a sized placeholder; ``site/assets/site.js`` loads
plotly.js once (non-blocking), draws every chart, and re-styles them from the page's
CSS variables on load and whenever the colour scheme toggles.

Colours here are the dark-theme design tokens; site.js finds the colours to swap by
the ``meta`` role on each trace (``"fg"`` neutral
marks, ``"accent"`` emphasis marks, ``"series-3"`` and ``"series-4"`` further lines,
``"accent-fill"`` amber bands) and by the
``name`` of each shape (``"shock"`` amber bands, ``"ref"`` dim reference lines), so keep
those roles when adding charts.

Helpers set no titles: every chart panel's title and takeaway subtitle are page HTML.
Legend names, hover text, axis titles and buttons come from ``site/i18n/{en,tr}.yml``
("chart.*") in the active language.
Must not import torch or any forecasting method (CI installs requirements-site.txt).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import html
import itertools
import math
from collections.abc import Callable, Sequence
from functools import lru_cache

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio

from hazelnut.site import i18n
from hazelnut.site.i18n import t
from hazelnut.site.labels import OTHER_PARTNER, method_name, partner_label, shock_span
from hazelnut.site.plotly_locales import LOCALES

# Dark-theme tokens (global constraints). site.js swaps in the light ones.
FG = "#eeeae4"
MUTED = "#a39d94"
DIM = "#6f6a63"
LINE = "#26231f"
PANEL = "#121110"
ACCENT = "#c8913f"
SERIES_3, SERIES_4 = "#3987e5", "#d55181"  # --series-3 and --series-4 of the theme
ACCENT_SOFT = "rgba(200,145,63,0.14)"
ACCENT_SOFTER = "rgba(200,145,63,0.08)"
TRANSPARENT = "rgba(0,0,0,0)"

FONT = "Geist, system-ui, sans-serif"
MONO = "'Geist Mono', ui-monospace, monospace"

# Plotly config for every chart: no toolbar, resize with the panel.
CONFIG = {"displayModeBar": False, "responsive": True, "scrollZoom": False}

_SHOCK_OPACITY = 0.24


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _axis(**extra) -> dict:
    base = dict(
        showgrid=False, zeroline=False, showline=False, ticks="",
        tickfont=dict(family=MONO, size=11, color=DIM),
        title=dict(font=dict(family=FONT, size=12, color=MUTED)),
        gridcolor=LINE, gridwidth=1, linecolor=LINE, automargin=True,
    )
    return _merge(base, extra)


def layout(**overrides) -> dict:
    """Base layout: transparent backgrounds, Geist, token colours, quiet axes.

    Nested dicts in ``overrides`` are merged, so ``layout(margin={"t": 40})`` keeps
    the other margins.
    """
    base = dict(
        paper_bgcolor=TRANSPARENT,
        plot_bgcolor=TRANSPARENT,
        font=dict(family=FONT, size=13, color=FG),
        margin=dict(l=8, r=16, t=8, b=8, pad=4),
        xaxis=_axis(),
        yaxis=_axis(showgrid=True),
        showlegend=False,
        legend=dict(orientation="h", x=0, y=1.02, yanchor="bottom",
                    font=dict(color=MUTED, size=12), bgcolor=TRANSPARENT),
        hoverlabel=dict(bgcolor=PANEL, bordercolor=LINE,
                        font=dict(family=FONT, size=12, color=FG)),
        hovermode="closest",
        barcornerradius=4,
        dragmode=False,
    )
    return _merge(base, overrides)


def _month_start(month: str) -> pd.Timestamp:
    return pd.Period(month, "M").start_time


def _shock_shapes(shocks: Sequence[tuple[str, str]]) -> list[dict]:
    """Amber bands over each (first month, last month) shock period, behind the data."""
    return [
        dict(type="rect", name="shock", xref="x", yref="paper",
             x0=_month_start(a), x1=pd.Period(b, "M").end_time.normalize() + pd.Timedelta(days=1),
             y0=0, y1=1, fillcolor=ACCENT, opacity=_SHOCK_OPACITY,
             line=dict(width=0), layer="below")
        for a, b in shocks
    ]


def _shock_labels(shocks: Sequence[tuple[str, str]]) -> list[dict]:
    """Each shock's years, centred in its band at the bottom of the plot. They sit on the
    date axis, so Plotly hides a label whose band is outside the window."""
    return [
        dict(name="shock", text=shock_span(a, b), showarrow=False,
             x=s["x0"] + (s["x1"] - s["x0"]) / 2, xref="x", xanchor="center",
             y=0, yref="paper", yanchor="bottom",
             font=dict(family=FONT, size=11, color=MUTED))
        for (a, b), s in zip(shocks, _shock_shapes(shocks))
    ]


def _ref_shape(y: float) -> dict:
    """A thin full-width reference line at ``y`` (site.js gives shapes named "ref" the
    dim colour)."""
    return dict(type="line", name="ref", xref="paper", x0=0, x1=1, yref="y", y0=y, y1=y,
                line=dict(color=DIM, width=1, dash="dash"), layer="below")


def _dates(months) -> pd.Series:
    return pd.to_datetime(pd.Series(months).astype(str) + "-01").reset_index(drop=True)


# The price chart's period buttons: (key of the label in "chart.window", years or None).
PRICE_WINDOWS = (("y5", 5), ("y10", 10), ("all", None))


def _usd_axis() -> dict:
    """Tick prefix and/or suffix of a US-dollar axis: ``$4.00`` / ``4,00 $``."""
    marks = {"tickprefix": t("chart.usd_tickprefix"), "ticksuffix": t("chart.usd_ticksuffix")}
    return {k: v for k, v in marks.items() if v}


# --- percents ---------------------------------------------------------------------------
# Plotly's d3 formats (".0%") always put the % sign after the number. Where the active
# language does too (English: "31%", "+3.5%"), charts keep those formats; where it puts
# the sign first (Turkish: "%31", "−%3,5"), every percent a chart shows is formatted in
# Python (i18n.fmt_pct) and handed over as text: tick labels, bar labels and hover values.

def _d3_percents() -> bool:
    """True when Plotly's own percent formats write percents the active language's way."""
    return t("format.pct") == "{value}%" and t("format.pct_signed") == "{sign}{value}%"


def _pct_texts(values, dp: int, signed: bool = False) -> list[str | None]:
    """``values`` (fractions) as the active language's percents; a gap stays None."""
    return [None if v is None or pd.isna(v) else i18n.fmt_pct(float(v), dp, signed=signed)
            for v in values]


# Plotly's own tick spacing: about one tick per 40px of a y axis, here ~300px long.
_PCT_TICKS = 7.5


def _pct_axis(lo: float, hi: float, signed: bool = False) -> dict:
    """Percent ticks for a y axis showing fractions from ``lo`` to ``hi``: Plotly's
    tickformat where it fits the language, else ticks at round steps (1, 2 or 5 x 10^n)
    labelled in Python."""
    if _d3_percents() and not signed:  # Plotly would write "+0%" at the zero line
        return {"tickformat": ".0%"}
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return {}
    span = hi - lo or abs(hi) or 0.01
    mag = 10 ** math.floor(math.log10(span / _PCT_TICKS))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= span / _PCT_TICKS * (1 - 1e-9))
    dp = max(0, -math.floor(math.log10(step * 100) + 1e-9))  # 0.5% steps get one decimal
    first, last = math.floor(lo / step + 1e-9), math.ceil(hi / step - 1e-9)
    vals = [round(k * step, 10) + 0.0 for k in range(first, last + 1)]  # + 0.0: no -0.0
    return {"tickmode": "array", "tickvals": vals,
            "ticktext": _pct_texts(vals, dp, signed=signed)}


def _span(*series) -> tuple[float, float]:
    """The lowest and highest value over ``series``, ignoring gaps."""
    values = pd.concat([pd.Series(list(s), dtype=float) for s in series]).dropna()
    return (float(values.min()), float(values.max())) if len(values) else (math.nan, math.nan)


_Y_PAD = 0.05  # share of the visible span added above and below the line


def _y_range(values: pd.Series, log: bool) -> list[float] | None:
    """Padded [min, max] of ``values``; in log10 units for a log axis (Plotly's
    convention for log ranges). None when nothing is plottable."""
    v = values.dropna()
    if log:
        v = v[v > 0].map(math.log10)
    if v.empty:
        return None
    lo, hi = float(v.min()), float(v.max())
    if hi > lo:
        pad = (hi - lo) * _Y_PAD
    else:  # a flat window: give it some height
        pad = 0.05 if log else max(abs(hi) * _Y_PAD, 0.01)
    return [lo - pad, hi + pad]


def price_windows(x: pd.Series, usd: pd.Series, local: pd.Series):
    """For each of 5y, 10y and All: (button label, x range, USD y range, local log10 y range).

    Plotly's y autorange ignores the x range, so the y ranges are computed here from the
    points inside each window (ending at the last month)."""
    x = pd.to_datetime(pd.Series(x)).reset_index(drop=True)
    usd, local = pd.Series(usd).reset_index(drop=True), pd.Series(local).reset_index(drop=True)
    last, first = x.max(), x.min()
    out = []
    for key, years in PRICE_WINDOWS:
        start = first if years is None else max(first, last - pd.DateOffset(years=years))
        inside = (x >= start) & (x <= last)
        xr = [start.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")]
        out.append((t(f"chart.window.{key}"), xr, _y_range(usd[inside], log=False),
                    _y_range(local[inside], log=True)))
    return out


def price_history(
    prices: pd.DataFrame,
    shocks: Sequence[tuple[str, str]],
    local_col: str,
    local_label: str,
) -> go.Figure:
    """Monthly price line, USD shown and the local currency one click away, shock
    periods shaded amber and labelled with their years.

    ``prices`` needs ``month`` (YYYY-MM), ``usd_kg`` and ``local_col``; ``shocks`` is a
    list of (first month, last month) pairs. ``local_col``/``local_label`` come from the
    crop's ``local_currency`` in its ``crop.yml``.
    """
    usd_name = t("chart.usd")
    x = pd.to_datetime(prices["month"].astype(str) + "-01").reset_index(drop=True)
    usd = prices["usd_kg"].astype(float).reset_index(drop=True)
    loc = prices[local_col].astype(float).reset_index(drop=True)
    line = dict(color=FG, width=2)
    # USD on yaxis (linear), the local currency on yaxis2 (log, overlaying it). The
    # currency buttons only switch which trace and axis are visible, the period buttons
    # only set ranges, so the two menus never need to know each other's state.
    fig = go.Figure(
        [
            go.Scatter(x=x, y=usd, name=usd_name, meta="fg", mode="lines",
                       line=line, visible=True, yaxis="y",
                       hovertemplate=t("chart.price.usd_hover")),
            go.Scatter(x=x, y=loc, name=local_label, meta="fg", mode="lines",
                       line=line, visible=False, yaxis="y2",
                       hovertemplate=t("chart.price.local_hover", unit=local_label)),
        ]
    )
    windows = price_windows(x, usd, loc)
    _, all_x, all_usd, all_loc = windows[-1]
    shapes = _shock_shapes(shocks)
    button_style = dict(bgcolor=TRANSPARENT, bordercolor=LINE, borderwidth=1,
                        font=dict(family=FONT, size=12, color=MUTED))
    fig.update_layout(
        layout(
            height=360,
            margin=dict(t=48),
            # One hover box with the month as its title (the date shows once).
            hovermode="x unified",
            yaxis=dict(type="linear", **_usd_axis(), tickformat=".2f",
                       autorange=False, range=all_usd),
            # Log axis: a nominal local price can be flat for decades and then explode
            # with the currency's fall; on a log scale both stay readable.
            # Explicit ticks at 1, 2 and 5 x 10^n ("D2"): an overlaying axis would otherwise
            # sync its ticks to yaxis (values like 35.44), and D1 crowds short windows.
            yaxis2=_axis(showgrid=True, overlaying="y", side="left", type="log",
                         tickmode="linear", dtick="D2", tickformat=",~r",
                         ticksuffix=f" {local_label}",
                         autorange=False, range=all_loc, visible=False),
            xaxis=dict(type="date", hoverformat="%b %Y", autorange=False, range=all_x),
            updatemenus=[
                dict(
                    type="buttons", direction="right", showactive=True, active=0,
                    x=0, xanchor="left", y=1.02, yanchor="bottom", pad=dict(t=0, r=0, b=0, l=0),
                    buttons=[
                        dict(label=usd_name, method="update",
                             args=[{"visible": [True, False]},
                                   {"yaxis.visible": True, "yaxis2.visible": False}]),
                        dict(label=local_label, method="update",
                             args=[{"visible": [False, True]},
                                   {"yaxis.visible": False, "yaxis2.visible": True}]),
                    ],
                    **button_style,
                ),
                dict(
                    type="buttons", direction="right", showactive=True,
                    active=len(windows) - 1,
                    x=1, xanchor="right", y=1.02, yanchor="bottom", pad=dict(t=0, r=0, b=0, l=0),
                    buttons=[
                        dict(label=label, method="relayout",
                             args=[{"xaxis.range": xr, "yaxis.range": yr,
                                    "yaxis2.range": y2r}])
                        for label, xr, yr, y2r in windows
                    ],
                    **button_style,
                ),
            ],
            shapes=shapes,
            annotations=_shock_labels(shocks),
        )
    )
    return fig


def _line_mode(ys: Sequence) -> dict:
    """The mode of a line with gaps. A point with a gap on both sides has no line to be on, so it
    gets a dot; a line without such points stays a plain line."""
    known = [False, *(v is not None and not pd.isna(v) for v in ys), False]
    lone = [known[i] and not known[i - 1] and not known[i + 1] for i in range(1, len(known) - 1)]
    if not any(lone):
        return dict(mode="lines")
    return dict(mode="lines+markers", marker=dict(size=[5 if x else 0 for x in lone], color=FG, line=dict(width=0)))


def _price_decimals(values: pd.Series) -> int:
    """Three decimals where prices are below 1, as in ``page_helpers.fmt_price``."""
    v = values.dropna()
    return 3 if len(v) and float(v.median()) < 1 else 2


def _axis_decimals(*ranges: Sequence[float] | None) -> int:
    """The decimals of a price axis's ticks: two, or three where a shown range is so narrow that two
    would repeat a label. Hover texts keep the three decimals of a price below 1."""
    return 3 if any(r is not None and r[1] - r[0] < 0.07 for r in ranges) else 2


def _event_marks(events: Sequence) -> dict:
    """A dashed line at each event's start, with its label left of the line's top. The newest is
    the highest and each earlier one stops a step lower, so no line crosses a label.
    ``events`` are in date order."""
    line = dict(color=DIM, width=1, dash="dash")
    tops = [1 - 0.07 * (len(events) - 1 - i) for i in range(len(events))]
    return dict(
        shapes=[dict(type="line", name="ref", xref="x", x0=e.start, x1=e.start, yref="paper", y0=0, y1=top,
                     line=line, layer="below") for e, top in zip(events, tops)],
        annotations=[dict(name="shock", text=html.escape(e.label), showarrow=False, x=e.start, xref="x",
                          xanchor="right", y=top, yref="paper", yanchor="top",
                          font=dict(family=FONT, size=11, color=MUTED)) for e, top in zip(events, tops)],
    )


def price_lines(prices: pd.DataFrame, currencies: Sequence[str] = ("try", "usd", "eur"),
                world: pd.DataFrame | None = None, world_name: str = "", events: Sequence = (),
                name: str | None = None, farm: pd.DataFrame | None = None, farm_name: str = "") -> go.Figure:
    """Monthly price in each currency behind a button, beside the world price (dotted) and the farm
    price (dashed). ``name`` is the headline price's in the legend.

    ``prices`` needs ``month``, ``<currency>_kg`` and ``usd_try``; ``world`` has ``month``,
    ``usd_kg`` and ``eur_kg``. Months without a price are gaps in the line. Each currency has its
    own axis, so the period buttons can set every range at once (see ``price_history``)."""
    df = prices.copy()
    if world is not None:
        w = world.rename(columns={"usd_kg": "world_usd", "eur_kg": "world_eur"})[["month", "world_usd", "world_eur"]]
        df = df.merge(w, on="month", how="left")
        df["world_try"] = df["world_usd"] * df["usd_try"]
    if farm is not None:
        f = farm.rename(columns={f"{cur}_kg": f"farm_{cur}" for cur in currencies})
        df = df.merge(f[["month", *(f"farm_{cur}" for cur in currencies)]], on="month", how="left")
    x = _dates(df["month"])
    traces, axes, ranges = [], {}, {}
    per_currency = 1 + (world is not None) + (farm is not None)
    for i, cur in enumerate(currencies):
        n = "" if i == 0 else str(i + 1)
        columns = [(name or t("chart.price.turkey"), f"{cur}_kg", dict(color=FG, width=2), 1)]
        if world is not None:
            columns.append((world_name, f"world_{cur}", dict(color=FG, width=1.5, dash="dot"), 0.75))
        if farm is not None:
            columns.append((farm_name, f"farm_{cur}", dict(color=FG, width=1.5, dash="dash"), 0.6))
        dp = _price_decimals(df[f"{cur}_kg"])
        for label, col, line, opacity in columns:
            ys = [None if pd.isna(v) else float(v) for v in df[col]]
            traces.append(go.Scatter(
                x=x, y=ys, name=label, **_line_mode(ys), meta="fg",
                line=line, opacity=opacity, visible=i == 0, connectgaps=False, yaxis=f"y{n}",
                hovertemplate=f"{html.escape(label)} {t(f'chart.price.{cur}_value', value=f'%{{y:.{dp}f}}')}<extra></extra>"))
        marks = {"tickprefix": t(f"chart.price.{cur}_prefix"), "ticksuffix": t(f"chart.price.{cur}_suffix")}
        extra = {} if i == 0 else dict(overlaying="y", side="left", visible=False)
        # Lira prices are nominal: on a log scale the old ones stay readable.
        scale = dict(type="log", tickmode="linear", dtick="D2", tickformat=",~r") if cur == "try" else dict(type="linear")
        axes[f"yaxis{n}"] = _axis(showgrid=True, autorange=False, **scale, **extra,
                                  **{k: v for k, v in marks.items() if v})
        shown = pd.concat([df[c] for _, c, _, _ in columns])
        ranges[f"yaxis{n}.range"] = (pd.concat([x] * len(columns)), shown.astype(float), cur == "try")

    last, first = x.max(), x.min()
    windows = []
    for key, years in PRICE_WINDOWS:
        start = first if years is None else max(first, last - pd.DateOffset(years=years))
        setting = {"xaxis.range": [start.strftime("%Y-%m-%d"), last.strftime("%Y-%m-%d")]}
        for axis, (xs, values, log) in ranges.items():
            setting[axis] = _y_range(values[(xs >= start).to_numpy()], log=log)
        windows.append((t(f"chart.window.{key}"), setting))
    everything = windows[-1][1]
    for axis in axes:
        axes[axis]["range"] = everything[f"{axis}.range"]
        if axes[axis]["type"] == "linear":
            axes[axis]["tickformat"] = f".{_axis_decimals(*(setting[f'{axis}.range'] for _, setting in windows))}f"

    style = dict(bgcolor=TRANSPARENT, bordercolor=LINE, borderwidth=1, font=dict(family=FONT, size=12, color=MUTED))
    menu = dict(type="buttons", direction="right", showactive=True, y=1.02, yanchor="bottom",
                pad=dict(t=0, r=0, b=0, l=0), **style)
    currency_buttons = [
        dict(label=t(f"chart.price.{cur}_button"), method="update",
             args=[{"visible": [j // per_currency == i for j in range(len(traces))]},
                   {f"{axis}.visible": k == i for k, axis in enumerate(axes)}])
        for i, cur in enumerate(currencies)]
    fig = go.Figure(traces)
    fig.update_layout(layout(
        height=360 + (24 if per_currency > 1 else 0), margin=dict(t=48), hovermode="x unified",
        showlegend=per_currency > 1, legend=dict(y=-0.1, yanchor="top"),  # the buttons are above the plot
        xaxis=dict(type="date", hoverformat="%b %Y", autorange=False, range=everything["xaxis.range"]),
        updatemenus=[
            dict(**menu, active=0, x=0, xanchor="left", buttons=currency_buttons),
            dict(**menu, active=len(windows) - 1, x=1, xanchor="right",
                 buttons=[dict(label=label, method="relayout", args=[setting]) for label, setting in windows]),
        ],
        **axes, **_event_marks(events),
    ))
    return fig


def premium_line(premium: pd.DataFrame, events: Sequence = ()) -> go.Figure:
    """The Turkish price as a multiple of the world price, with a line at 1 (the same price).
    Months missing from the table stay gaps."""
    s = pd.Series(premium["ratio"].to_numpy(dtype=float), index=pd.PeriodIndex(premium["month"].astype(str), freq="M"))
    s = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"))
    fig = go.Figure(go.Scatter(
        x=pd.Series(s.index.to_timestamp()), y=[None if pd.isna(v) else float(v) for v in s], **_line_mode(s), meta="fg",
        line=dict(color=FG, width=1.5), connectgaps=False,
        hovertemplate=t("chart.premium_hover", value="%{y:.2f}")))
    marks = _event_marks(events)
    fig.update_layout(layout(
        height=300, hovermode="x unified", xaxis=dict(type="date", hoverformat="%b %Y"),
        yaxis=dict(tickformat=".1f", ticksuffix="×"),
        shapes=[_ref_shape(1), *marks["shapes"]], annotations=marks["annotations"]))
    return fig


def price_range_fig(rng: pd.DataFrame) -> go.Figure:
    """Fan of where the price could be: 5-95% and 10-90% bands from today's value.

    ``rng`` is ``price_range.csv``: one row per horizon with ``target_month``,
    ``q05 q10 q50 q90 q95`` and the same ``from_month``/``from_usd`` on every row.
    """
    rng = rng.sort_values("horizon")
    start, today = str(rng["from_month"].iloc[0]), float(rng["from_usd"].iloc[0])
    x = [start, *rng["target_month"].astype(str)]

    def col(name: str) -> list[float]:
        return [today, *rng[name].astype(float)]

    # One tooltip, on the middle line: the middle and both ranges. At "Today" every
    # quantile is the same price, so only that price shows.
    quantiles = [list(q) for q in zip(*(col(c) for c in ("q10", "q90", "q05", "q95")))]
    band = dict(mode="lines", line=dict(width=0), hoverinfo="skip", showlegend=False)
    fig = go.Figure(
        [
            go.Scatter(x=x, y=col("q05"), **band, meta="accent-fill"),
            go.Scatter(x=x, y=col("q95"), **band, fill="tonexty", fillcolor=ACCENT_SOFTER,
                       meta="accent-fill", name=t("chart.range.range90")),
            go.Scatter(x=x, y=col("q10"), **band, meta="accent-fill"),
            go.Scatter(x=x, y=col("q90"), **band, fill="tonexty", fillcolor=ACCENT_SOFT,
                       meta="accent-fill", name=t("chart.range.range80")),
            go.Scatter(x=x, y=col("q50"), mode="lines", name=t("chart.range.middle"),
                       line=dict(color=FG, width=2), meta="fg", customdata=quantiles,
                       hovertemplate=[t("chart.range.today_hover"),
                                      *[t("chart.range.middle_hover")] * len(rng)]),
            go.Scatter(x=x, y=[today] * len(x), mode="lines", name=t("chart.range.todays_price"),
                       line=dict(color=ACCENT, width=1, dash="dash"), meta="accent",
                       hoverinfo="skip"),
            go.Scatter(x=[start], y=[today], mode="markers", name=t("chart.range.today"),
                       marker=dict(color=ACCENT, size=10, line=dict(width=2, color=PANEL)),
                       meta="accent", hoverinfo="skip"),
        ]
    )
    fig.update_layout(
        layout(
            height=300,
            hovermode="x",
            xaxis=dict(type="category", tickvals=x,
                       ticktext=[t("chart.range.today"),
                                 *[t("chart.range.tick", n=h) for h in rng["horizon"]]]),
            yaxis=dict(**_usd_axis(), tickformat=".2f"),
        )
    )
    return fig


def _tiny(shares: pd.Series) -> pd.Series:
    """Shares above zero that would round to 0%."""
    return (shares > 0) & (shares < 0.005)


def _share_texts(shares: pd.Series) -> list[str | None]:
    """Whole percents, with "<1%" for a share that would round to zero."""
    return ["<" + i18n.fmt_pct(0.01) if tiny else text for tiny, text in zip(_tiny(shares), _pct_texts(shares, 0))]


def bar_top(top: pd.DataFrame, flow: str = "export") -> go.Figure:
    """Horizontal bars of export (or import) share by partner, largest at the top and the
    "Other" bucket always last.

    ``top`` is ``exports_top.csv``: ``partner, net_kg, share`` (of net_kg) and the value,
    ``fob_usd`` or ``usd``.
    """
    # Plotly draws the first category at the bottom: "Other" first, then smallest to largest.
    is_other = top["partner"] == OTHER_PARTNER
    top = pd.concat([top[is_other], top[~is_other].sort_values("share", ascending=True)])
    names = [partner_label(p) for p in top["partner"].astype(str)]
    tonnes = top["net_kg"] / 1000
    musd = top["fob_usd" if "fob_usd" in top else "usd"] / 1e6
    if _d3_percents():
        label = (dict(text=_share_texts(top["share"]), texttemplate="%{text}") if _tiny(top["share"]).any()
                 else dict(text=top["share"], texttemplate="%{x:.0%}"))
        custom, share = list(zip(tonnes, musd)), "%{x:.1%}"
    else:
        label = dict(text=_share_texts(top["share"]), texttemplate="%{text}")
        custom = list(zip(tonnes, musd, _pct_texts(top["share"], 1)))
        share = "%{customdata[2]}"
    fig = go.Figure(
        go.Bar(
            x=top["share"], y=names, orientation="h", meta="fg",
            marker=dict(color=FG, opacity=0.8, line=dict(width=0)),
            **label, textposition="outside",
            textfont=dict(family=MONO, size=11, color=MUTED), cliponaxis=False,
            customdata=custom,
            hovertemplate=t(f"chart.{flow}s.hover", share=share),
        )
    )
    fig.update_layout(
        layout(
            height=max(160, 32 * len(top) + 16),
            bargap=0.35,
            xaxis=dict(visible=False, range=[0, float(top["share"].max()) * 1.18]),
            yaxis=dict(showgrid=False, tickfont=dict(family=FONT, size=12, color=MUTED)),
        )
    )
    return fig


# --- Analyses pages ---------------------------------------------------------------------

def season_profile(profile: pd.DataFrame) -> go.Figure:
    """Average change from the season's mean by month (bars), with a thin whisker over the
    middle half of seasons. ``profile`` is ``page_helpers.seasonal_profile``'s output."""
    labels = [i18n.month_name(int(m), short=True) for m in profile["month"]]
    wx, wy = [], []
    for lab, lo, hi in zip(labels, profile["q25"], profile["q75"]):
        wx += [lab, lab, None]
        wy += [float(lo), float(hi), None]
    custom = [profile["label"], profile["q25"], profile["q75"]]
    if _d3_percents():
        pcts = dict(mean="%{y:+.1%}", low="%{customdata[1]:+.1%}", high="%{customdata[2]:+.1%}")
    else:
        custom += [_pct_texts(profile[c], 1, signed=True) for c in ("mean", "q25", "q75")]
        pcts = dict(mean="%{customdata[3]}", low="%{customdata[4]}", high="%{customdata[5]}")
    fig = go.Figure([
        go.Bar(x=labels, y=[float(v) for v in profile["mean"]], name=t("chart.season.average_month"),
               meta="fg", marker=dict(color=FG, opacity=0.8, line=dict(width=0)),
               customdata=list(zip(*custom)),
               hovertemplate=t("chart.season.hover", **pcts)),
        go.Scatter(x=wx, y=wy, mode="lines", name=t("chart.season.middle_half"), meta="fg",
                   line=dict(color=FG, width=1.5), opacity=0.45, hoverinfo="skip"),
    ])
    fig.update_layout(layout(
        height=320, showlegend=True, bargap=0.45, margin=dict(t=40),
        xaxis=dict(type="category"),
        # the bars start at 0
        yaxis=dict(**_pct_axis(*_span([0], profile["mean"], profile["q25"], profile["q75"]),
                               signed=True), showgrid=True),
    ))
    return fig


def _spread(values: Sequence[float], gap: float) -> list[float]:
    """The values moved up just enough to stand at least ``gap`` apart, in the same order."""
    out, floor = [0.0] * len(values), -math.inf
    for i in sorted(range(len(values)), key=lambda i: values[i]):
        out[i] = floor = max(float(values[i]), floor + gap)
    return out


def _wrapped(name: str) -> str:
    """A long name ("United Arab Emirates") on two lines, broken at the space nearest its middle."""
    spaces = [i for i, c in enumerate(name) if c == " "]
    if len(name) <= 14 or not spaces:
        return html.escape(name)
    at = min(spaces, key=lambda i: abs(i - len(name) / 2))
    return f"{html.escape(name[:at])} <br>{html.escape(name[at + 1:])}"  # the space is for readers of the text alone


# The lines of ``share_lines`` after the highlighted one: (role, colour, dash).
_SHARE_STYLES = (("fg", FG, None), ("series-3", SERIES_3, None), ("series-4", SERIES_4, None), ("fg", FG, "dot"),
                 ("series-3", SERIES_3, "dot"), ("series-4", SERIES_4, "dot"))


def share_lines(shares: pd.DataFrame, highlight: str | None = None, spread_labels: bool = False) -> go.Figure:
    """One line per column (a partner's share by year), labelled at its last point in the line's colour;
    ``highlight`` is drawn in amber. ``spread_labels`` moves labels that would overlap apart."""
    x = [int(y) if str(y).isdigit() else str(y) for y in shares.index]  # years, or quarters
    d3 = _d3_percents()
    styles = itertools.cycle(_SHARE_STYLES)
    traces, labels = [], []
    ends = [float(shares[c].iloc[-1]) for c in shares.columns]
    names = [i18n.country_name(str(c)) for c in shares.columns]
    if spread_labels:
        lines = 2 if any("<br>" in _wrapped(n) for n in names) else 1
        ends = _spread(ends, 0.06 * lines * float(shares.max().max()))
    for col, name, end in zip(shares.columns, names, ends):
        role, color, dash = ("accent", ACCENT, None) if col == highlight else next(styles)
        pct = {} if d3 else {"customdata": _pct_texts(shares[col], 0)}
        traces.append(go.Scatter(
            x=x, y=[float(v) for v in shares[col]], name=name, meta=role,
            line=dict(color=color, width=2 if col == highlight else 1.5, dash=dash),
            hovertemplate=f"{html.escape(name)} {'%{y:.0%}' if d3 else '%{customdata}'}<extra></extra>", **pct))
        # A year on its own between two gaps gets a dot.
        traces[-1].update(_line_mode(shares[col].tolist()))
        if traces[-1].marker.size is not None:
            traces[-1].marker.color = color
        labels.append(dict(name=f"label-{role}", x=x[-1], y=end, text=_wrapped(name), showarrow=False, align="left",
                           xanchor="left", xshift=6, font=dict(family=FONT, size=12, color=color)))
    fig = go.Figure(traces)
    # Without a range of its own the axis runs on for decades to make room for the labels.
    span = [x[0], x[-1]] if isinstance(x[0], int) else [0, len(x) - 1]
    fig.update_layout(layout(
        height=340, hovermode="x unified", margin=dict(r=96), annotations=labels,
        xaxis=dict(tickformat="d", range=span, autorange=False),
        yaxis=dict(**_pct_axis(*_span([0], *(shares[c] for c in shares.columns))),
                   rangemode="tozero"),
    ))
    return fig


def compare_lines(x, a, b, a_name: str, b_name: str = "", *, prefix: str | None = None,
                  suffix: str | None = None,
                  shocks: Sequence[tuple[str, str]] = ()) -> go.Figure:
    """Two monthly series on one axis: ``a`` solid, ``b`` dotted and fainter (None: only ``a``).
    Gaps (NaN) stay gaps. ``x`` is YYYY-MM months; ``shocks`` are shaded amber. The values are USD per
    kg unless ``prefix`` / ``suffix`` give another unit."""
    xs = _dates(x)
    usd = prefix is None and suffix is None
    axis = _usd_axis() if usd else {"tickprefix": prefix or ""}

    def hover(name: str) -> str:
        if usd:
            return t("chart.compare_hover", name=html.escape(name))
        return f"{html.escape(name)} {prefix or ''}%{{y:,.2f}}{suffix or ''}<extra></extra>"

    fig = go.Figure([
        go.Scatter(x=xs, y=list(a), name=a_name, mode="lines", meta="fg",
                   line=dict(color=FG, width=2), connectgaps=False, hovertemplate=hover(a_name)),
        *([] if b is None else [
            go.Scatter(x=xs, y=list(b), name=b_name, mode="lines", meta="fg", opacity=0.75,
                       line=dict(color=FG, width=1.5, dash="dot"), connectgaps=False,
                       hovertemplate=hover(b_name))]),
    ])
    fig.update_layout(layout(
        height=340, showlegend=True, hovermode="x unified", margin=dict(t=40),
        xaxis=dict(type="date", hoverformat="%b %Y"),
        yaxis=dict(**axis, tickformat=".2f"),
        shapes=_shock_shapes(shocks),
    ))
    return fig


def gap_line(x, gap, median: float, events: Sequence = ()) -> go.Figure:
    """A monthly percent gap as a line, with a zero line and its median dashed in amber.
    Months missing from ``x`` stay gaps in the line."""
    s = pd.Series(list(gap), index=pd.PeriodIndex(pd.Series(x).astype(str), freq="M"), dtype=float)
    s = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"))
    xs = pd.Series(s.index.to_timestamp())
    ys = [None if pd.isna(v) else float(v) for v in s]
    label = t("chart.median", value=i18n.fmt_pct(median, 1, signed=True))
    hover = (dict(hovertemplate="%{y:+.1%}<extra></extra>") if _d3_percents() else
             dict(customdata=_pct_texts(ys, 1, signed=True),
                  hovertemplate="%{customdata}<extra></extra>"))
    fig = go.Figure([
        go.Scatter(x=xs, y=ys, name=t("chart.gap"), **_line_mode(ys), meta="fg",
                   line=dict(color=FG, width=1.5), connectgaps=False, **hover),
        go.Scatter(x=[xs.min(), xs.max()], y=[median, median], name=label, mode="lines",
                   meta="accent", line=dict(color=ACCENT, width=1.5, dash="dash"),
                   hoverinfo="skip"),
    ])
    fig.update_layout(layout(
        height=280, showlegend=True, hovermode="x unified", margin=dict(t=40),
        xaxis=dict(type="date", hoverformat="%b %Y"),
        yaxis=_pct_axis(*_span([0, median], ys), signed=True),  # with the zero line
        shapes=[_ref_shape(0), *_event_marks(events)["shapes"]],
        annotations=_event_marks(events)["annotations"],
    ))
    return fig


def yearly_lines(df: pd.DataFrame, columns: dict[str, str], usd: bool = False) -> go.Figure:
    """One line per column by year, in tonnes (or USD per kg). ``columns`` maps a column to its
    name; the second and later lines are dotted. Missing years are gaps."""
    d = df.set_index("year")[list(columns)].astype(float)
    d = d.reindex(range(int(d.index.min()), int(d.index.max()) + 1))
    value = (lambda n: t("chart.compare_hover", name=n)) if usd else (
        lambda n: f"{n} %{{y:,.0f}} {t('unit.tonnes')}<extra></extra>")
    fig = go.Figure([go.Scatter(
        x=list(d.index), y=[None if pd.isna(v) else float(v) for v in d[col]], name=name, **_line_mode(d[col]), meta="fg",
        connectgaps=False, line=dict(color=FG, width=2 if i == 0 else 1.5, dash=None if i == 0 else "dot"),
        hovertemplate=value(html.escape(name))) for i, (col, name) in enumerate(columns.items())])
    axis = dict(**_usd_axis(), tickformat=".2f") if usd else dict(
        tickformat=t("chart.tonnes_tickformat"), ticksuffix=" " + t("unit.tonnes"), rangemode="tozero")
    fig.update_layout(layout(height=320, showlegend=True, hovermode="x unified", margin=dict(t=40),
                             xaxis=dict(tickformat="d"), yaxis=axis))
    return fig


def monthly_bars(x, tonnes, events: Sequence = ()) -> go.Figure:
    """Tonnes per month as bars, with event dates marked."""
    fig = go.Figure(go.Bar(x=_dates(x), y=[None if pd.isna(v) else float(v) for v in tonnes], meta="fg",
                           marker=dict(color=FG, opacity=0.7, line=dict(width=0)),
                           hovertemplate=f"%{{x|%b %Y}}<br>%{{y:,.0f}} {t('unit.tonnes')}<extra></extra>"))
    marks = _event_marks(events)
    yaxis = dict(tickformat=t("chart.tonnes_tickformat"), ticksuffix=" " + t("unit.tonnes"))
    if events and pd.Series(tonnes).max() > 0:  # room above the bars for the labels
        lowest = min(a["y"] for a in marks["annotations"])
        yaxis["range"] = [0, float(pd.Series(tonnes).max()) / (lowest - 0.08)]
    fig.update_layout(layout(height=300, bargap=0.2, xaxis=dict(type="date"), yaxis=yaxis, **marks))
    return fig


def _season_bars(seasons: pd.DataFrame, col: str, hover: Callable[[list[float]], dict]) -> list[go.Bar]:
    """One bar a season, the unusual ones in amber; a season that is not in the table has none."""
    odd = seasons["flag"].isin(["low", "high"])
    return [go.Bar(x=[int(v) for v in d["year"]], y=[float(v) for v in d[col]], name=name, meta=meta,
                   marker=dict(color=color, opacity=opacity, line=dict(width=0)), **hover(list(d[col])))
            for d, name, meta, color, opacity in (
                (seasons[~odd], t("core.season_outlook.season"), "fg", FG, 0.55),
                (seasons[odd], t("core.season_outlook.unusual"), "accent", ACCENT, 1)) if len(d)]


def season_totals(seasons: pd.DataFrame) -> go.Figure:
    """Tonnes exported in each season (bars) and the average of the five seasons before (dotted)."""
    tonnes = lambda _: dict(hovertemplate=f"%{{y:,.0f}} {t('unit.tonnes')}")  # noqa: E731
    known = seasons.dropna(subset=["average_t"])
    fig = go.Figure(_season_bars(seasons, "export_t", tonnes))
    fig.add_trace(go.Scatter(x=[int(v) for v in known["year"]], y=[float(v) for v in known["average_t"]], mode="lines",
                             name=t("core.season_outlook.average"), meta="fg", line=dict(color=FG, width=1.5, dash="dot"),
                             **tonnes(None)))
    fig.update_layout(layout(height=340, showlegend=True, barmode="overlay", bargap=0.25, hovermode="x unified",
                             margin=dict(t=40), xaxis=dict(tickformat="d"),
                             yaxis=dict(tickformat=t("chart.tonnes_tickformat"), ticksuffix=" " + t("unit.tonnes"))))
    return fig


def season_changes(seasons: pd.DataFrame) -> go.Figure:
    """How far each season was from the average of the five before it."""
    d = seasons.dropna(subset=["change"])
    fig = go.Figure(_season_bars(d, "change", _pct_hover))
    fig.update_layout(layout(height=300, showlegend=True, barmode="overlay", bargap=0.25, hovermode="x unified",
                             margin=dict(t=40), xaxis=dict(tickformat="d"), yaxis=_pct_axis(*_span([0], d["change"]))))
    return fig


_SPOTS = {"top center": (0, -1), "top left": (-1, -1), "top right": (1, -1), "bottom center": (0, 1),
          "bottom left": (-1, 1), "bottom right": (1, 1), "middle left": (-1, 0), "middle right": (1, 0)}


def _label_spots(xs, ys, marked, labels) -> list[str]:
    """Where to write each marked dot's label so that it covers no other dot, on a phone and on a wide
    screen: the first free side, else the one with the most room."""
    x, y = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    unit = lambda v: (v - v.min()) / ((v.max() - v.min()) or 1)  # noqa: E731
    u, v = unit(x), 1 - unit(y)

    def room(i: int, side: tuple[int, int], width: int, height: int = 220) -> float:
        """Pixels between the label and the nearest dot or edge; negative when it covers one."""
        half, tall = len(labels[i]) * 3.5, 7
        cx = u[i] * width + side[0] * (half + (0 if side[1] else 9))
        cy = v[i] * height + side[1] * (tall + 7)
        dots = np.hypot(np.clip(np.abs(u * width - cx) - half, 0, None), np.clip(np.abs(v * height - cy) - tall, 0, None)) - 6
        return min([dots[j] for j in range(len(u)) if j != i] + [cx - half + 12, width - cx - half + 12])

    spots = []
    for i in np.flatnonzero(marked):
        rooms = {name: min(room(i, side, width) for width in (260, 900)) for name, side in _SPOTS.items()}
        spots.append(next((name for name, r in rooms.items() if r >= 0), max(rooms, key=rooms.get)))
    return spots


def change_scatter(df: pd.DataFrame, x: str, y: str, highlight: Sequence[int] = (), *, x_title: str, y_title: str,
                   x_pct: bool = False, x_suffix: str = "") -> go.Figure:
    """A yearly change (a share, shown as a percent) against ``x``; ``highlight`` years are amber."""
    d = df.dropna(subset=[x, y])
    marked = d["year"].isin(list(highlight))
    spots = _label_spots(d[x], d[y], marked, [str(int(v)) for v in d["year"]]) if marked.any() else None

    def text(row) -> str:
        first = i18n.fmt_pct(row[x], 0, signed=True) if x_pct else f"{i18n.fmt_tonnes(row[x])}{x_suffix}"
        return (f"{int(row['year'])}<br>{html.escape(x_title)}: {first}<br>"
                f"{html.escape(y_title)}: {i18n.fmt_pct(row[y], 0, signed=True)}")

    def trace(part: pd.DataFrame, hl: bool) -> go.Scatter:
        return go.Scatter(
            x=[float(v) for v in part[x]], y=[float(v) for v in part[y]], text=[str(int(v)) for v in part["year"]],
            customdata=[text(row) for _, row in part.iterrows()], hovertemplate="%{customdata}<extra></extra>",
            mode="markers+text" if hl else "markers", textposition=spots if hl else None, meta="accent" if hl else "fg",
            name=t("chart.highlighted" if hl else "chart.other_years"),
            textfont=dict(family=MONO, size=11, color=MUTED),
            marker=dict(color=ACCENT, size=11, line=dict(width=2, color=PANEL)) if hl
            else dict(color=FG, size=8, opacity=0.7))

    fig = go.Figure([trace(d[~marked], False), trace(d[marked], True)])
    lo, hi = _span([0], d[y])
    pad = 0.12 * (hi - lo)
    yaxis = _pct_axis(lo - pad, hi + pad, signed=True)
    xaxis = _pct_axis(*_span([0], d[x]), signed=True) if x_pct else dict(ticksuffix=x_suffix)
    fig.update_layout(layout(height=340, xaxis=dict(**xaxis, title=dict(text=x_title), showgrid=False),
                             yaxis=dict(**yaxis, title=dict(text=y_title)), shapes=[_ref_shape(0)]))
    return fig


def harvest_vs_price(changes: pd.DataFrame, value: str = "") -> go.Figure:
    """``page_helpers.yearly_changes`` as dots, the latest year amber. ``value`` names an export or
    import value, which is no price."""
    y_title = t("chart.crop.value_change", value=value) if value else t("chart.crop.price_change")
    return change_scatter(changes, "harvest", "price", highlight=[changes["year"].max()],
                          x_title=t("chart.crop.harvest_change"), y_title=y_title, x_pct=True)


def labeled_scatter(df: pd.DataFrame, x: str, y: str, label: str, highlight: Sequence = (),
                    *, x_title: str = "", y_title: str = "", x_hover: str = ",.1f",
                    y_hover: str = ",.0f", y_suffix: str = "") -> go.Figure:
    """Points of ``y`` against ``x``; rows whose ``label`` is in ``highlight`` are amber and
    labelled. Rows missing either value are left out. The y ticks use the tonne-axis
    format ("chart.tonnes_tickformat"): the pages plot crop sizes there."""
    d = df.dropna(subset=[x, y])
    is_hl = d[label].isin(list(highlight))
    hover = (f"%{{text}}<br>{html.escape(x_title)} %{{x:{x_hover}}}<br>"
             f"{html.escape(y_title)} %{{y:{y_hover}}}{html.escape(y_suffix)}<extra></extra>")

    def trace(part: pd.DataFrame, hl: bool) -> go.Scatter:
        return go.Scatter(
            x=list(part[x]), y=list(part[y]), text=[str(v) for v in part[label]],
            mode="markers+text" if hl else "markers", meta="accent" if hl else "fg",
            name=t("chart.highlighted" if hl else "chart.other_years"), textposition="top center",
            textfont=dict(family=MONO, size=11, color=MUTED),
            marker=(dict(color=ACCENT, size=11, line=dict(width=2, color=PANEL)) if hl
                    else dict(color=FG, size=8, opacity=0.7)),
            hovertemplate=hover,
        )

    fig = go.Figure([trace(d[~is_hl], False), trace(d[is_hl], True)])
    fig.update_layout(layout(
        height=320,
        xaxis=dict(title=dict(text=x_title), showgrid=False),
        yaxis=dict(title=dict(text=y_title), tickformat=t("chart.tonnes_tickformat"),
                   ticksuffix=y_suffix),
    ))
    return fig


def forecast_vs_actual(f: pd.DataFrame, other_name: str,
                       shocks: Sequence[tuple[str, str]] = ()) -> go.Figure:
    """The actual price, naive's forecast (amber) and one challenger's (dotted), by target
    month. ``f`` is ``forecast_3m.csv``: ``target_month, actual, naive, best_other``."""
    xs = _dates(f["target_month"])
    naive = method_name("naive")

    def line(col: str, name: str, meta: str, **style) -> go.Scatter:
        return go.Scatter(x=xs, y=[float(v) for v in f[col]], name=name, mode="lines",
                          meta=meta, hovertemplate=t("chart.usd_hover", name=html.escape(name)),
                          **style)

    fig = go.Figure([
        line("actual", t("chart.actual"), "fg", line=dict(color=FG, width=2)),
        line("naive", naive, "accent", line=dict(color=ACCENT, width=1.5)),
        line("best_other", other_name, "fg", opacity=0.6,
             line=dict(color=FG, width=1.5, dash="dot")),
    ])
    fig.update_layout(layout(
        height=360, showlegend=True, hovermode="x unified", margin=dict(t=40),
        xaxis=dict(type="date", hoverformat="%b %Y"),
        yaxis=dict(**_usd_axis(), tickformat=".2f"),
        shapes=_shock_shapes(shocks),
    ))
    return fig


def range_band(band: pd.DataFrame) -> go.Figure:
    """A backtest's 80% range (q10..q90, amber band) against the actual price, with the
    months that fell outside it marked. ``band`` is ``range_band_3m.csv``."""
    xs = _dates(band["target_month"])
    actual = band["actual"].astype(float).reset_index(drop=True)
    lo = band["q10"].astype(float).reset_index(drop=True)
    hi = band["q90"].astype(float).reset_index(drop=True)
    out = (actual < lo) | (actual > hi)
    fig = go.Figure([
        go.Scatter(x=xs, y=list(lo), mode="lines", line=dict(width=0), meta="accent-fill",
                   showlegend=False, hoverinfo="skip", name=t("chart.band.low")),
        go.Scatter(x=xs, y=list(hi), mode="lines", line=dict(width=0), meta="accent-fill",
                   fill="tonexty", fillcolor=ACCENT_SOFT, name=t("chart.band.range"),
                   customdata=list(lo),
                   hovertemplate=t("chart.band.range_hover")),
        go.Scatter(x=xs, y=list(actual), mode="lines", name=t("chart.actual"), meta="fg",
                   line=dict(color=FG, width=1.5), hovertemplate=t("chart.band.actual_hover")),
        go.Scatter(x=list(xs[out]), y=list(actual[out]), mode="markers",
                   name=t("chart.band.outside"), meta="accent",
                   marker=dict(color=ACCENT, size=6), hoverinfo="skip"),
    ])
    fig.update_layout(layout(
        height=340, showlegend=True, hovermode="x unified", margin=dict(t=40),
        xaxis=dict(type="date", hoverformat="%b %Y"),
        yaxis=dict(**_usd_axis(), tickformat=".2f"),
    ))
    return fig


def _pct_hover(values: Sequence) -> dict:
    """The hover text of a line of shares, in the active language's percents."""
    if _d3_percents():
        return dict(hovertemplate="%{y:.0%}")
    return dict(customdata=_pct_texts(values, 0), hovertemplate="%{customdata}")


def normal_band(x, actual, low, high, expected=None, flagged=None, *, share: bool = False,
                yearly: bool = False) -> go.Figure:
    """Real figures against the range to expect (amber band), the expected line dotted and the
    ``flagged`` rows marked. Tonnes, or shares of change with ``share``; ``x`` is months, or years
    with ``yearly``. Missing figures stay gaps."""
    clean = lambda values: [None if pd.isna(v) else float(v) for v in values]  # noqa: E731
    xs = list(x) if yearly else _dates(x)
    y, lo, hi = clean(actual), clean(low), clean(high)
    hover = lambda v: _pct_hover(v) if share else dict(hovertemplate=f"%{{y:,.0f}} {t('unit.tonnes')}")  # noqa: E731
    # Plotly fills straight across a gap, so each stretch with a range is a band of its own.
    known = [i for i in range(len(y)) if lo[i] is not None and hi[i] is not None]
    fig = go.Figure()
    for n, (_, run) in enumerate(itertools.groupby(known, key=lambda i, count=itertools.count(): i - next(count))):
        run = list(run)
        band = dict(x=[list(xs)[i] for i in run], mode="lines", line=dict(width=0), meta="accent-fill", hoverinfo="skip")
        fig.add_trace(go.Scatter(y=[lo[i] for i in run], showlegend=False, name=t("chart.band.low"), **band))
        fig.add_trace(go.Scatter(y=[hi[i] for i in run], fill="tonexty", fillcolor=ACCENT_SOFT, showlegend=n == 0,
                                 legendgroup="band", name=t("core.outlook.range"), **band))
    if expected is not None:
        fig.add_trace(go.Scatter(x=xs, y=clean(expected), mode="lines", name=t("core.outlook.expected"), meta="accent",
                                 line=dict(color=ACCENT, width=1.5, dash="dot"), **hover(clean(expected))))
    fig.add_trace(go.Scatter(x=xs, y=y, name=t("core.outlook.actual"), meta="fg", line=dict(color=FG, width=1.5),
                             **hover(y), **_line_mode(y)))
    if flagged is not None and any(flagged):
        marked = [i for i, f in enumerate(flagged) if f]
        fig.add_trace(go.Scatter(x=[list(xs)[i] for i in marked], y=[y[i] for i in marked], mode="markers",
                                 name=t("core.outlook.unusual"), meta="accent", marker=dict(color=ACCENT, size=6),
                                 hoverinfo="skip"))
    axis = (_pct_axis(*_span(y, lo, hi)) if share else
            dict(tickformat=t("chart.tonnes_tickformat"), ticksuffix=" " + t("unit.tonnes"), rangemode="tozero"))
    fig.update_layout(layout(height=340, showlegend=True, hovermode="x unified", margin=dict(t=40), yaxis=axis,
                             xaxis=dict(tickformat="d") if yearly else dict(type="date", hoverformat="%b %Y")))
    return fig


def error_lines(test: pd.DataFrame) -> go.Figure:
    """The typical miss by months ahead: the outlook's, and that of repeating last year (dotted)."""
    ours, last_year = ([float(v) for v in np.expm1(test[c])] for c in ("error", "last_year_error"))
    fig = go.Figure([
        go.Scatter(x=list(test["horizon"]), y=last_year, mode="lines", name=t("core.outlook.last_year"),
                   meta="fg", line=dict(color=FG, width=1.5, dash="dot"), **_pct_hover(last_year)),
        go.Scatter(x=list(test["horizon"]), y=ours, mode="lines", name=t("core.outlook.ours"),
                   meta="accent", line=dict(color=ACCENT, width=2), **_pct_hover(ours)),
    ])
    fig.update_layout(layout(height=300, showlegend=True, hovermode="x unified", margin=dict(t=40),
                             xaxis=dict(dtick=1, title=dict(text=t("core.outlook.months_ahead"))),
                             yaxis=dict(**_pct_axis(*_span([0], ours, last_year)), rangemode="tozero")))
    return fig


def ratio_bars(wide: pd.DataFrame, highlight: str | None = None) -> go.Figure:
    """Grouped bars of error ratios by horizon (index, months), one bar per column, with a
    dashed line at 1 (naive). ``highlight`` is amber."""
    x = [t("unit.mo", n=int(h)) for h in wide.index]
    bars = []
    for col in wide.columns:
        hl = col == highlight
        bars.append(go.Bar(
            x=x, y=[float(v) for v in wide[col]], name=str(col),
            meta="accent" if hl else "fg",
            marker=dict(color=ACCENT if hl else FG, opacity=1 if hl else 0.55, line=dict(width=0)),
            texttemplate="%{y:.2f}", textposition="outside", cliponaxis=False,
            textfont=dict(family=MONO, size=11, color=MUTED),
            hovertemplate=f"{html.escape(str(col))} %{{y:.2f}}<extra></extra>",
        ))
    top = max(1.0, float(wide.max().max()))
    fig = go.Figure(bars)
    fig.update_layout(layout(
        height=300, showlegend=True, barmode="group", bargap=0.3, margin=dict(t=40),
        xaxis=dict(type="category"),
        yaxis=dict(range=[0, top * 1.15], tickformat=".1f"),
        shapes=[_ref_shape(1)],
    ))
    return fig


@lru_cache(maxsize=1)
def _plotlyjs_source() -> tuple[str, str]:
    """CDN URL and SRI hash of the plotly.js build bundled with this plotly.py."""
    from plotly.offline import get_plotlyjs, get_plotlyjs_version

    digest = hashlib.sha256(get_plotlyjs().encode("utf-8")).digest()
    url = f"https://cdn.plot.ly/plotly-{get_plotlyjs_version()}.min.js"
    return url, "sha256-" + base64.b64encode(digest).decode("ascii")


def _localised(spec: dict) -> dict:
    """``spec`` for the active language: outside English, plotly.js gets that language's
    locale (month and day names in date ticks and hovers) and its decimal and thousands
    separators. English specs are returned unchanged."""
    if i18n.LANG == i18n.DEFAULT:
        return spec
    loc = i18n.plotly_locale()
    code = loc["locale"]
    return {
        **spec,
        "layout": {**spec.get("layout", {}), "separators": loc["separators"]},
        "config": {**spec["config"], "locale": code, "locales": {code: LOCALES[code]}},
    }


def to_html(fig: go.Figure) -> str:
    """The figure as a placeholder ``<div>`` that ``site.js`` draws.

    The div is sized to the figure height (default 360px) and shows a loading
    skeleton until plotly.js arrives; the figure JSON sits in a JSON script block.
    """
    spec = _localised({**fig.to_plotly_json(), "config": CONFIG})
    spec.pop("frames", None)
    # "<\/" is the same string to JSON, and cannot close the script block early.
    payload = pio.to_json(spec, validate=False).replace("</", "<\\/")
    height = int(fig.layout.height or 360)
    src, sri = _plotlyjs_source()
    return (
        f'<div class="chart chart-skeleton" style="height:{height}px" data-plotly'
        f' data-plotly-src="{html.escape(src)}" data-plotly-sri="{html.escape(sri)}">'
        f'<script type="application/json">{payload}</script></div>'
    )


def show(fig: go.Figure) -> None:
    """Display ``fig`` in a Quarto page cell (see ``to_html``).

    Emitted as a markdown raw-HTML block rather than a text/html output: Quarto adds
    require.js and a second jQuery to any page with text/html cell output.
    """
    import IPython.display

    IPython.display.display(IPython.display.Markdown("```{=html}\n" + to_html(fig) + "\n```\n"))
