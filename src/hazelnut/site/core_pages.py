"""Blocks and sentences of the pages every store-fed crop shares (``site/_shared``)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from html import escape

import pandas as pd

from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import CropConfig
from hazelnut.site.i18n import has, month_label, t
from hazelnut.site.labels import OTHER_PARTNER

TINY_IMPORTS = 0.01  # imports below this share of the exports get a sentence, not a chart
CC = "https://creativecommons.org/licenses"


@dataclass(frozen=True)
class Photo:
    author: str
    licence: str
    licence_url: str
    page: str
    change: str = "photo_cropped"


PHOTOS = {
    "wheat": Photo("Maurice Flesier", "CC BY-SA 4.0", f"{CC}/by-sa/4.0/",
                   "https://commons.wikimedia.org/wiki/File:A_wheat_field_in_Sivas_Province.jpg", "photo_resized"),
    "olive-oil": Photo("Ahmet Ali Arslan", "CC BY-SA 4.0", f"{CC}/by-sa/4.0/",
                       "https://commons.wikimedia.org/wiki/File:Olives_Of_Cunda.jpg"),
    "sunflower": Photo("sami yılmaz", "CC BY 3.0", f"{CC}/by/3.0/",
                       "https://commons.wikimedia.org/wiki/File:Bafra_Sunflower_-_panoramio.jpg"),
}


def _link(href: str, text: str) -> str:
    return f'<a href="{escape(href)}">{escape(text, quote=False)}</a>'


def page_head_html(eyebrow: str, h1: str, manifest: Mapping | None) -> str:
    """The eyebrow, heading and as-of stamp at the top of a page."""
    stamp = ""
    if manifest is not None:
        stamp = f'<span class="live"><i aria-hidden="true"></i>{escape(ph.as_of_stamp(manifest))}</span>'
    return (f'<div class="dash-head"><div><span class="eyebrow">{escape(eyebrow)}</span>'
            f"<h1>{escape(h1, quote=False)}</h1></div>{stamp}</div>")


def panel(title: str, subtitle: str, fig=None, foot: str | None = None) -> None:
    """One chart panel; without a chart it says the data is unavailable."""
    from hazelnut.site import charts

    ph.raw_html(ph.panel_head_html(title, subtitle))
    if fig is None:
        ph.raw_html(ph.unavailable_html())
        return
    charts.show(fig)
    if foot:
        ph.raw_html(f'<p class="foot">{escape(foot, quote=False)}</p>')


# --- overview -------------------------------------------------------------------------------

def hero_text_html(crop: CropConfig) -> str:
    words = lambda key: escape(t(f"{crop.slug}.overview.{key}"), quote=False)  # noqa: E731
    eyebrow = t("overview.eyebrow", crop=i18n.crop_name(crop), exchanges=t(f"{crop.slug}.overview.exchanges"))
    return (f'<span class="eyebrow">{escape(eyebrow)}</span>'
            f"<h1>{words('h1')} <em>{words('h1_em')}</em></h1>"
            f'<div class="lede"><p>{words("lede")}</p></div>'
            f'<div class="btns"><p><a href="dashboard.qmd" class="btn pri">{escape(t("core.overview.open_dashboard"))} '
            f'{ph.ARROW}</a> <a href="analyses/index.qmd" class="btn">{escape(t("core.overview.what_we_found"))}</a>'
            "</p></div>")


def hero_photo_html(crop: CropConfig) -> str:
    photo = PHOTOS[crop.slug]
    credit = t("core.overview.photo", author=_link(photo.page, photo.author),
               licence=_link(photo.licence_url, photo.licence), changes=escape(t(f"core.overview.{photo.change}")))
    return (f'<figure class="photo"><img src="../assets/{crop.slug}.jpg" width="1200" height="900" '
            f'alt="{escape(t(f"{crop.slug}.overview.photo_alt"))}">'
            f'<figcaption>{escape(t(f"{crop.slug}.overview.photo_caption"), quote=False)} {credit}</figcaption></figure>')


def production_label(stats: Mapping, production: pd.DataFrame | None) -> str:
    """"Production, 2026 (estimate)": the newest figure is often not final."""
    year = int(stats["crop_year"])
    newest = production[production["year"] == year] if production is not None else pd.DataFrame()
    estimate = len(newest) > 0 and bool(newest["estimate"].iloc[0])
    return t("core.overview.production_estimate" if estimate else "core.overview.production", year=year)


def production_foot(slug: str, production: pd.DataFrame) -> str:
    """The production chart's note, naming the year its source changes if the two sources differ.

    Only FAOSTAT years carry a world rank, so the first later year without one starts the newer source."""
    foot = t("core.dashboard.production_foot")
    ranked = production.loc[production["rank"].notna(), "year"]
    newer = production.loc[production["year"] > ranked.max(), "year"]
    if newer.empty or not has(f"{slug}.production_break"):
        return foot
    return f'{foot} {t(f"{slug}.production_break", year=int(newer.min()))}'


def explore_html(crop: CropConfig) -> str:
    w = lambda key: escape(t(f"core.overview.{key}"), quote=False)  # noqa: E731
    cards = [("dashboard.qmd", w("dashboard"), w("dashboard_text")),
             ("analyses/index.qmd", w("analyses"), escape(t(f"{crop.slug}.overview.analyses_text"), quote=False)),
             ("explorer.qmd", w("explorer"), w("explorer_text")),
             ("../methods.qmd", w("methods"), w("methods_text"))]
    return (f'<div class="sect"><div><span class="eyebrow">{w("explore")}</span><h2>{w("explore_title")}</h2></div></div>'
            f'<nav class="explore" aria-label="{escape(t("core.overview.explore_label"))}">'
            + "".join(f'<a href="{href}"><h3>{title} {ph.ARROW}</h3><p>{text}</p></a>' for href, title, text in cards)
            + "</nav>")


# --- dashboard and trade --------------------------------------------------------------------

def world_series(data_dir, series: str) -> pd.DataFrame | None:
    world = ph.read_csv_or_none(data_dir / "world_monthly.csv", required=("month", "series", "usd_kg", "eur_kg"))
    return None if world is None else world[world["series"] == series]


def headline_subtitle(prices: pd.DataFrame) -> str:
    p = prices.dropna(subset=["usd_kg"]).sort_values("month")
    last, peak = p.iloc[-1], p.loc[p["usd_kg"].idxmax()]
    return t("core.dashboard.price_subtitle", price=ph.fmt_price(last["usd_kg"]), month=month_label(last["month"]),
             peak=ph.fmt_price(peak["usd_kg"]), peak_month=month_label(peak["month"]))


def premium_subtitle(premium: pd.DataFrame, world: str) -> str:
    p = premium.dropna(subset=["ratio"]).sort_values("month")
    gap = float(p["ratio"].iloc[-1]) - 1
    return t(f"core.dashboard.premium_{'above' if gap >= 0 else 'below'}", gap=ph.fmt_pct(abs(gap)), world=world,
             month=month_label(p["month"].iloc[-1]), first=month_label(p["month"].iloc[0]),
             median=i18n.fmt_number(float(p["ratio"].median())))


def partners_subtitle(top: pd.DataFrame, direction: str, product: str, period: str, n: int = 2) -> str:
    named = top[top["partner"] != OTHER_PARTNER].sort_values("share", ascending=False).head(n)
    return t(f"core.dashboard.{direction}_subtitle", product=product, period=period,
             names=ph._join_names([i18n.country_name(p) for p in named["partner"].astype(str)]),
             share=ph.fmt_pct(float(named["share"].sum())))


def tiny_imports(exports: pd.DataFrame | None, imports: pd.DataFrame | None) -> bool:
    """Whether the last 12 months' imports are too small beside the exports for a chart."""
    if exports is None or imports is None:
        return False
    return float(imports["net_kg"].sum()) < TINY_IMPORTS * float(exports["net_kg"].sum())


def tiny_imports_text(exports: pd.DataFrame, imports: pd.DataFrame, product: str, period: str) -> str:
    tonnes = lambda df: ph.fmt_tonnes(float(df["net_kg"].sum()) / 1000)  # noqa: E731
    return t("core.dashboard.imports_tiny", product=product, period=period, imported=tonnes(imports),
             exported=tonnes(exports))


def monthly_series(df: pd.DataFrame, col: str) -> pd.Series:
    """``col`` by month (YYYY-MM), with a missing value for every month not in the table."""
    s = pd.Series(df[col].to_numpy(dtype=float), index=pd.PeriodIndex(df["month"].astype(str), freq="M"))
    s = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"))
    return s.set_axis(s.index.astype(str))
