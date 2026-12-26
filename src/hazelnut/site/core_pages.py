"""Blocks and sentences of the pages every store-fed crop shares (``site/_shared``)."""

from __future__ import annotations

from collections.abc import Mapping
from html import escape

import pandas as pd

from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import CropConfig
from hazelnut.site.crop_tables import has_production, source_change_year, top_partners, workbook_sources
from hazelnut.site.crops import crop_module
from hazelnut.site.i18n import has, month_label, t
from hazelnut.site.labels import OTHER_PARTNER
from hazelnut.site.price_words import VALUE_FLOWS, exchange_words, farm_name, line_name, price_kind, what_it_is, words

MIN_PATTERN_SEASONS = 5  # with fewer seasons no pattern is called clear or weak
# The dearest month must have been above the cheapest in this share of the seasons. The two months are picked
# from the same seasons, so even prices without a season reach about 70%, and one time in twenty 75% to 85%.
CLEAR_PATTERN = 0.85
TINY_IMPORTS = 0.01  # imports below this share of the exports get a sentence, not a chart


def _link(href: str, text: str) -> str:
    return f'<a href="{escape(href)}">{escape(text, quote=False)}</a>'


def goods(code: str) -> str:
    """A product where a sentence speaks of the goods themselves: "buyers of Turkish chickpeas". Most have
    one form for that and for "chickpea exports" (``crop_data.product``); the others add ``crop_data.goods``."""
    own = f"crop_data.goods.{code}"
    return t(own if i18n.has_here(own) else f"crop_data.product.{code}")


def exports_title(spec) -> str:
    """"Where the exports go"; a crop whose trade is in several products names the one that is shown."""
    if len(set(spec.products.values())) == 1:
        return t("core.dashboard.exports_title")
    product = t(f"crop_data.product.{spec.top_export}")
    return i18n.upper_first(t("core.dashboard.exports_title_product", product=product))


def has_world_price(slug: str) -> bool:
    """Whether the crop's own price is set beside a world price. Hazelnut, without a spec, has none."""
    return bool(getattr(getattr(crop_module(slug), "SPEC", None), "world_series", None))


def has_harvest(crop: CropConfig) -> bool:
    """Whether the crop shows a harvest. Hazelnut, without a spec, does."""
    spec = getattr(crop_module(crop.slug), "SPEC", None)
    return spec is None or has_production(crop, spec)


def compares_harvest_with_price(crop: CropConfig, spec: TableSpec) -> bool:
    """Whether the dashboard sets the harvest against the price. A crop sold in a few months of the
    year never has the priced months that a season's average needs."""
    return has_production(crop, spec) and crop.export_view != "season"


def own_text(slug: str, key: str) -> str | None:
    """An optional text of the crop's own, ``<slug>.<key>``; None if it has none."""
    return t(f"{slug}.{key}") if has(f"{slug}.{key}") else None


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
    """The top of the overview. A crop without exchanges names its kind of price in their place, unless
    it has its own ``<slug>.overview.exchanges``."""
    w = lambda key: escape(t(f"{crop.slug}.overview.{key}"), quote=False)  # noqa: E731
    own, kind = f"{crop.slug}.overview.exchanges", price_kind(crop.slug)
    place = t(own) if kind == "exchange" or has(own) else t(f"core.price.{kind}.local_name")
    eyebrow = t("overview.eyebrow", crop=i18n.crop_name(crop), exchanges=place)
    return (f'<span class="eyebrow">{escape(eyebrow)}</span>'
            f"<h1>{w('h1')} <em>{w('h1_em')}</em></h1>"
            f'<div class="lede"><p>{w("lede")}</p></div>'
            f'<div class="btns"><p><a href="dashboard.qmd" class="btn pri">{escape(t("core.overview.open_dashboard"))} '
            f'{ph.ARROW}</a> <a href="analyses/index.qmd" class="btn">{escape(t("core.overview.what_we_found"))}</a>'
            "</p></div>")


def hero_photo_html(crop: CropConfig) -> str:
    photo = crop.photo
    credit = t("core.overview.photo", author=_link(photo.page, photo.author),
               licence=_link(photo.licence_url, photo.licence), changes=escape(t(f"core.overview.{photo.change}")))
    return (f'<figure class="photo"><img src="../assets/{crop.slug}.jpg" width="1200" height="900" '
            f'alt="{escape(t(f"{crop.slug}.overview.photo_alt"))}">'
            f'<figcaption>{escape(t(f"{crop.slug}.overview.photo_caption"), quote=False)} {credit}</figcaption></figure>')


