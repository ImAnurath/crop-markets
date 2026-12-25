"""The nine question pages: every sentence follows its table, and every page exists."""

import re

import numpy as np
import pandas as pd
import pytest

from hazelnut.site import analyses as an
from hazelnut.site import charts, i18n
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.page_helpers import Event

PAGES = {"wheat": ("price-gap", "grain-to-flour", "rain"),
         "olive-oil": ("spain", "two-year-cycle", "export-limits"),
         "sunflower": ("europe", "oil-in-oil-out", "war-shock")}


def months(start, n):
    return pd.period_range(start, periods=n, freq="M").astype(str)


@pytest.mark.parametrize("slug, name", [(s, n) for s, names in PAGES.items() for n in names])
def test_every_question_has_a_page_and_words_in_both_languages(slug, name, monkeypatch):
    assert name in load_crops()[slug].analyses
    text = (SITE_DIR / slug / "analyses" / f"{name}.qmd").read_text(encoding="utf-8")
    assert re.search(r'^title-tr: ".+"$', text, re.M) and f'"{slug}", "{name}"' in text
    for lang in ("en", "tr"):
        monkeypatch.setattr(i18n, "LANG", lang)
        for key in ("title", "summary", "h1", "limits"):
            assert i18n.has(f"{slug}.analyses.{name.replace('-', '_')}.{key}"), (lang, name, key)


def test_price_gap_names_the_extreme_years():
    premium = pd.DataFrame({"month": months("2020-01", 36), "ratio": [1.2] * 12 + [0.9] * 12 + [1.5] * 12})
    text = an.price_gap_found(premium)
    assert "December 2022" in text and "50% more" in text
    assert "10% below in 2021" in text and "50% above in 2022" in text


