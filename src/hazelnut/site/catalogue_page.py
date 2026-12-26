"""The crop catalogue on the home page and the compare page, from ``catalogue.json``.

The table is complete without JavaScript. ``site/assets/catalogue-page.js`` adds the filter,
the sort, the currency and the selection; its controls are ``hidden`` until it runs, and it
takes every word and number format from the JSON block written next to the table.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path

import plotly.graph_objects as go

from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.catalogue import CURRENCIES
from hazelnut.site.config import GROUPS, SITE_DIR, CropConfig
from hazelnut.site.i18n import t
from hazelnut.site.price_words import price_kind

DEFAULT_CURRENCY = "try"
COMPARE_YEARS = 10  # the compare chart starts this many years back unless the link says otherwise
SPARK_W, SPARK_H, SPARK_PAD = 120, 32, 3
SCRIPTS = '<script src="assets/catalogue.js"></script><script src="assets/catalogue-page.js"></script>'
# Column -> the direction of the first click on its header; None is not sortable.
COLUMNS = {"name": "asc", "price": "desc", "change": "desc", "spark": None, "rank": "asc", "buyer": "asc",
           "production": "desc", "as_of": "desc"}
NUMBERS = ("price", "change", "production")


def ordinal(n: int) -> str:
    """``1st``, ``12th`` / ``1.``, ``12.``"""
    ending = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th") if n % 100 not in (11, 12, 13) else "th"
    return t(f"catalogue.ordinal.{ending}", n=n)


def price_text(value: float | None, currency: str) -> str:
    """A price per kg with its currency; three decimals below 1 USD or EUR."""
    if value is None:
        return t("na")
    decimals = 3 if currency != "try" and value < 1 else 2
    return t(f"catalogue.price.{currency}", value=i18n.fmt_number(value, decimals))


def role_text(role: Mapping | None) -> str:
    if role is None:
        return t("na")
    return t(f"catalogue.role.{role['key']}", rank=ordinal(role["rank"]), year=role["year"])


def buyer_text(buyer: Mapping | None) -> str:
    if buyer is None:
        return t("na")
    return t("catalogue.buyer", name=i18n.country_name(buyer["partner"]), share=i18n.fmt_pct(buyer["share"]))


def production_text(production: Mapping | None, slug: str = "") -> str:
    """The newest harvest; a crop that names it (``<slug>.page.harvest``) says what was harvested."""
    if production is None or production["t"] is None:
        return t("na")
    own = f"{slug}.page.harvest"
    of = {"harvest": t(own)} if i18n.has(own) else {}
    return t(f"catalogue.production{'_of' if of else ''}{'_estimate' if production['estimate'] else ''}", **of,
             tonnes=i18n.fmt_tonnes(production["t"]), year=production["year"])


def spark_path(values: Sequence[float | None]) -> dict[str, str]:
    """SVG path data: ``d``, the line with a break at every missing month, and ``end``, a dot
    on the last price."""
    known = [v for v in values if v is not None]
    if not known:
        return {"d": "", "end": ""}
    low, span = min(known), (max(known) - min(known)) or 1
    step = (SPARK_W - 2 * SPARK_PAD) / max(len(values) - 1, 1)
    points = [None if v is None else
              f"{SPARK_PAD + i * step:.1f} {SPARK_H - SPARK_PAD - (v - low) / span * (SPARK_H - 2 * SPARK_PAD):.1f}"
              for i, v in enumerate(values)]
    line = "".join("" if p is None else f"M{p}h0" if i == 0 or points[i - 1] is None else f"L{p}"
                   for i, p in enumerate(points))
    last = [p for p in points if p is not None][-1]
    return {"d": line, "end": f"M{last}h0"}


def _row_data(entry: Mapping, crop: CropConfig) -> dict:
    """What the script sorts by, and what changes with the currency."""
    role, buyer, production = entry["role"], entry["top_buyer"], entry["production"]
    return {
        "slug": entry["slug"], "name": i18n.crop_name(crop), "group": entry["group"], "as_of": entry["as_of"],
        "price": entry["price"], "change": entry["change_1y"],
        "spark": {cur: spark_path(entry["spark"][cur]) for cur in CURRENCIES},
        "rank": role and role["rank"], "buyer": buyer and i18n.country_name(buyer["partner"]),
        "production": production and production["t"],
    }


def _words() -> dict:
    return {"locale": t("format.locale"), "na": t("na"), "pct": t("format.pct"), "pct_signed": t("format.pct_signed"),
            "price": {cur: t(f"catalogue.price.{cur}") for cur in CURRENCIES}}


def _json_block(data: Mapping, attributes: str = "") -> str:
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("</", "<\\/")
    return f'<script type="application/json"{attributes}>{payload}</script>'


def _spark_svg(entry: Mapping, name: str) -> str:
    path = spark_path(entry["spark"][DEFAULT_CURRENCY])
    return (f'<svg class="spark" viewBox="0 0 {SPARK_W} {SPARK_H}" width="{SPARK_W}" height="{SPARK_H}" role="img" '
            f'aria-label="{escape(t("catalogue.spark_label", crop=name))}">'
            f'<path class="line" d="{path["d"]}"/><path class="end" d="{path["end"]}"/></svg>')


def _name_cell(entry: Mapping, name: str) -> str:
    slug = escape(entry["slug"])
    photo = ""
    if (SITE_DIR / "assets" / f"thumb-{entry['slug']}.jpg").is_file():
        photo = f'<img src="assets/thumb-{slug}.jpg" width="44" height="44" alt="">'
    group = escape(t(f"catalogue.group.{entry['group']}"), quote=False)
    return (f'<div class="cat-name">{photo}<span><a href="{slug}/index.qmd">{escape(name, quote=False)}</a>'
            f'<small>{group}</small></span></div>')


def _price_cell(entry: Mapping) -> str:
    """The price, and under it what it is when it is not an exchange price."""
    text = escape(price_text(entry["price"][DEFAULT_CURRENCY], DEFAULT_CURRENCY), quote=False)
    kind = price_kind(entry["slug"])
    if kind == "exchange":
        return text
    return f'<span data-price>{text}</span><small>{escape(t(f"core.price.{kind}.short"), quote=False)}</small>'


def _row(entry: Mapping, crop: CropConfig, pick: bool) -> str:
    name = i18n.crop_name(crop)
    text = {
        "change": ph.fmt_change(entry["change_1y"][DEFAULT_CURRENCY]),
        "rank": role_text(entry["role"]),
        "buyer": buyer_text(entry["top_buyer"]),
        "production": production_text(entry["production"], entry["slug"]),
        "as_of": i18n.month_label(entry["as_of"]),
    }
    html = {"name": _name_cell(entry, name), "price": _price_cell(entry), "spark": _spark_svg(entry, name)}
    cells = ""
    if pick:
        label = escape(t("catalogue.select", crop=name))
        cells = (f'<td class="pick" role="cell" hidden><input type="checkbox" autocomplete="off" '
                 f'value="{escape(entry["slug"])}" aria-label="{label}"></td>')
    for column in COLUMNS:
        body = html.get(column) or escape(text[column], quote=False)
        cells += (f'<td role="cell" data-col="{column}" data-label="{escape(t(f"catalogue.column.{column}"))}"'
                  f'{" class=" + chr(34) + "n" + chr(34) if column in NUMBERS else ""}>{body}</td>')
    return f'<tr role="row" data-slug="{escape(entry["slug"])}" data-group="{escape(entry["group"])}">{cells}</tr>'


def _table(entries: Sequence[Mapping], crops: Mapping[str, CropConfig], *, pick: bool) -> str:
    """The table for every crop. ``pick`` adds the checkboxes and lets the script sort it.
    The roles are written out because the phone layout (cards) would drop them."""
    head = ""
    if pick:
        head = (f'<th class="pick" role="columnheader" scope="col" hidden>'
                f'<span class="visually-hidden">{escape(t("catalogue.column.pick"), quote=False)}</span></th>')
    for column, first in COLUMNS.items():
        sort = f' data-sort="{column}" data-first="{first}"' if pick and first else ""
        head += (f'<th role="columnheader" scope="col"{sort}{" class=" + chr(34) + "n" + chr(34) if column in NUMBERS else ""}>'
                 f'{escape(t(f"catalogue.column.{column}"), quote=False)}</th>')
    rows = "".join(_row(e, crops[e["slug"]], pick) for e in entries)
    label = escape(t("catalogue.scroll_label"))
    return (f'<div class="table-wrap" tabindex="0" role="region" aria-label="{label}" '
            f'data-scroll-hint="{escape(ph.scroll_hint())}"><table class="cat-table" role="table" '
            f'aria-label="{escape(t("catalogue.caption"))}">'
            f'<thead role="rowgroup"><tr role="row">{head}</tr></thead><tbody role="rowgroup">{rows}</tbody></table></div>')


def _buttons(label: str, attribute: str, options: Mapping[str, str], pressed: str | None) -> str:
    buttons = "".join(
        f'<button type="button" data-{attribute}="{escape(key)}" aria-pressed="{"true" if key == pressed else "false"}">'
        f"{escape(text, quote=False)}</button>" for key, text in options.items())
    return (f'<div class="cat-tool"><span class="cat-tool-label" aria-hidden="true">{escape(label, quote=False)}</span>'
            f'<div class="seg" role="group" aria-label="{escape(label)}">{buttons}</div></div>')


def _currency_buttons() -> str:
    return _buttons(t("catalogue.currency"), "cur", {cur: t(f"catalogue.currency_name.{cur}") for cur in CURRENCIES},
                    DEFAULT_CURRENCY)


def mixed(entries: Sequence[Mapping], crops: Mapping[str, CropConfig]) -> bool:
    """Whether some crop has another kind of price than its exchanges' or yearly buyers, so that the
    notes under the table have to say so."""
    return any(price_kind(e["slug"]) != "exchange" or crops[e["slug"]].yearly_partners for e in entries)


def catalogue_html(entries: Sequence[Mapping], crops: Mapping[str, CropConfig]) -> str:
    """The home page's catalogue: controls, table, compare bar and the script's data."""
    present = {e["group"] for e in entries}
    groups = {"all": t("catalogue.all")} | {g: t(f"catalogue.group.{g}") for g in GROUPS if g in present}
    foot = t("catalogue.foot_mixed" if mixed(entries, crops) else "catalogue.foot")
    data = {"rows": [_row_data(e, crops[e["slug"]]) for e in entries],
            "words": _words() | {key: t(f"catalogue.pick.{key}") for key in ("none", "one", "ready", "full")}}
    return (
        '<div class="catalogue panel" data-catalogue>'
        f'<div class="cat-tools" hidden>{_buttons(t("catalogue.show"), "group", groups, "all")}{_currency_buttons()}</div>'
        f"{_table(entries, crops, pick=True)}"
        '<div class="cat-bar" hidden><p role="status"></p>'
        f'<a class="btn pri" role="link" aria-disabled="true">{escape(t("catalogue.compare"), quote=False)} {ph.ARROW}</a></div>'
        f'<p class="foot">{escape(foot, quote=False)}</p>'
        f"{_json_block(data)}</div>{SCRIPTS}")


def _empty_chart() -> str:
    """The compare chart without lines; site.js draws it and the page script fills it."""
    from hazelnut.site import charts

    fig = go.Figure(layout=charts.layout(
        height=440, showlegend=True, hovermode="x unified", margin=dict(t=48),
        xaxis=dict(type="date", hoverformat="%b %Y"), yaxis=dict(tickformat=",.0f", rangemode="tozero")))
    return charts.to_html(fig)


def compare_html(entries: Sequence[Mapping], crops: Mapping[str, CropConfig]) -> str:
    """The compare page's body: controls, message, chart and the facts table (every crop
    until the script picks the ones in the link)."""
    e = lambda key: escape(t(f"compare.{key}"), quote=False)  # noqa: E731
    names = {entry["slug"]: i18n.crop_name(crops[entry["slug"]]) for entry in entries}
    last_year = max((int(entry["as_of"][:4]) for entry in entries), default=2026)
    data = {
        "rows": [_row_data(entry, crops[entry["slug"]]) for entry in entries],
        "from": f"{last_year - COMPARE_YEARS}-01",
        "words": _words() | {
            "problem": {key: t(f"compare.problem.{key}")
                        for key in ("pick_two", "unknown_crop", "too_many", "no_common_month", "failed")},
            "subtitle": {cur: t(f"compare.subtitle.{cur}") for cur in CURRENCIES},
            "hover": t("compare.hover"),
        },
    }
    return (
        '<div class="compare" data-compare data-prices="data/catalogue_prices.csv">'
        f'<noscript><p class="chart-error">{e("noscript")}</p></noscript>'
        f'<div class="cat-tools" hidden>{_buttons(t("compare.crops"), "crop", names, None)}{_currency_buttons()}'
        f'<label class="cat-tool"><span class="cat-tool-label">{e("start")}</span><select autocomplete="off"></select></label></div>'
        '<p class="cat-message" role="status"></p>'
        f'<div class="panel cat-chart" hidden><h2 class="ptitle">{e("chart_title")}</h2><p class="sub"></p>{_empty_chart()}'
        f'<p class="foot">{e("foot")}{" " + e("foot_mixed") if mixed(entries, crops) else ""}</p></div>'
        f'<div class="panel cat-facts"><h2 class="ptitle">{e("table_title")}</h2>'
        f'<p class="sub">{e("table_sub")}</p>{_table(entries, crops, pick=False)}</div>'
        f'{_json_block(data, " data-page")}</div>{SCRIPTS}')


def load_entries(data_dir: Path) -> list[dict]:
    """The crops of ``catalogue.json``; empty when it was never built."""
    return (ph.read_json_or_none(Path(data_dir) / "catalogue.json") or {}).get("crops", [])


def show(render, crops: Mapping[str, CropConfig], data_dir: Path) -> None:
    """Display ``catalogue_html`` or ``compare_html``, or a note when there is no catalogue."""
    entries = [e for e in load_entries(data_dir) if e["slug"] in crops]
    ph.raw_html(render(entries, crops) if entries else ph.unavailable_html())