def production_label(stats: Mapping, production: pd.DataFrame | None, slug: str = "") -> str:
    """"Production, 2026 (estimate)": the newest figure is often not final. A crop that names its harvest
    (``<slug>.page.harvest``) gets "Production of seed cotton, 2026"."""
    harvest = own_text(slug, "page.harvest")
    if harvest and stats.get("crop_year") is not None:
        return i18n.upper_first(t("core.overview.production_of", harvest=harvest,
                                  rest=production_label(stats, production).partition(", ")[2]))
    if stats.get("crop_year") is None:
        return t("core.overview.production_no_year")
    year = int(stats["crop_year"])
    newest = production[production["year"] == year] if production is not None else pd.DataFrame()
    estimate = len(newest) > 0 and bool(newest["estimate"].iloc[0])
    return t("core.overview.production_estimate" if estimate else "core.overview.production", year=year)


def year_before(stats: Mapping, production: pd.DataFrame | None) -> bool:
    """Whether there is a harvest for the year before the one on the overview card."""
    if production is None or stats.get("crop_year") is None:
        return False
    rows = production[production["year"] == int(stats["crop_year"]) - 1]
    return bool(rows["production_t"].notna().any()) if "production_t" in rows else len(rows) > 0


def harvest_changes(slug: str, production: pd.DataFrame, prices: pd.DataFrame | None) -> pd.DataFrame:
    """``page_helpers.yearly_changes`` of the production. Where two sources that count differently meet
    (the crop has a ``production_break`` text), the change between them is no change of the harvest."""
    changes = ph.yearly_changes(production, "production_t", prices)
    return changes[changes["year"] != source_change_year(production)] if has(f"{slug}.production_break") else changes


def production_foot(slug: str, production: pd.DataFrame, kind: str = "exchange") -> str:
    """The production chart's note, naming the year its source changes if the two sources differ."""
    foot = words("core.dashboard.production_foot", kind, months=ph.MIN_PRICED_MONTHS)
    if harvest := own_text(slug, "page.harvest"):
        foot += " " + t("core.dashboard.production_of", harvest=harvest)
    year = source_change_year(production)
    if year is None or not has(f"{slug}.production_break"):
        return foot
    return f'{foot} {t(f"{slug}.production_break", year=year)}'


def what_it_is_html(crop: CropConfig) -> str:
    """What the crop's price is, in plain words; "" for an exchange price."""
    text = what_it_is(price_kind(crop.slug))
    return f'<p class="foot">{escape(text, quote=False)}</p>' if text else ""


def explore_html(crop: CropConfig) -> str:
    kind = price_kind(crop.slug)
    w = lambda key: escape(words(f"core.overview.{key}", kind), quote=False)  # noqa: E731
    explorer_text = escape(exchange_words(f"core.price.{kind}.explorer_text", crop), quote=False)
    dashboard_key = "dashboard_text" if kind in VALUE_FLOWS or has_world_price(crop.slug) else "dashboard_text_home"
    harvest = has_harvest(crop) and crop.export_view != "season"  # a season crop's dashboard has no harvest panel
    dashboard_text = w(dashboard_key if harvest else f"{dashboard_key}_no_harvest")
    cards = [("dashboard.qmd", w("dashboard"), dashboard_text),
             ("analyses/index.qmd", w("analyses"), escape(t(f"{crop.slug}.overview.analyses_text"), quote=False)),
             ("explorer.qmd", w("explorer"), explorer_text),
             ("../methods.qmd", w("methods"), w("methods_text"))]
    return (f'<div class="sect"><div><span class="eyebrow">{w("explore")}</span><h2>{w("explore_title")}</h2></div></div>'
            f'<nav class="explore" aria-label="{escape(t("core.overview.explore_label"))}">'
            + "".join(f'<a href="{href}"><h3>{title} {ph.ARROW}</h3><p>{text}</p></a>' for href, title, text in cards)
            + "</nav>")


# --- dashboard and trade --------------------------------------------------------------------

