"""The words and panels of the "Unusual months" and "Outlook" pages and of the "without the event"
panels. Every sentence is chosen by the tables, so it stays right when the data moves."""

from __future__ import annotations

from html import escape

import numpy as np
import pandas as pd

from hazelnut.site import core_pages as cp
from hazelnut.site import i18n
from hazelnut.site import outlook as ol
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import SITE_DIR, CropConfig, load_crops
from hazelnut.site.crops import crop_module
from hazelnut.site.i18n import fmt_pct, month_label, t
from hazelnut.site.price_words import words

LISTED = 6  # unusual months in each list
CLEAR = 0.05  # an effect is told apart when at most this share of ordinary gaps is as big
HISTORY = 48  # real months drawn before the outlook
U, O, E = "core.unusual_months", "core.outlook", "core.effect"
US, SO = "core.unusual_seasons", "core.season_outlook"  # the same two pages of a crop with an export season


def page_words(crop: CropConfig, analysis: str) -> str:
    """Where the shared texts of an analysis page are: "outlook" -> "core.outlook"."""
    by_season = {"unusual-months": US, "outlook": SO} if crop.season_months else {}
    return by_season.get(analysis, f"core.{analysis.replace('-', '_')}")


def table(slug: str, name: str, *columns: str) -> pd.DataFrame | None:
    return ph.read_csv_or_none(SITE_DIR / "data" / slug / f"{name}.csv", required=columns)


def product(slug: str, start: bool = True) -> str:
    """The crop's main export; ``start`` is for the start of a sentence or title."""
    key = load_crops()[slug].outlook.export
    return t(f"{O}.product.{key}") if start else product_inside(key, f"{O}.product.{key}")


def product_inside(key: str, title_key: str) -> str:
    """A product inside a sentence: ``crop_data.product.<key>`` is written that way ("iç Antep fıstığı").
    Hazelnut has no such text, so its title loses its first capital."""
    own = f"crop_data.product.{key}"
    return t(own) if i18n.has(own) else i18n.lower_first(t(title_key))


def clue_key(slug: str) -> str:
    """The sentence on what the harvest estimate uses: the crop's own, else a shared one."""
    clue = load_crops()[slug].outlook.clue
    return own if i18n.has(own := f"{slug}.outlook.{clue}") else f"{O}.{clue}"


def about(tonnes: float, digits_kept: int = 2) -> str:
    """A tonnage rounded to two digits (three from 1), so an estimate does not look exact."""
    digits = int(np.floor(np.log10(abs(tonnes))))
    step = 10.0 ** (digits - (digits_kept if tonnes / 10 ** digits < 2 else digits_kept - 1))
    return f"{i18n.fmt_tonnes(round(tonnes / step) * step)} {t('unit.tonnes')}"


def misses(*log_errors: float) -> list[str]:
    """Typical misses to compare, as percents."""
    return ph.fmt_pcts(*(float(np.expm1(e)) for e in log_errors))


def _flagged(df: pd.DataFrame) -> pd.Series:
    return df["flag"].isin(["low", "high"])


# --- unusual months ---------------------------------------------------------------------------

def unusual_found(slug: str, normal: pd.DataFrame) -> str:
    d = normal.dropna(subset=["export_t"])
    last = d.iloc[-1]
    kind = last["flag"] if last["flag"] in ("low", "high") else "normal"
    gap = fmt_pct(abs(last["export_t"] / last["expected_t"] - 1))
    return (t(f"{U}.found_{kind}", month=month_label(last["month"]), product=product(slug, False), gap=gap) + " "
            + t(f"{U}.found_count", first=month_label(d["month"].iloc[0]), n=int(_flagged(d).sum()), total=len(d)))


LONG_GAP = 6  # months without a price, more than any closed season


def price_band(moves: pd.DataFrame) -> pd.DataFrame:
    """The monthly price changes without a normal range in a gap longer than ``LONG_GAP``: the range is
    carried on from month to month, so it would run on through years without prices."""
    empty = moves["change"].isna()
    length = empty.groupby((~empty).cumsum()).transform("sum")
    long = empty & (length > LONG_GAP)
    return moves.assign(low=moves["low"].mask(long), high=moves["high"].mask(long))


def unusual_list_html(normal: pd.DataFrame | None, moves: pd.DataFrame | None, kind: str = "exchange", *,
                      seasons: pd.DataFrame | None = None) -> str:
    """The newest unusual months of exports (or ``seasons``) and of prices, side by side."""
    def rows(df: pd.DataFrame | None, change) -> str:
        found = pd.DataFrame() if df is None else df[_flagged(df)].iloc[::-1].head(LISTED)
        if found.empty:
            return f"<p>{escape(t(f'{U}.none'))}</p>"
        when = "year" if "year" in found else "month"
        return "<ul>" + "".join(f"<li>{escape(month_label(getattr(r, when)))}: {escape(fmt_pct(change(r), signed=True))}</li>"
                                for r in found.itertuples()) + "</ul>"
    exports = (rows(normal, lambda r: r.export_t / r.expected_t - 1) if seasons is None else
               rows(seasons, lambda r: r.change))
    prices = rows(moves, lambda r: r.change)
    return (f'<div class="foot"><p><strong>{escape(t(f"{U if seasons is None else US}.list_exports"))}</strong></p>{exports}'
            f'<p><strong>{escape(words(f"{U}.list_prices", kind))}</strong></p>{prices}</div>')