def test_price_gap_in_turkish_says_higher_and_lower(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    premium = pd.DataFrame({"month": months("2020-01", 36), "ratio": [1.2] * 12 + [0.9] * 12 + [1.5] * 12})
    text = an.price_gap_found(premium)
    assert "2021 yılında %10 daha düşüktü, 2022 yılında %50 daha yüksekti." in text


def test_grain_to_flour_uses_the_last_year_with_both_numbers():
    milling = pd.DataFrame({"year": [2023, 2024], "wheat_import_t": [10e6, np.nan],
                            "flour_wheat_equiv_t": [4e6, 5e6]})
    text = an.grain_to_flour_found(milling)
    assert "2023" in text and "40%" in text and "2024" not in text


def test_rain_states_the_shared_part_of_the_variation():
    d = pd.DataFrame({"year": range(2001, 2007), "rain_mm": [300, 320, 340, 360, 380, 400],
                      "yield_vs_trend": [-.1, -.05, -.02, .02, .05, .1]})
    text = an.rain_found(d)
    r = d["rain_mm"].corr(d["yield_vs_trend"])
    assert f"{r * r:.0%}" in text and "6 harvests" in text


@pytest.mark.parametrize("last, word", [(0.236, "dearer"), (-0.2, "cheaper")])
def test_spain_sentence_follows_the_sign(last, word):
    gap = pd.DataFrame({"month": months("2024-01", 4), "gap_pct": [0.1, np.nan, -0.1, last]})
    text = an.spain_found(gap)
    assert f"{abs(last):.0%} {word}" in text and "3 months" in text


def test_cycle_sentence_depends_on_the_strength():
    even = pd.DataFrame({"year": range(2000, 2012), "olives_t": [10, 20] * 6, "season_avg_usd": [4.0, 3.0] * 6})
    even["change_pct"] = even["olives_t"].pct_change()
    assert "usually followed by" in an.cycle_found(even)
    flat = even.assign(olives_t=range(10, 22))
    flat["change_pct"] = [0.1, 0.1, -0.2, -0.2, 0.1, 0.1, -0.2, -0.2, 0.1, 0.1, -0.2, -0.2]
    assert "usually followed by" not in an.cycle_found(flat)


def test_export_limits_compare_twelve_months_each_side():
    t = pd.DataFrame({"month": months("2022-08", 24), "export_t": [100.0] * 12 + [50.0] * 12,
                      "gap_pct": [0.1] * 12 + [-0.3] * 12})
    text = an.export_limits_found(t, "2023-08-01")
    assert "600 t" in text and "1,200 t" in text and "−50%" in text and "+10%" in text and "−30%" in text
    assert an.export_limits_found(t.iloc[:20], "2023-08-01") is None  # not twelve months yet


def test_europe_measures_monthly_changes():
    level = np.cumprod(1 + np.tile([0.05, -0.03, 0.02, -0.04], 9))
    d = pd.DataFrame({"month": months("2020-01", 36), "local_usd": level, "world_usd": level / 1.1, "ratio": 1.1})
    assert an.change_correlation(d) == pytest.approx(1.0)
    assert "move together closely" in an.europe_found(d) and "1.10" in an.europe_found(d)


def test_changes_are_not_measured_across_a_gap():
    d = pd.DataFrame({"month": ["2020-01", "2020-02", "2020-06"], "local_usd": [1.0, 1.1, 9.0],
                      "world_usd": [1.0, 1.1, 1.0]})
    assert len(an.monthly_changes(d)) == 1


def test_oil_sentence_names_both_partners():
    flows = pd.DataFrame({"year": [2023, 2024], "imported_t": [900.0, 1000.0], "exported_t": [600.0, 700.0],
                          "export_import_ratio": [0.67, 0.7]})
    partners = pd.DataFrame({"flow": ["import", "import", "export"], "partner": ["Ukraine", "Other", "Iraq"],
                             "share": [0.4, 0.6, 0.5]})
    text = an.oil_found(flows, partners)
    assert "2024" in text and "70%" in text and "Ukraine" in text and "Iraq" in text


def test_war_shock_measures_from_the_month_before():
    p = pd.DataFrame({"month": months("2022-01", 8), "usd_kg": [.6, .7, .9, .8, .7, np.nan, .5, .4]})
    text = an.war_found(p, "2022-02-24")
    assert "50%" in text and "March 2022" in text and "July 2022" in text


def test_event_list_links_every_source():
    html = an.events_html([Event("k", "2024-06-21", "2024-10-15", "https://x.example/a?b=1&c=2", "Stop & go")])
    assert 'href="https://x.example/a?b=1&amp;c=2"' in html and "Stop &amp; go" in html
    assert "21 June 2024" in html and "15 October 2024" in html


def test_yearly_lines_keep_missing_years_open():
    fig = charts.yearly_lines(pd.DataFrame({"year": [2005, 2006, 2008], "a": [1.0, None, 3.0]}), {"a": "Wheat"})
    assert list(fig.data[0].x) == [2005, 2006, 2007, 2008] and list(fig.data[0].y) == [1.0, None, None, 3.0]


def test_change_scatter_marks_the_named_years():
    d = pd.DataFrame({"year": [2021, 2022, 2023], "x": [1.0, 2.0, None], "y": [-0.1, 0.1, 0.2]})
    fig = charts.change_scatter(d, "x", "y", highlight=[2021], x_title="Rain", y_title="Yield")
    assert list(fig.data[0].x) == [2.0] and list(fig.data[1].text) == ["2021"]


def test_monthly_bars_and_gap_line_can_carry_events():
    e = [Event("k", "2024-02-01", None, "https://x", "Stop")]
    bars = charts.monthly_bars(["2024-01", "2024-03"], [5.0, 6.0], events=e)
    assert bars.layout.shapes[0].x0 == "2024-02-01" and list(bars.data[0].y) == [5.0, 6.0]
    gap = charts.gap_line(["2024-01", "2024-03"], [0.1, 0.2], 0.15, events=e)
    assert [s.x0 for s in gap.layout.shapes][-1] == "2024-02-01"


def test_share_lines_take_quarters():
    fig = charts.share_lines(pd.DataFrame({"Ukraine": [0.5, 0.2]}, index=["2021Q4", "2022Q1"]))
    assert list(fig.data[0].x) == ["2021Q4", "2022Q1"]


def test_one_low_month_is_not_a_return():
    # Sunflower 2022: May fell below January on one exchange, June was back up, August stayed down.
    p = pd.DataFrame({"month": months("2022-01", 9), "usd_kg": [.689, .697, .995, .903, .686, .776, np.nan, .662, .586]})
    assert "August 2022" in an.war_found(p, "2022-02-24")
