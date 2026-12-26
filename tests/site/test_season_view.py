"""Crops exported in a few months of the year: season totals in place of the monthly forecast."""

import importlib.util
from dataclasses import replace
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from hazelnut.site import charts, i18n
from hazelnut.site import core_pages as cp
from hazelnut.site import outlook as ol
from hazelnut.site import outlook_pages as op
from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import SITE_DIR, _crop
from hazelnut.site.site_data import write_site_data
from hazelnut.site.validate import validate_site_data

SEASON = [5, 6, 7, 8]
ENTRY = {"slug": "hazelnut", "name": "Cherry", "order": 10, "country": "Turkey", "exchanges": [], "sections": [],
         "analyses": [], "range_currencies": ["usd"], "local_currency": {"label": "TL", "column": "try_kg"},
         "export_view": "season", "season_months": SEASON}


def sales(totals: dict[int, float]) -> pd.Series:
    """Each year's total spread over the season; no other month is in the series."""
    shares = {5: 0.1, 6: 0.5, 7: 0.3, 8: 0.1}
    return pd.Series({pd.Period(f"{year}-{month:02d}", "M"): total * share
                      for year, total in totals.items() for month, share in shares.items()})


def trade_rows(series: pd.Series, flow="export") -> pd.DataFrame:
    return pd.DataFrame({"month": series.index.astype(str), "flow": flow, "product": "cherry", "partner": "World",
                         "net_kg": series.to_numpy() * 1000, "usd": 1.0})


# --- settings ---------------------------------------------------------------------------------

def test_a_standard_page_is_left_out_only_for_a_reason():
    entry = {**ENTRY, "analyses": ["trade"]}
    for page in ("seasonality", "unusual-months", "outlook"):
        assert _crop("fig", {**entry, "left_out": {page: "a reason"}}).left_out[page] == "a reason"
    for wrong, message in (({"seasonality": ""}, "a reason"), ({"trade": "no"}, "can only name")):
        with pytest.raises(ValueError, match=message):
            _crop("fig", {**entry, "left_out": wrong})
    with pytest.raises(ValueError, match="in 'analyses' and in 'left_out'"):
        _crop("fig", {**entry, "analyses": ["seasonality"], "left_out": {"seasonality": "no"}})


def test_a_crop_is_shown_by_month_unless_it_says_otherwise():
    plain = _crop("fig", {k: v for k, v in ENTRY.items() if k not in ("export_view", "season_months")})
    assert (plain.export_view, plain.season_months) == ("month", ())
    seasonal = _crop("fig", ENTRY)
    assert (seasonal.export_view, seasonal.season_months) == ("season", (5, 6, 7, 8))


@pytest.mark.parametrize("change, words", [
    ({"export_view": "week"}, "export_view.*month or season"),
    ({"season_months": None}, "season_months"),
    ({"season_months": 5}, "season_months"),
    ({"season_months": [5, 13]}, "season_months"),
    ({"season_months": [5, 7]}, "season_months"),
    ({"season_months": ["May", "June"]}, "season_months"),
    ({"season_months": [11, 12, 1, 2]}, "season_months.*one calendar year"),
    ({"export_view": "month"}, "season_months.*export_view: season"),
])
def test_a_wrong_season_setting_names_the_crop_and_the_key(change, words):
    with pytest.raises(ValueError, match=f"crop 'fig'.*{words}"):
        _crop("fig", ENTRY | change)


# --- season totals ----------------------------------------------------------------------------

def test_a_season_is_compared_with_the_five_before_it():
    out = ol.season_totals(sales({2015: 100, 2016: 110, 2017: 90, 2018: 100, 2019: 100, 2020: 150}), SEASON)
    assert list(out.columns) == ["year", "export_t", "average_t", "change", "flag"]
    assert out["year"].tolist() == list(range(2015, 2021))
    assert out["average_t"].isna().tolist() == [True] * 5 + [False]
    last = out.iloc[-1]
    assert (last["export_t"], last["average_t"], last["change"]) == pytest.approx((150, 100, 0.5))


def test_an_unfinished_season_is_left_out():
    series = sales({y: 100 for y in range(2015, 2022)})
    assert ol.season_totals(series.iloc[:-1], SEASON)["year"].max() == 2020


def test_a_season_with_an_unknown_month_is_left_out_and_so_is_every_average_that_needs_it():
    series = sales({y: 100 for y in range(2010, 2022)})
    series[pd.Period("2015-06", "M")] = np.nan
    out = ol.season_totals(series, SEASON).set_index("year")
    assert 2015 not in out.index
    assert out.index[out["average_t"].isna()].tolist() == [2010, 2011, 2012, 2013, 2014, 2016, 2017, 2018, 2019, 2020]