# --- seasons ----------------------------------------------------------------------------------

def season_span(crop: CropConfig) -> dict[str, str]:
    """The first and last month of the export season, as written inside a sentence."""
    names = [i18n.month_name(m) for m in (crop.season_months[0], crop.season_months[-1])]
    return dict(zip(("first", "last"), names if i18n.LANG == "en" else map(i18n.lower_first, names)))


def season_found(slug: str, seasons: pd.DataFrame) -> str:
    """The last season's exports against the average of the five before it."""
    last = seasons.iloc[-1]
    key = ("found_only" if pd.isna(last["change"]) else "found_same" if abs(last["change"]) < 0.02
           else "found_above" if last["change"] > 0 else "found_below")
    return t(f"{SO}.{key}", year=int(last["year"]), product=product(slug, i18n.LANG == "en"), gap=fmt_pct(abs(last["change"])),
             total=f"{i18n.fmt_tonnes(last['export_t'])} {t('unit.tonnes')}")


def unusual_seasons_found(seasons: pd.DataFrame) -> str:
    last, judged = seasons.iloc[-1], seasons.dropna(subset=["change"]).iloc[ol.SEASON_ERRORS:]
    if judged.empty:
        return t("core.no_answer")
    kind = last["flag"] if last["flag"] in ("low", "high") else "normal"
    return (t(f"{US}.found_{kind}", year=int(last["year"]), gap=fmt_pct(abs(last["change"]))) + " "
            + t(f"{US}.found_count", first=int(judged["year"].iloc[0]), n=int(_flagged(judged).sum()), total=len(judged)))


# --- outlook ----------------------------------------------------------------------------------

def outlook_found(slug: str, outlook: pd.DataFrame, test: pd.DataFrame) -> str:
    if not ol.passes(test):
        return t(f"{O}.found_none")
    d = outlook.head(ol.PASS_HORIZONS)
    total, before = d["expected_t"].sum(), d["last_year_t"].sum()
    gap = total / before - 1
    key = "found_same" if not abs(gap) >= 0.02 else "found_more" if gap > 0 else "found_less"
    return t(f"{O}.{key}", product=product(slug, i18n.LANG == "en"), first=month_label(d["month"].iloc[0]),
             last=month_label(d["month"].iloc[-1]), total=about(total), gap=fmt_pct(abs(gap)))


def test_text(test: pd.DataFrame) -> str:
    d = test[test["horizon"] <= ol.PASS_HORIZONS]
    error, last_year = misses(d["error"].mean(), d["last_year_error"].mean())
    if not ol.passes(test):
        return t(f"{O}.test_{'same' if error == last_year else 'no'}", error=error, last_year=last_year)
    behind = test.loc[test["error"] >= test["last_year_error"], "horizon"]
    if behind.empty:
        return t(f"{O}.test_yes", error=error, last_year=last_year)
    return t(f"{O}.test_yes_until", months=int(behind.min()) - 1, error=error, last_year=last_year)


def outlook_band(normal: pd.DataFrame, outlook: pd.DataFrame) -> pd.DataFrame:
    """The last real months, then the outlook: month, actual, expected, low, high."""
    past = normal.tail(HISTORY)[["month", "export_t"]].rename(columns={"export_t": "actual"})
    ahead = outlook.rename(columns={"expected_t": "expected", "low_t": "low", "high_t": "high"})
    return pd.concat([past, ahead[["month", "expected", "low", "high"]]], ignore_index=True)


MIN_TEST_YEARS = 5  # with fewer tested harvests neither a score nor an estimate is shown


def harvest_text(slug: str, estimates: pd.DataFrame) -> str:
    score = ol.harvest_score(estimates)
    if score["years"] < MIN_TEST_YEARS:
        return t(f"{O}.harvest_few")
    error, simple = misses(score["error"], score["simple_error"])
    tested = t(f"{O}.harvest_test{'_same' if error == simple else ''}", years=score["years"], error=error, simple=simple)
    clue = t(clue_key(slug))
    if not score["passes"]:
        return " ".join([t(f"{O}.harvest_none"), clue, tested])
    last = estimates.iloc[-1]
    year = int(last["year"])
    if pd.isna(last["actual"]):
        first = t(f"{O}.harvest_next", year=year, estimate=about(last["estimate"]), low=about(last["low"]),
                  high=about(last["high"]))
    else:
        first = t(f"{O}.harvest_last", year=year, estimate=about(last["estimate"]), actual=about(last["actual"], 3))
    return " ".join([first, clue, tested])


