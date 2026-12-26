"""What every crop's own analysis pages share. What a page found is in the crop's ``analyses.py``.

Every sentence is chosen and filled from the tables, so it stays right when the data moves.
The words are "<crop>.analyses.<page>" in the crop's ``en.yml`` and ``tr.yml``."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape
from types import SimpleNamespace

from hazelnut.site import core_pages as cp
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.i18n import t

FULL_YEAR = 9  # priced months a yearly average needs


def open_page(slug: str, name: str) -> SimpleNamespace:
    """Prints the crop's navigation; gives the page its crop, words, tables and head."""
    crop = load_crops()[slug]
    data_dir = SITE_DIR / "data" / slug
    manifest = ph.read_json_or_none(data_dir / "manifest.json")
    key = f"{slug}.analyses.{name.replace('-', '_')}"
    words = lambda k, **kw: t(f"{key}.{k}", **kw)  # noqa: E731
    ph.raw_html(ph.crop_nav_html(crop, "analyses", depth=2))

    def head(found: str | None, as_of: str | None = None) -> None:
        """``as_of`` (YYYY-MM) is for a page whose data end before the crop's main price."""
        stamp = ph.as_of_stamp(manifest, as_of) if manifest is not None else None
        ph.raw_html(ph.analysis_head_html(i18n.crop_name(crop), words("title"), words("h1"),
                                          found or t("core.no_answer"), stamp))

    def limits() -> None:
        ph.raw_html(f'<p class="foot"><strong>{escape(t("core.limits"))}</strong> {escape(words("limits"), quote=False)}</p>')

    return SimpleNamespace(
        crop=crop, words=words, head=head, limits=limits, events=ph.events_for(slug),
        table=lambda file, *columns: ph.read_csv_or_none(data_dir / f"{file}.csv", required=columns),
        world=lambda series: cp.world_series(data_dir, series))


def say(page: str, key: str, **values) -> str:
    return t(f"{page}.{key}", **values)


def _date(day: str) -> str:
    year, month, d = day.split("-")
    return t("core.date", day=int(d), month=i18n.month_name(int(month)), year=year)


def events_html(events: Sequence[ph.Event]) -> str:
    """The marked dates in words, each with a link to its source."""
    rows = []
    for e in events:
        when = _date(e.start) if e.end is None else t("core.date_range", start=_date(e.start), end=_date(e.end))
        rows.append(f'<li>{escape(when)}: {escape(e.label, quote=False)} '
                    f'(<a href="{escape(e.url)}">{escape(t("core.source"))}</a>)</li>')
    return f'<div class="foot"><p>{escape(t("core.events"))}</p><ul>{"".join(rows)}</ul></div>' if rows else ""


def strength(r: float) -> str:
    return "strong" if abs(r) >= 0.5 else "loose" if abs(r) >= 0.2 else "none"


def r_text(r: float) -> str:
    return ph._r_text(r)