def test_months_outside_the_season_are_not_added():
    series = sales({y: 100 for y in range(2015, 2021)})
    series[pd.Period("2020-11", "M")] = 999
    assert ol.season_totals(series, SEASON)["export_t"].max() == pytest.approx(100)


def test_a_collapse_is_flagged_and_an_ordinary_season_is_not():
    rng = np.random.default_rng(1)
    totals = {y: 100 * np.exp(rng.uniform(-0.1, 0.1)) for y in range(2005, 2025)}
    out = ol.season_totals(sales(totals | {2025: 10}), SEASON).set_index("year")
    assert out.loc[2025, "flag"] == "low" and (out.loc[:2017, "flag"] == "").all()
    assert ol.season_totals(sales(totals | {2025: 100}), SEASON)["flag"].iloc[-1] == ""
    nothing = ol.season_totals(sales(totals | {2025: 0, 2026: 100}), SEASON).set_index("year")
    assert nothing.loc[2025, "change"] == -1 and nothing["flag"].loc[2025:].tolist() == ["low", ""]


def test_a_season_across_new_year_is_refused():
    with pytest.raises(ValueError, match="one calendar year"):
        ol.season_totals(sales({2020: 1}), [11, 12, 1, 2])


# --- a month that is not in the trade data ----------------------------------------------------

def test_a_missing_month_is_zero_only_when_a_later_month_was_reported():
    exports = sales({2024: 100, 2025: 100}).drop(pd.Period("2025-08", "M"))
    rows = trade_rows(exports)
    assert ot.reported_tonnes(rows, "export", "cherry").index[-1] == pd.Period("2025-07", "M")
    later = pd.concat([rows, trade_rows(pd.Series({pd.Period("2025-11", "M"): 1.0}), "import")])
    s = ot.reported_tonnes(later, "export", "cherry")
    assert s[pd.Period("2025-08", "M")] == 0 and s.index[-1] == pd.Period("2025-11", "M")
    assert ol.season_totals(s, SEASON)["export_t"].tolist() == pytest.approx([100, 90])


def test_a_reported_month_without_a_weight_stays_unknown():
    rows = trade_rows(sales({2024: 100, 2025: 100}))
    rows.loc[rows["month"] == "2024-06", "net_kg"] = 0.0
    s = ot.reported_tonnes(rows, "export", "cherry")
    assert np.isnan(s[pd.Period("2024-06", "M")])
    assert ol.season_totals(s, SEASON)["year"].tolist() == [2025]


# --- tables -----------------------------------------------------------------------------------

def built(**extra):
    prices = pd.DataFrame({"month": ["2020-05", "2020-06"], "usd_kg": [1.0, 1.1]})
    return ot.builders(lambda t: prices, lambda t: trade_rows(sales({y: 100 for y in range(2010, 2021)})), (), ("comtrade",),
                       ("export", "cherry"), (lambda t: prices, ()), **extra)


def test_a_season_crop_has_season_totals_and_no_monthly_forecast():
    tables = built(season_months=SEASON)
    assert set(tables) == {"price_moves", "season_exports", "harvest_estimate"}
    assert tables["season_exports"][0]({})["year"].tolist() == list(range(2010, 2021))
    assert set(built()) == {"price_moves", "export_normal", "export_outlook", "export_test", "harvest_estimate"}


def test_event_effects_need_the_monthly_forecast():
    with pytest.raises(ValueError, match="season"):
        built(season_months=SEASON, effects=[ot.Effect("frost", "export", "cherry", "2025-05")])


# --- validation -------------------------------------------------------------------------------

@pytest.fixture
def out(tiny_tables, tmp_path):
    write_site_data(_crop("hazelnut", ENTRY), tiny_tables, tmp_path, datetime(2026, 1, 1, tzinfo=timezone.utc))
    return tmp_path  # its newest price is of December 2007


def too_old(out, today, **settings):
    problems = validate_site_data(_crop("hazelnut", ENTRY | settings), out, today)
    return any("older than" in p for p in problems)


def test_a_closed_season_is_not_too_old_but_a_missed_one_is(out):
    # The last season month with a price is December here: a season from September to December.
    autumn = {"season_months": [9, 10, 11, 12]}
    assert not too_old(out, date(2008, 11, 30), **autumn)  # nothing was due since
    assert too_old(out, date(2008, 12, 1), **autumn)  # September's price is three months late
    assert too_old(out, date(2008, 5, 1), season_months=[1, 2, 3])