def absent() -> None:
    """Marks a panel this crop does not have; the theme hides it and widens its neighbours."""
    ph.raw_html("<div data-absent hidden></div>")


def world_series(data_dir, series: str | None) -> pd.DataFrame | None:
    if series is None:
        return None
    world = ph.read_csv_or_none(data_dir / "world_monthly.csv", required=("month", "series", "usd_kg", "eur_kg"))
    return None if world is None else world[world["series"] == series]


def headline_subtitle(prices: pd.DataFrame, kind: str = "exchange") -> str:
    p = prices.dropna(subset=["usd_kg"]).sort_values("month")
    last, peak = p.iloc[-1], p.loc[p["usd_kg"].idxmax()]
    return words("core.dashboard.price_subtitle", kind, price=ph.fmt_price(last["usd_kg"]), month=month_label(last["month"]),
             peak=ph.fmt_price(peak["usd_kg"]), peak_month=month_label(peak["month"]))


def analysis_summary(key: str, crop: CropConfig) -> str:
    """The line under an analysis in the list; the outlook of a crop without a harvest names only exports."""
    if key == "core.outlook" and not has_harvest(crop):
        return t(f"{key}.summary_no_harvest")
    return words(f"{key}.summary", price_kind(crop.slug))


def premium_title(slug: str, kind: str) -> str:
    """The title over the price against the world price, which the crop can name: ``<slug>.page.world_price``."""
    own = own_text(slug, "page.world_price")
    if own is None:
        return t(f"core.price.{kind}.premium_title")
    return i18n.upper_first(t("core.dashboard.premium_title_named", price=t(f"core.price.{kind}.subject"), world=own))


def premium_subtitle(premium: pd.DataFrame, world: str, kind: str = "exchange") -> str:
    p = premium.dropna(subset=["ratio"]).sort_values("month")
    gap = float(p["ratio"].iloc[-1]) - 1
    return t(f"core.dashboard.premium_{'above' if gap >= 0 else 'below'}", gap=ph.fmt_pct(abs(gap)), world=world,
             price=t(f"core.price.{kind}.subject"),
             month=month_label(p["month"].iloc[-1]), first=month_label(p["month"].iloc[0]),
             median=i18n.fmt_number(float(p["ratio"].median())))


def trade_period(manifest, crop: CropConfig) -> tuple[str | None, str]:
    """The period of the partner rankings in words, and the ending of the texts that name it: "" for
    the 12 months to a month, "_year" for one calendar year."""
    entry = (manifest or {}).get("outputs", {}).get("exports_top") or {}
    as_of = str(entry.get("as_of") or "")
    yearly = "-" not in as_of if as_of else crop.yearly_partners
    return ph.output_month_label(manifest, "exports_top"), "_year" if yearly else ""


def partner_shares(trade: pd.DataFrame | None, flow: str, product: str) -> pd.DataFrame | None:
    """Each large partner's share by year, from ``trade_monthly`` or ``trade_yearly`` rows; None without any."""
    if trade is None:
        return None
    shares = ph.yearly_shares(trade[trade["flow"] == flow], product)
    return None if shares.empty else shares


def latest_partners(trade: pd.DataFrame | None, product: str, top: int = 5) -> tuple[pd.DataFrame, str, str] | None:
    """The largest buyers of ``product``, from ``trade_monthly`` or ``trade_yearly`` rows: the ranking, its
    period in words and the ending of the texts that name it (see ``trade_period``). None without any."""
    if trade is None:
        return None
    yearly = "year" in trade
    t = trade.assign(month=trade["year"].astype(str)) if yearly else trade
    rows = t[(t["flow"] == "export") & (t["product"] == product) & (t["partner"] != "World")]
    if rows.empty:
        return None
    ranking = top_partners(t, "export", product, months=1 if yearly else 12, top=top)
    return ranking, month_label(rows["month"].max()), "_year" if yearly else ""


def partners_subtitle(top: pd.DataFrame, direction: str, product: str, period: str, n: int = 2,
                      ending: str = "") -> str:
    named = top[top["partner"] != OTHER_PARTNER].sort_values("share", ascending=False).head(n)
    return t(f"core.dashboard.{direction}_subtitle{ending}", product=product, period=period,
             names=ph._join_names([i18n.country_name(p) for p in named["partner"].astype(str)]),
             share=ph.fmt_pct(float(named["share"].sum())))


