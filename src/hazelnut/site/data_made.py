"""The Methods page's "How the data is made" section, for the crops fed from the store."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape
from pathlib import Path

from hazelnut.ingest import prices
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import CropConfig
from hazelnut.site.crops import crop_module
from hazelnut.site.i18n import t
from hazelnut.site.labels import scroll_hint
from hazelnut.site.price_words import VALUE_FLOWS

STEPS = ("fetch", "store", "clean", "tables", "checks", "pages")
RULES = ("units", "outliers", "median", "gaps", "currency", "doubled")
TERMS = ("unit_value", "cif", "median_price")


def _w(key: str, **values) -> str:
    return escape(t(f"data_made.{key}", **values), quote=False)


def pipeline_html() -> str:
    steps = "".join(f"<li><strong>{_w(f'step.{s}.name')}</strong><span>{_w(f'step.{s}.text')}</span></li>" for s in STEPS)
    return f'<ol class="pipeline">{steps}</ol>'


def rules_html() -> str:
    low, high = (ph.fmt_pct(k) for k in prices.KEEP)
    values = {"outliers": dict(low=low, high=high, few=prices.THIN_MONTH)}
    return '<ul class="steps">' + "".join(f"<li>{_w(f'rule.{r}', **values.get(r, {}))}</li>" for r in RULES) + "</ul>"


def price_terms(crops: Mapping[str, CropConfig]) -> tuple[str, ...]:
    """The other kinds of price some crop shows, which need a word of explanation."""
    specs = [getattr(crop_module(slug), "SPEC", None) for slug in crops]
    kinds = {spec.price for spec in specs if spec}
    return tuple(term for term, shown in (("wholesale", "wholesale" in kinds), ("trade_value", kinds & set(VALUE_FLOWS)),
                                          ("farm", any(spec and spec.farm for spec in specs))) if shown)


def terms_html(more: tuple[str, ...] = ()) -> str:
    return "".join(f'<section class="panel" id="{term.replace("_", "-")}"><h3>{_w(f"term.{term}.name")}</h3>'
                   f'<p>{_w(f"term.{term}.text")}</p></section>' for term in (*TERMS, *more))


def quality_table_html(crops: Mapping[str, CropConfig], data_dir: Path) -> str:
    """What cleaning did to each product, from the crops' ``quality.json``; "" without any."""
    rows = []
    for crop in crops.values():
        for product, q in (ph.read_json_or_none(Path(data_dir) / crop.slug / "quality.json") or {}).items():
            cells = (i18n.fmt_tonnes(q["rows"]), i18n.fmt_tonnes(q["unit_fixed"]), i18n.fmt_tonnes(q["dropped"]),
                     i18n.fmt_pct(q["dropped_kg_share"], 2), i18n.fmt_tonnes(q["months_missing"]))
            rows.append(f"<tr><td>{_w(f'product.{crop.slug}.{product}')}</td>"
                        + "".join(f'<td class="n">{c}</td>' for c in cells) + "</tr>")
    if not rows:
        return ""
    heads = "".join(f'<th scope="col" class="n">{_w(f"column.{c}")}</th>'
                    for c in ("rows", "unit_fixed", "dropped", "dropped_share", "months_missing"))
    return (f'<div class="table-wrap" data-scroll-hint="{escape(scroll_hint())}">'
            '<table class="metric" data-quarto-disable-processing="true">'
            f'<caption class="visually-hidden">{_w("table_caption")}</caption>'
            f'<thead><tr><th scope="col">{_w("column.product")}</th>{heads}</tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table></div>")