def test_a_season_month_that_may_have_no_price_is_not_waited_for(out):
    settings = {"season_months": [9, 10, 11, 12], "gap_months": [9]}
    assert not too_old(out, date(2008, 12, 1), **settings) and too_old(out, date(2009, 1, 1), **settings)


def test_a_price_history_may_start_in_the_first_season_but_not_have_a_hole(out):
    path = out / "prices_monthly.csv"
    prices = pd.read_csv(path)
    prices[prices["month"] >= "2005-05"].to_csv(path, index=False)
    missing = lambda **settings: [p for p in validate_site_data(  # noqa: E731
        _crop("hazelnut", ENTRY | settings), out, date(2008, 2, 1)) if "missing months" in p]
    assert missing(gap_months=[1, 2, 3, 4]) == []
    assert "2005-01, 2005-02" in missing()[0]
    prices[prices["month"] != "2006-02"].to_csv(path, index=False)
    assert "2006-02" in missing(gap_months=[1, 2, 3, 4])[0]


def test_a_monthly_crop_is_still_too_old_after_its_usual_lag(out):
    monthly = {k: v for k, v in ENTRY.items() if k not in ("export_view", "season_months")}
    assert any("older than 3 months" in p for p in validate_site_data(_crop("hazelnut", monthly), out, date(2008, 4, 1)))


# --- pages ------------------------------------------------------------------------------------

def seasons(last=100.0, flag=""):
    d = pd.DataFrame({"year": range(2005, 2027), "export_t": 100.0, "average_t": 100.0, "change": 0.0, "flag": ""})
    d.loc[d.index[:5], ["average_t", "change"]] = np.nan
    d.loc[d.index[-1], ["export_t", "change", "flag"]] = [last, last / 100 - 1, flag]
    return d


@pytest.mark.parametrize("last, words", [(125.0, "25% above"), (60.0, "40% below"), (100.5, "about the same as")])
def test_the_last_season_is_compared_with_the_average(last, words):
    text = op.season_found("wheat", seasons(last))
    assert "2026 season" in text and text.startswith("Flour exports") and words in text


def test_a_season_without_an_average_gives_only_its_total():
    text = op.season_found("wheat", seasons().head(3))
    assert "2007 season" in text and "average" not in text and "nan" not in text.lower()


@pytest.mark.parametrize("last, flag, words", [(10.0, "low", "unusually poor"), (300.0, "high", "unusually strong"),
                                               (100.0, "", "normal range")])
def test_unusual_seasons_follow_the_last_flag(last, flag, words):
    text = op.unusual_seasons_found(seasons(last, flag))
    assert words in text and f"Unusual seasons since 2018: {1 if flag else 0} of 9." in text


def test_the_list_names_the_season_by_its_year():
    html = op.unusual_list_html(None, None, seasons=seasons(10.0, "low"))
    assert "<li>2026: " in html and "90%" in html and "None so far." in html


def test_turkish_seasons_write_the_percent_sign_first(turkish):
    assert "%25" in op.season_found("wheat", seasons(125.0)) and "un ihraç" in op.season_found("wheat", seasons(125.0))
    fig = charts.season_changes(seasons(10.0, "low"))
    assert all("%" in label and not label.endswith("%") for label in fig.layout.yaxis.ticktext)


def test_season_charts_mark_the_unusual_season_and_keep_a_missing_one_empty():
    d = seasons(10.0, "low").drop(index=15)
    for fig in (charts.season_totals(d), charts.season_changes(d)):
        bars = {trace.name: trace for trace in fig.data if trace.type == "bar"}
        assert list(bars["Unusual season"].x) == [2026]
        assert 2020 not in [x for trace in bars.values() for x in trace.x]


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_season_months_are_named_in_a_sentence(lang, monkeypatch):
    monkeypatch.setattr(i18n, "LANG", lang)
    assert op.season_span(_crop("fig", ENTRY)) == {
        "en": {"first": "May", "last": "August"}, "tr": {"first": "mayıs", "last": "ağustos"}}[lang]


