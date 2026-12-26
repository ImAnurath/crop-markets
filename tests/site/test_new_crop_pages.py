"""The shared pages of the crops fed from the store: seasons with gaps, events, core pages, workbook."""

import re

import numpy as np
import pandas as pd
import pytest
import yaml
from openpyxl import load_workbook

from hazelnut.site import i18n, workbook
from hazelnut.site import core_pages as cp
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import REPO_ROOT, SITE_DIR, load_crops
from hazelnut.site.crops import crop_module
from hazelnut.site.price_words import chart_foot, exchange_words, farm_name, line_name

# The crops whose pages are the shared ones and whose tables come from the store.
NEW = [slug for slug in load_crops() if hasattr(crop_module(slug), "SPEC")]
CORE_PAGES = ["index.qmd", "dashboard.qmd", "explorer.qmd", "analyses/index.qmd",
              "analyses/seasonality.qmd", "analyses/trade.qmd"]


def seasons_frame(missing=()):
    months = pd.period_range("2018-09", "2021-08", freq="M")
    price = [1.0 + (m.month % 12) / 100 for m in months]
    df = pd.DataFrame({"month": months.astype(str), "usd_kg": price,
                       "season": [f"{(m.year if m.month >= 9 else m.year - 1)}" for m in months]})
    df.loc[df["month"].str[5:].astype(int).isin(missing), "usd_kg"] = np.nan
    return df


def test_seasonal_profile_with_off_season_gaps():
    p = ph.seasonal_profile(seasons_frame(missing=[6]), start=9, gap_months=(4, 5, 6, 7))
    assert p["month"].tolist() == [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8]
    june = p[p["month"] == 6].iloc[0]
    assert june["label"] == "June" and np.isnan(june["mean"]) and june["seasons"] == 0
    assert p.loc[p["month"] != 6, "seasons"].eq(3).all()


def test_a_season_missing_a_month_outside_the_gap_months_does_not_count():
    df = seasons_frame()
    df.loc[df["month"] == "2019-10", "usd_kg"] = np.nan
    assert ph.seasonal_profile(df, start=9, gap_months=(4, 5, 6, 7))["seasons"].max() == 2


def test_small_prices_show_three_decimals():
    assert ph.fmt_price(0.332) == "$0.332" and ph.fmt_price(4.275) == "$4.28"
    assert ph.fmt_price(None) == "N/A"


def priced_seasons(crop) -> int:
    """How many seasons the seasonality page could average, from the crop's prices."""
    prices = pd.read_csv(SITE_DIR / "data" / crop.slug / "prices_monthly.csv")
    profile = ph.seasonal_profile(prices, start=crop.season_start, gap_months=crop.gap_months)
    return 0 if profile.empty else int(profile["seasons"].max())


def test_few_priced_seasons_are_counted_from_the_data():
    crops = load_crops()
    assert priced_seasons(crops["pistachio"]) < 8 <= priced_seasons(crops["wheat"])


@pytest.mark.parametrize("slug", NEW)
def test_only_crops_with_the_seasonality_page_link_to_it(slug):
    linked = [p for p in (SITE_DIR / slug).rglob("*.qmd") if "seasonality.qmd" in p.read_text(encoding="utf-8")]
    assert "seasonality" in load_crops()[slug].analyses or not linked


@pytest.mark.parametrize("slug", NEW)
def test_every_crop_has_its_core_pages(slug):
    crop = load_crops()[slug]
    assert crop.sections == ("overview", "dashboard", "analyses", "explorer")
    every_month = "seasonality" in crop.analyses  # a crop with an export season or few priced seasons may drop it
    assert every_month or crop.season_months or "seasonality" in crop.left_out or priced_seasons(crop) < 8
    assert crop.analyses[:2] == ("seasonality", "trade") or crop.analyses[0] == "trade"
    for page in CORE_PAGES if every_month else [p for p in CORE_PAGES if "seasonality" not in p]:
        text = (SITE_DIR / slug / page).read_text(encoding="utf-8")
        assert f'SLUG = "{slug}"' in text, page
        for key in ("title", "title-tr", "description", "description-tr"):
            assert re.search(rf'^{key}: ".+"$', text, re.M), f"{page}: {key}"


@pytest.mark.parametrize("slug", NEW)
def test_explorer_page_names_every_price_file(slug):
    """One choice per exchange, or the one price of a crop without exchanges; then the farm price if it has one."""
    mod, crop = crop_module(slug), load_crops()[slug]
    text = (SITE_DIR / slug / "explorer.qmd").read_text(encoding="utf-8")
    sheets = mod.workbook_sheets()
    spec = mod.SPEC
    choices = [*crop.exchanges] or [line_name(spec)]
    if spec.farm:
        choices.append(farm_name(spec.farm))
    assert list(mod.explorer_sheets()) == choices
    for name in mod.explorer_sheets().values():
        path = f"../data/{slug}/{sheets[name][0]}"
        assert text.count(f'"{path}"') == 2, path  # the key and the literal FileAttachment path