def harvest_panel(slug: str, estimates: pd.DataFrame | None, seasons: pd.DataFrame | None = None) -> None:
    """The harvest estimate. Once the exports of a season are in (``seasons``), an estimate for that year is
    no longer shown as what may come."""
    from hazelnut.site import charts

    if "harvest_estimate" not in crop_module(slug).OUTLOOK_BUILDERS:
        cp.absent()
        return
    title = t(f"{O}.harvest_title", crop=t(f"{O}.harvest.{slug}"))
    if estimates is None or estimates.empty:
        cp.panel(title, t("core.no_answer"))
        return
    if seasons is not None:
        estimates = estimates[estimates["actual"].notna() | (estimates["year"] > seasons["year"].max())]
    text = harvest_text(slug, estimates)
    score = ol.harvest_score(estimates)
    if not score["passes"] or score["years"] < MIN_TEST_YEARS:
        ph.raw_html(ph.panel_head_html(title, text))
        return
    d = estimates.tail(25)
    cp.panel(title, text, charts.normal_band(d["year"], d["actual"], d["low"], d["high"], d["estimate"], yearly=True))


# --- without the event ------------------------------------------------------------------------

def effect_text(effect: pd.Series) -> str:
    share = float(effect["share_as_big"])
    key = "unclear" if share > CLEAR else "clear" if share > 0 else "clear_never"
    return (t(f"{E}.sub_{'below' if effect['gap'] < 0 else 'above'}", months=int(effect["months"]),
              month=month_label(effect["first_month"]), gap=fmt_pct(abs(effect["gap"])))
            + " " + t(f"{E}.{key}", share=fmt_pct(share), n=int(effect["ordinary"])))


def effect_band(paths: pd.DataFrame, trade: pd.DataFrame, effect: pd.Series) -> pd.DataFrame:
    """Two real years before the event, then the year after it beside the expected range."""
    from hazelnut.site.outlook_tables import world_tonnes

    p = paths[(paths["event_key"] == effect["event_key"]) & (paths["flow"] == effect["flow"])
              & (paths["product"] == effect["product"])]
    before = world_tonnes(trade, effect["flow"], effect["product"])
    before = before[before.index < pd.Period(effect["first_month"], "M")].tail(24)
    past = pd.DataFrame({"month": before.index.astype(str), "actual_t": before.to_numpy()})
    return pd.concat([past, p[["month", "actual_t", "expected_t", "low_t", "high_t"]]], ignore_index=True)


def effect_panel(slug: str, flow: str, product_key: str, title: str | None = None, event: str | None = None) -> None:
    """The trade after an event beside what the months before pointed to. ``title`` can name the event;
    the shared one only says "without the event". ``event`` is one event's key; without it every event of
    the product is drawn, and where there are several each title names its own."""
    from hazelnut.site import charts

    title = title or t(f"{E}.title_{flow}", product=t(f"{E}.product.{product_key}"))
    effects = table(slug, "event_effects", "event_key", "flow", "product", "gap", "share_as_big")
    paths = table(slug, "event_paths", "month", "actual_t", "expected_t")
    trade = table(slug, "trade_monthly", "month", "flow", "product", "partner", "net_kg")
    found = None if effects is None else effects[(effects["flow"] == flow) & (effects["product"] == product_key)
                                                 & (event is None or effects["event_key"] == event)]
    if found is None or found.empty or paths is None or trade is None:
        cp.panel(title, t("core.no_answer"))
        return
    for _, effect in found.iterrows():
        d = effect_band(paths, trade, effect)
        own = f"{title} ({t('event.' + effect['event_key'])})" if len(found) > 1 else title
        cp.panel(own, effect_text(effect),
                 charts.normal_band(d["month"], d["actual_t"], d["low_t"], d["high_t"], d["expected_t"]), t(f"{E}.foot"))


def effects_found(slug: str) -> str | None:
    """Every effect of the crop's events, one sentence per event, for the head of their page."""
    effects = table(slug, "event_effects", "event_key", "flow", "product", "gap", "share_as_big")
    if effects is None or effects.empty:
        return None

    def sentence(own: pd.DataFrame) -> str:
        gaps = ", ".join(t(f"{E}.short_{e['flow']}", product=product_inside(e["product"], f"{E}.product.{e['product']}"),
                           gap=fmt_pct(e["gap"], signed=True)) for _, e in own.iterrows())
        first = own.iloc[0]
        return t(f"{E}.found", months=int(first["months"]), month=month_label(first["first_month"]), gaps=gaps)

    found = " ".join(sentence(own) for _, own in effects.groupby("event_key", sort=False))
    return found + (" " + t(f"{E}.found_clear") if (effects["share_as_big"] <= CLEAR).all() else "")