def shown(page: str, monkeypatch, lang: str, tables: dict) -> str:
    """The HTML a shared page writes for a season crop with these ``tables``."""
    from hazelnut.site import config, page_helpers

    wheat = replace(op.load_crops()["wheat"], export_view="season", season_months=(5, 6, 7, 8))
    monkeypatch.setattr(i18n, "LANG", lang)
    monkeypatch.setattr(config, "load_crops", lambda: {"wheat": wheat})
    parts = []
    monkeypatch.setattr(page_helpers, "raw_html", parts.append)
    monkeypatch.setattr(charts, "show", lambda fig: parts.append("CHART"))
    monkeypatch.setattr(op, "table", lambda slug, name, *columns: tables.get(name))
    code = "\n".join(block.split("```")[0] for block in
                     (SITE_DIR / "_shared" / f"{page}.qmd").read_text(encoding="utf-8").split("```{python}")[1:])
    exec(compile(code, page, "exec"), {"SLUG": "wheat"})
    return "".join(parts)


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_a_season_crop_s_pages_show_seasons_and_no_forecast(lang, monkeypatch):
    html = shown("outlook", monkeypatch, lang, {"season_exports": seasons(125.0)})
    text = i18n.strings(lang)
    assert html.count("CHART") == 1 and text["core.season_outlook.h1"] in html and "data-absent" in html
    assert text["core.outlook.h1"] not in html and text["core.outlook.found_none"] not in html
    html = shown("unusual-months", monkeypatch, lang, {"season_exports": seasons(10.0, "low")})
    assert html.count("CHART") == 1 and text["core.unusual_seasons.h1"] in html
    assert text["core.unusual_months.h1"] not in html


def test_no_estimate_for_a_harvest_whose_season_is_over(monkeypatch):
    estimates = pd.DataFrame({"year": range(2010, 2027), "actual": 100000.0, "estimate": 102000.0, "low": 90000.0,
                              "high": 112000.0, "average": 130000.0, "last": 80000.0})
    estimates.loc[estimates.index[-1], "actual"] = np.nan
    over = shown("outlook", monkeypatch, "en", {"season_exports": seasons(), "harvest_estimate": estimates})
    assert "The estimate for 2025 was" in over and "2026 harvest: about" not in over
    ahead = shown("outlook", monkeypatch, "en", {"season_exports": seasons().iloc[:-1], "harvest_estimate": estimates})
    assert "2026 harvest: about 102,000 t" in ahead


def new_crop_script():
    path = SITE_DIR.parent / "scripts" / "new_crop.py"
    spec = importlib.util.spec_from_file_location("new_crop", path)
    new_crop = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(new_crop)
    return new_crop


def test_new_pages_of_a_season_crop_are_titled_by_season():
    new_crop = new_crop_script()
    words = {lang: {"name": "Fig", "thing": "fig"} for lang in i18n.LANGS}
    text = new_crop.page_text("analyses/outlook", "fig", words, [], "exchange", by_season=True)
    assert 'title: "Fig: seasons and harvest"' in text and "_shared/outlook.qmd" in text
    assert 'title: "Fig: outlook"' in new_crop.page_text("analyses/outlook", "fig", words, [], "exchange")


def test_a_page_left_out_of_the_analyses_is_not_written(tmp_path, monkeypatch):
    new_crop = new_crop_script()
    wheat = new_crop.load_crops()["wheat"]
    kept = replace(wheat, analyses=("trade", "outlook"), export_view="season", season_months=(5, 6))
    monkeypatch.setattr(new_crop, "load_crops", lambda: {"wheat": kept})
    written = {path.relative_to(tmp_path / "wheat").as_posix() for path in new_crop.write_pages("wheat", tmp_path)}
    assert written == {"index.qmd", "dashboard.qmd", "explorer.qmd", "analyses/index.qmd", "analyses/trade.qmd",
                       "analyses/outlook.qmd"}
    assert "seasons and harvest" in (tmp_path / "wheat/analyses/outlook.qmd").read_text(encoding="utf-8")


@pytest.mark.parametrize("page", ["outlook", "unusual-months"])
def test_a_season_crop_s_pages_survive_a_missing_table(page, monkeypatch):
    assert i18n.strings("en")["core.no_answer"] in shown(page, monkeypatch, "en", {})


@pytest.mark.parametrize("lang, word", [("en", "production"), ("tr", "üretim")])
def test_a_season_crop_s_dashboard_card_promises_no_harvest(monkeypatch, lang, word):
    monkeypatch.setattr(i18n, "LANG", lang)
    wheat = op.load_crops()["wheat"]
    assert word in cp.explore_html(wheat).split("explorer")[0]
    season = replace(wheat, export_view="season", season_months=(5, 6, 7, 8))
    assert word not in cp.explore_html(season).split("explorer")[0]


def test_a_crop_sold_in_season_is_not_set_against_a_yearly_price():
    from hazelnut.crops.wheat.data import SPEC
    wheat = op.load_crops()["wheat"]
    assert cp.compares_harvest_with_price(wheat, SPEC)
    assert not cp.compares_harvest_with_price(replace(wheat, export_view="season", season_months=(5, 6, 7, 8)), SPEC)
