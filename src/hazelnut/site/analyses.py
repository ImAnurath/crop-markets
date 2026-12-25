"""The nine question pages of wheat, olive oil and sunflower: what each one found.

Every sentence is chosen and filled from the tables, so it stays right when the data moves.
The words are "<crop>.analyses.<page>" in ``site/i18n``."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape
from types import SimpleNamespace

import pandas as pd

from hazelnut.site import core_pages as cp
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.i18n import month_label, t
from hazelnut.site.labels import OTHER_PARTNER

FULL_YEAR = 9  # priced months a yearly average needs


def open_page(slug: str, name: str) -> SimpleNamespace:
    """Prints the crop's navigation; gives the page its crop, words, tables and head."""
    crop = load_crops()[slug]
    data_dir = SITE_DIR / "data" / slug
    manifest = ph.read_json_or_none(data_dir / "manifest.json")
    key = f"{slug}.analyses.{name.replace('-', '_')}"
    words = lambda k, **kw: t(f"{key}.{k}", **kw)  # noqa: E731
    ph.raw_html(ph.crop_nav_html(crop, "analyses", depth=2))

    def head(found: str | None) -> None:
        stamp = ph.as_of_stamp(manifest) if manifest is not None else None
        ph.raw_html(ph.analysis_head_html(i18n.crop_name(crop), words("title"), words("h1"),
                                          found or t("core.no_answer"), stamp))

    def limits() -> None:
        ph.raw_html(f'<p class="foot"><strong>{escape(t("core.limits"))}</strong> {escape(words("limits"), quote=False)}</p>')

    return SimpleNamespace(
        crop=crop, words=words, head=head, limits=limits, events=ph.events_for(slug),
        table=lambda file, *columns: ph.read_csv_or_none(data_dir / f"{file}.csv", required=columns),
        world=lambda series: cp.world_series(data_dir, series))


def _say(page: str, key: str, **values) -> str:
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


def _strength(r: float) -> str:
    return "strong" if abs(r) >= 0.5 else "loose" if abs(r) >= 0.2 else "none"


def _r(r: float) -> str:
    return ph._r_text(r)


# --- wheat ----------------------------------------------------------------------------------

def price_gap_found(premium: pd.DataFrame) -> str | None:
    p = premium.dropna(subset=["ratio"]).sort_values("month")
    yearly = p.groupby(p["month"].astype(str).str[:4])["ratio"].agg(["mean", "count"])
    yearly = yearly.loc[yearly["count"] >= FULL_YEAR, "mean"]
    if yearly.empty:
        return None
    side = lambda ratio: t("core.above" if ratio >= 1 else "core.below", gap=ph.fmt_pct(abs(ratio - 1)))  # noqa: E731
    last = float(p["ratio"].iloc[-1])
    return _say("wheat.analyses.price_gap", "found_more" if last >= 1 else "found_less",
                month=month_label(p["month"].iloc[-1]), gap=ph.fmt_pct(abs(last - 1)),
                low=side(yearly.min()), low_year=yearly.idxmin(), high=side(yearly.max()), high_year=yearly.idxmax())


def grain_to_flour_found(milling: pd.DataFrame) -> str | None:
    d = milling.dropna(subset=["wheat_import_t", "flour_wheat_equiv_t"])
    if d.empty:
        return None
    row = d.sort_values("year").iloc[-1]
    return _say("wheat.analyses.grain_to_flour", "found", year=int(row["year"]),
                imported=ph.fmt_tonnes(row["wheat_import_t"]), equivalent=ph.fmt_tonnes(row["flour_wheat_equiv_t"]),
                share=ph.fmt_pct(row["flour_wheat_equiv_t"] / row["wheat_import_t"]))


def rain_found(d: pd.DataFrame) -> str | None:
    d = d.dropna(subset=["rain_mm", "yield_vs_trend"])
    if len(d) < 5:
        return None
    r = float(d["rain_mm"].corr(d["yield_vs_trend"]))
    return _say("wheat.analyses.rain", "found" if r > 0 else "found_not", part=ph.fmt_pct(r * r), n=len(d),
                r=_r(r))


# --- olive oil ------------------------------------------------------------------------------

def spain_found(gap: pd.DataFrame) -> str | None:
    g = gap.dropna(subset=["gap_pct"]).sort_values("month")
    if g.empty:
        return None
    last, median = float(g["gap_pct"].iloc[-1]), float(g["gap_pct"].median())
    return _say("olive-oil.analyses.spain", "found_dearer" if last >= 0 else "found_cheaper",
                month=month_label(g["month"].iloc[-1]), gap=ph.fmt_pct(abs(last)), n=len(g),
                share=ph.fmt_pct(float((g["gap_pct"] > 0).mean())), median=i18n.fmt_pct(median, 0, signed=True))


def cycle_table(bearing: pd.DataFrame) -> pd.DataFrame:
    """The harvest table with the season price's change on the year before."""
    d = bearing.sort_values("year")
    return d.assign(price_change=d["season_avg_usd"] / d["season_avg_usd"].shift(1) - 1)