@pytest.mark.parametrize("lang", ["en", "tr"])
@pytest.mark.parametrize("slug", NEW)
def test_workbook_builds_for_every_crop_in_both_languages(slug, lang, tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "LANG", lang)
    data = tmp_path / slug
    data.mkdir()
    pd.DataFrame({"month": ["2026-10"], "season": ["2026/27"], "try_kg": [16.9], "usd_kg": [0.33],
                  "exchanges": [3]}).to_csv(data / "prices_monthly.csv", index=False)
    crop = load_crops()[slug]
    book = load_workbook(workbook.build_workbook(data, tmp_path / "b.xlsx", crop))
    names = list(workbook.sheet_notes(slug))
    assert book.sheetnames[1:] == names
    assert t_scoreboard() not in names  # no forecasts for the new crops
    prices = book[names[0]]
    assert prices["C2"].value == 16.9 and prices["D2"].number_format == "0.000"
    assert set(crop.exchanges) <= set(names)


def t_scoreboard():
    return i18n.t("workbook.sheet.scoreboard")


@pytest.mark.parametrize("slug", NEW)
def test_sources_name_a_provider_and_its_terms(slug):
    rows = crop_module(slug).workbook_sources()
    assert len(rows) >= (5 if cp.has_harvest(load_crops()[slug]) else 3)  # without a harvest, no harvest sources
    for name, what, url, terms in rows:
        assert name and what and terms and url.startswith("https://")


def test_months_priced_in_few_seasons_do_not_name_the_low_or_high():
    profile = pd.DataFrame({"month": [5, 6, 9], "label": ["May", "June", "September"], "mean": [0.04, -0.1, -0.03],
                            "q25": [0, 0, 0], "q75": [0, 0, 0], "seasons": [20, 5, 21]})
    assert ph.well_covered(profile)["label"].tolist() == ["May", "September"]


@pytest.mark.committed_data
@pytest.mark.parametrize("slug", [s for s in NEW if len(load_crops()[s].exchanges) == 1])
def test_a_crop_with_one_exchange_really_has_one(slug):
    """Its pages say "the price at the ... exchange", so no month may be a median of several."""
    assert pd.read_csv(SITE_DIR / "data" / slug / "prices_monthly.csv")["exchanges"].max() == 1


def test_words_for_one_exchange_and_for_no_world_price():
    crop = load_crops()["pistachio"]
    assert crop.exchanges == ("Gaziantep",)
    assert exchange_words("core.price.exchange.title", crop) == "Price at the Gaziantep exchange"
    assert "median" not in chart_foot(crop_module("pistachio").SPEC, crop=crop)
    assert "abroad" not in cp.explore_html(crop).lower() and "abroad" in cp.explore_html(load_crops()["wheat"]).lower()


def test_goods_have_a_plural_where_the_language_needs_one(monkeypatch):
    assert cp.goods("chickpea") == "chickpeas" and cp.goods("tomato_paste") == "tomato paste"
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert cp.goods("chickpea") == "nohut"


def test_second_export_ranks_the_latest_year_or_12_months():
    rows = [("export", "paste", p, y, w) for y in (2024, 2025) for p, w in (("World", 100.0), ("Iraq", 60.0), ("Japan", 40.0))]
    trade = pd.DataFrame(rows, columns=["flow", "product", "partner", "year", "net_kg"]).assign(usd=1.0)
    top, when, end = cp.latest_partners(trade, "paste")
    assert (when, end) == ("2025", "_year") and top["partner"].tolist() == ["Iraq", "Japan"]
    assert cp.latest_partners(trade, "fresh") is None and cp.latest_partners(None, "paste") is None


def test_the_exports_title_names_the_product_of_a_crop_with_several():
    assert cp.exports_title(crop_module("pistachio").SPEC) == "Where the pistachio kernel exports go"
    assert cp.exports_title(crop_module("chickpea").SPEC) == "Where the exports go"


@pytest.mark.parametrize("path", [p for p in REPO_ROOT.glob("src/hazelnut/crops/*/*.yml")] + [*(SITE_DIR / "i18n").glob("*.yml")],
                         ids=lambda p: f"{p.parent.name}/{p.name}")
def test_no_text_file_has_a_key_twice(path):
    """YAML keeps the last one without a word."""
    def walk(node):
        if isinstance(node, yaml.MappingNode):
            keys = [k.value for k, _ in node.value]
            assert len(keys) == len(set(keys)), sorted({k for k in keys if keys.count(k) > 1})
            for _, value in node.value:
                walk(value)
    walk(yaml.compose(path.read_text(encoding="utf-8")))


def test_no_harvest_change_across_two_sources_that_count_differently():
    years = list(range(2018, 2026))
    seasons = [f"{y}/{y - 1999}" for y in years]
    production = pd.DataFrame({"year": years, "season": seasons, "production_t": range(100, 108), "season_avg_usd": 1.0,
                               "rank": [3.0] * 6 + [None] * 2})
    prices = pd.DataFrame([{"month": str(m), "season": s, "usd_kg": 1.0} for y, s in zip(years, seasons)
                           for m in pd.period_range(f"{y}-09", periods=12, freq="M")])
    assert 2024 not in set(cp.harvest_changes("olive-oil", production, prices)["year"])
    assert 2024 in set(cp.harvest_changes("wheat", production, prices)["year"])