def tiny_imports(exports: pd.DataFrame | None, imports: pd.DataFrame | None) -> bool:
    """Whether the latest imports are too small beside the exports for a chart."""
    if exports is None or imports is None:
        return False
    return float(imports["net_kg"].sum()) < TINY_IMPORTS * float(exports["net_kg"].sum())


def tiny_imports_text(exports: pd.DataFrame, imports: pd.DataFrame, product: str, period: str,
                      ending: str = "") -> str:
    tonnes = lambda df: ph.fmt_tonnes(float(df["net_kg"].sum()) / 1000)  # noqa: E731
    return t(f"core.dashboard.imports_tiny{ending}", product=product, period=period, imported=tonnes(imports),
             exported=tonnes(exports))


def monthly_series(df: pd.DataFrame, col: str) -> pd.Series:
    """``col`` by month (YYYY-MM), with a missing value for every month not in the table."""
    s = pd.Series(df[col].to_numpy(dtype=float), index=pd.PeriodIndex(df["month"].astype(str), freq="M"))
    s = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"))
    return s.set_axis(s.index.astype(str))


def unit_value_lines(units: pd.DataFrame | None, prices: pd.DataFrame | None, spec,
                     lines: tuple[tuple[str, str], ...]) -> list[tuple[str, pd.Series]]:
    """The trade page's (name, monthly USD per kg), at most two: the crop's unit values, and beside a
    single one the headline price, unless that is the same line."""
    out = []
    for flow, code in lines if units is not None else ():
        rows = units[(units["flow"] == flow) & (units["product"] == code)]
        if len(rows):
            name = t("core.trade.unit_name", product=t(f"crop_data.product.{code}"), flow=t(f"crop_data.flow.{flow}"))
            out.append((name, monthly_series(rows, "usd_per_kg")))
    same = (VALUE_FLOWS.get(spec.price), spec.headline) in lines
    if len(out) == 1 and prices is not None and not same:
        name = t("core.trade.exchange_name") if spec.price == "exchange" else line_name(spec)
        out.append((name, monthly_series(prices, "usd_kg")))
    return out


def seasonality_found(prices: pd.DataFrame, profile: pd.DataFrame, crop: CropConfig, kind: str) -> str:
    """Whether the price has a season: first the answer, then the two months and how often the pattern held."""
    solid = ph.well_covered(profile)
    lo, hi = solid.loc[solid["mean"].idxmin()], solid.loc[solid["mean"].idxmax()]
    held, total = ph.season_held(prices, int(lo["month"]), int(hi["month"]), crop.gap_months)
    answer = "few" if total < MIN_PATTERN_SEASONS else "clear" if held >= CLEAR_PATTERN * total else "weak"
    months = words("core.seasonality.found", kind, seasons=int(profile["seasons"].max()), low_month=lo["label"],
                   low=ph.fmt_change(lo["mean"]), high_month=hi["label"], high=ph.fmt_change(hi["mean"]))
    return " ".join([t(f"core.seasonality.answer_{answer}"), months,
                     t(f"core.seasonality.held{'_only' if answer == 'weak' else ''}", low_month=lo["label"],
                       high_month=hi["label"], held=held, total=total)])


# --- data explorer --------------------------------------------------------------------------

def explorer_lede_html(crop: CropConfig) -> str:
    link = f'<a href="../downloads.qmd">{escape(t("core.downloads_link"))}</a>'
    full = "core.explorer_lede" if has_world_price(crop.slug) else "core.explorer_lede_home"
    full += "" if has_harvest(crop) else "_no_harvest"
    text = f'{t(f"core.price.{price_kind(crop.slug)}.explorer_lede")} {t(full, link=link)}'
    return f'<div class="lede explorer-lede"><p>{text}</p></div>'


def explorer_providers(slug: str) -> dict[str, tuple[str, str, str, str]]:
    """The source of the explorer's farm price; every other choice has the crop's first source."""
    farm = getattr(getattr(crop_module(slug), "SPEC", None), "farm", None)  # hazelnut has no spec
    return {farm_name(farm): workbook_sources(("farm",))[0]} if farm else {}