def cycle_found(bearing: pd.DataFrame) -> str | None:
    from hazelnut.site.olive_oil_data import cycle_correlation

    r = cycle_correlation(bearing)
    if pd.isna(r):
        return None
    key = "olive-oil.analyses.two_year_cycle"
    first = _say(key, "found_cycle" if r <= -0.5 else "found_no_cycle", r=_r(r))
    d = cycle_table(bearing).dropna(subset=["change_pct", "price_change"])
    if len(d) < ph.MIN_SEASONS:
        return first
    p = float(d["change_pct"].corr(d["price_change"]))
    strength = "none" if p > -0.2 or pd.isna(p) else _strength(p)
    return f"{first} {_say(key, f'price_{strength}', n=len(d), r=_r(p))}"


def export_limits_found(events: pd.DataFrame, start: str) -> str | None:
    """Exports and the gap to Spain in the 12 months before ``start`` and the 12 from it on."""
    d = events.assign(p=pd.PeriodIndex(events["month"].astype(str), freq="M")).set_index("p")
    first = pd.Period(start[:7], freq="M")
    before, after = d.loc[first - 12:first - 1], d.loc[first:first + 11]
    if any(len(part.dropna(subset=["export_t"])) < 12 for part in (before, after)):
        return None
    sold = [float(part["export_t"].sum()) for part in (before, after)]
    gaps = [i18n.fmt_pct(float(part["gap_pct"].mean()), 0, signed=True) for part in (before, after)]
    return _say("olive-oil.analyses.export_limits", "found", month=month_label(str(first)),
                before=ph.fmt_tonnes(sold[0]), after=ph.fmt_tonnes(sold[1]),
                change=i18n.fmt_pct(sold[1] / sold[0] - 1, 0, signed=True), gap_before=gaps[0], gap_after=gaps[1])


# --- sunflower ------------------------------------------------------------------------------

def monthly_changes(premium: pd.DataFrame) -> pd.DataFrame:
    """Both prices' change on the month before; a change across a missing month is not one."""
    d = premium.set_index(pd.PeriodIndex(premium["month"].astype(str), freq="M"))[["local_usd", "world_usd"]].astype(float)
    d = d.reindex(pd.period_range(d.index.min(), d.index.max(), freq="M"))
    return (d / d.shift(1) - 1).dropna()


def change_correlation(premium: pd.DataFrame) -> float:
    c = monthly_changes(premium)
    return float(c["local_usd"].corr(c["world_usd"]))


def europe_found(premium: pd.DataFrame) -> str | None:
    r = change_correlation(premium)
    if pd.isna(r):
        return None
    return _say("sunflower.analyses.europe", f"found_{_strength(r) if r > 0 else 'none'}", r=_r(r),
                n=len(monthly_changes(premium)), median=i18n.fmt_number(float(premium["ratio"].median())))


def oil_found(flows: pd.DataFrame, partners: pd.DataFrame) -> str | None:
    f = flows.dropna(subset=["export_import_ratio"]).sort_values("year")
    named = partners[partners["partner"] != OTHER_PARTNER]
    if f.empty or named.empty:
        return None
    row = f.iloc[-1]

    def top(flow: str) -> str:
        return i18n.country_name(str(named[named["flow"] == flow].sort_values("share")["partner"].iloc[-1]))

    return _say("sunflower.analyses.oil_in_oil_out", "found", year=int(row["year"]),
                ratio=ph.fmt_pct(row["export_import_ratio"]), exported=ph.fmt_tonnes(row["exported_t"]),
                imported=ph.fmt_tonnes(row["imported_t"]), supplier=top("import"), buyer=top("export"))


def war_found(prices: pd.DataFrame, start: str) -> str | None:
    """The price from the month before ``start`` to its peak within a year, and when it was back
    (two priced months in a row at or below where it started)."""
    s = pd.Series(prices["usd_kg"].to_numpy(dtype=float), index=pd.PeriodIndex(prices["month"].astype(str), freq="M"))
    event = pd.Period(start[:7], freq="M")
    base, after = s.get(event - 1), s.loc[event:].dropna()
    if base is None or pd.isna(base) or after.empty:
        return None
    peak = after.loc[:event + 11].idxmax()
    later = after.loc[peak:]
    # One low month can be a single sale: "back" means the next priced month is low too.
    back = later[(later <= base) & (later.shift(-1) <= base)]
    key = "sunflower.analyses.war_shock"
    values = dict(base_month=month_label(str(event - 1)), base=ph.fmt_price(base), peak=ph.fmt_price(after[peak]),
                  peak_month=month_label(str(peak)), rise=i18n.fmt_pct(after[peak] / base - 1, 0))
    if back.empty:
        return _say(key, "found_not_back", **values)
    return _say(key, "found", back_month=month_label(str(back.index[0])), **values)


def quarter_shares(shares: pd.DataFrame, product: str) -> pd.DataFrame:
    """One column per supplier, the largest first, without the "Other" bucket."""
    s = shares[(shares["product"] == product) & (shares["partner"] != OTHER_PARTNER)]
    wide = s.pivot(index="quarter", columns="partner", values="share").fillna(0.0)
    return wide[wide.sum().sort_values(ascending=False).index]
