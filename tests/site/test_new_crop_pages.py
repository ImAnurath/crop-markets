"""The shared pages of the crops fed from the store: seasons with gaps, events, core pages, workbook."""

import re

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from hazelnut.site import i18n, workbook
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.crops import crop_module

NEW = ["wheat", "olive-oil", "sunflower"]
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


def test_hazelnut_profile_is_unchanged():
    prices = pd.read_csv(SITE_DIR / "data" / "hazelnut" / "prices_monthly.csv")
    df = prices[["month", "season", "usd_kg"]].dropna()
    full = df.groupby("season")["usd_kg"].transform("count") == 12
    df = df[full].sort_values("month")
    dev = df["usd_kg"] / df.groupby("season")["usd_kg"].transform("mean") - 1
    expected = dev.groupby(df.groupby("season").cumcount()).mean()
    got = ph.seasonal_profile(prices)
    assert got["mean"].tolist() == pytest.approx(expected.tolist())
    assert got["month"].tolist() == [9, 10, 11, 12, 1, 2, 3, 4, 5, 6, 7, 8]


def test_small_prices_show_three_decimals():
    assert ph.fmt_price(0.332) == "$0.332" and ph.fmt_price(4.275) == "$4.28"
    assert ph.fmt_price(None) == "N/A"


def test_events_are_read_per_crop_with_a_source(tmp_path):
    f = tmp_path / "policy_events.csv"
    f.write_text("crop,start,end,event_key,source_url\nwheat,2024-06-21,2024-10-15,import_stop,https://x\n"
                 "sunflower,2022-02-24,,war_start,https://y\nwheat,2025-01-01,,no_source,\n", encoding="utf-8")
    events = ph.events_for("wheat", f)
    assert [(e.key, e.start, e.end, e.url) for e in events] == [
        ("import_stop", "2024-06-21", "2024-10-15", "https://x")]
    assert ph.events_for("sunflower", f)[0].end is None
    assert ph.events_for("wheat", tmp_path / "missing.csv") == []


@pytest.mark.parametrize("slug", NEW)
def test_every_crop_has_its_core_pages(slug):
    crop = load_crops()[slug]
    assert crop.sections == ("overview", "dashboard", "analyses", "explorer")
    assert crop.analyses[:2] == ("seasonality", "trade")
    for page in CORE_PAGES:
        text = (SITE_DIR / slug / page).read_text(encoding="utf-8")
        assert f'SLUG = "{slug}"' in text, page
        for key in ("title", "title-tr", "description", "description-tr"):
            assert re.search(rf'^{key}: ".+"$', text, re.M), f"{page}: {key}"


@pytest.mark.parametrize("slug", NEW)
def test_explorer_page_names_every_exchange_file(slug):
    mod, crop = crop_module(slug), load_crops()[slug]
    text = (SITE_DIR / slug / "explorer.qmd").read_text(encoding="utf-8")
    sheets = mod.workbook_sheets()
    assert set(mod.explorer_sheets()) == set(crop.exchanges)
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
    assert len(rows) >= 5
    for name, what, url, terms in rows:
        assert name and what and terms and url.startswith("https://")


def test_months_priced_in_few_seasons_do_not_name_the_low_or_high():
    profile = pd.DataFrame({"month": [5, 6, 9], "label": ["May", "June", "September"], "mean": [0.04, -0.1, -0.03],
                            "q25": [0, 0, 0], "q75": [0, 0, 0], "seasons": [20, 5, 21]})
    assert ph.well_covered(profile)["label"].tolist() == ["May", "September"]
