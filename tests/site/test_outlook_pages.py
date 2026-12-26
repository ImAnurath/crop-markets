"""The outlook pages say what their tables say, in both languages."""

import numpy as np
import pandas as pd
import pytest

from hazelnut.site import charts, i18n
from hazelnut.site import outlook_pages as op
from hazelnut.site.config import SITE_DIR, load_crops


def normal(flag="low"):
    return pd.DataFrame({"month": ["2026-06", "2026-07", "2026-08"], "export_t": [100.0, np.nan, 60.0],
                         "expected_t": 100.0, "low_t": 80.0, "high_t": 125.0, "flag": ["", np.nan, flag]})


def outlook(level=110.0):
    return pd.DataFrame({"month": pd.period_range("2026-09", periods=12, freq="M").astype(str), "horizon": range(1, 13),
                         "expected_t": level, "low_t": 80.0, "high_t": 150.0, "last_year_t": 100.0})


def score_table(error=0.1):
    return pd.DataFrame({"horizon": range(1, 13), "error": error, "last_year_error": 0.2, "n": 100, "covered": 0.8})


def harvest(last_actual, error=0.02):
    years = range(2010, 2027)
    d = pd.DataFrame({"year": years, "actual": 100000.0, "estimate": 100000.0 * np.exp(error), "low": 90000.0,
                      "high": 112000.0, "average": 130000.0, "last": 80000.0})
    d.loc[d.index[-1], "actual"] = last_actual
    return d


@pytest.mark.parametrize("flag, words", [("low", "unusually low: 40% below"), ("", "in their normal range")])
def test_unusual_months_follow_the_last_flag(flag, words):
    text = op.unusual_found("wheat", normal(flag))
    assert "In August 2026, flour exports were" in text and words in text
    assert f"{1 if flag else 0} of 2 months" in text


def test_unusual_list_shows_the_newest_first_and_says_when_there_are_none():
    html = op.unusual_list_html(normal(), None)
    assert "August 2026: " in html and "40%" in html and "None so far." in html


@pytest.mark.parametrize("level, words", [(110.0, "10% more"), (90.0, "10% less"), (101.0, "about the same")])
def test_outlook_compares_the_next_six_months_with_a_year_earlier(level, words):
    text = op.outlook_found("wheat", outlook(level), score_table())
    assert "from September 2026 to February 2027" in text and words in text


def test_no_outlook_is_shown_when_it_does_not_beat_last_year():
    text = op.outlook_found("wheat", outlook(), score_table(0.19))
    assert text.startswith("No export outlook is shown") and "110" not in text
    assert op.test_text(score_table(0.19)).startswith("Not clearly") and op.test_text(score_table()).startswith("Yes")


def test_harvest_text_for_the_next_year_a_known_year_and_a_failed_test():
    assert "Turkey's 2026 harvest: about 102,000 t" in op.harvest_text("olive-oil", harvest(np.nan))
    assert "the official figure so far is 101,000 t" in op.harvest_text("wheat", harvest(101000.0))
    failed = op.harvest_text("hazelnut", harvest(np.nan, error=0.25))
    assert failed.startswith("No harvest estimate is shown") and "2026 harvest" not in failed


@pytest.mark.parametrize("share, words", [(0.0, "None of 90"), (0.03, "Only 3%"), (0.3, "cannot tell it apart")])
def test_effect_is_called_clear_only_when_ordinary_gaps_are_rarely_as_big(share, words):
    text = op.effect_text(pd.Series({"gap": -0.4, "months": 12, "first_month": "2024-07", "ordinary": 90,
                                     "share_as_big": share}))
    assert "40% below" in text and words in text


def test_turkish_sentences_use_the_product_name_in_lower_case(turkish):
    assert "Şubat 2027 arasında un ihracatının" in op.outlook_found("wheat", outlook(), score_table())


def test_the_band_chart_keeps_gaps_and_marks_only_flagged_months():
    d = normal()
    fig = charts.normal_band(d["month"], d["export_t"], d["low_t"], d["high_t"], flagged=op._flagged(d))
    lines = {trace.name: trace for trace in fig.data}
    assert lines["Real figure"].y[1] is None and list(lines["Unusual month"].y) == [60.0]


def test_every_crop_has_both_pages_and_words_in_both_languages(monkeypatch):
    for slug, crop in load_crops().items():
        pages = {"unusual-months", "outlook"} - set(crop.left_out)
        assert pages <= set(crop.analyses)
        for name in pages:
            text = (SITE_DIR / slug / "analyses" / f"{name}.qmd").read_text(encoding="utf-8")
            assert f'SLUG = "{slug}"' in text and f"_shared/{name}.qmd" in text
        for lang in i18n.LANGS:
            monkeypatch.setattr(i18n, "LANG", lang)
            product = f"core.outlook.product.{crop.outlook.export}"
            for key in (product, f"core.outlook.harvest.{slug}", op.clue_key(slug)):
                assert key in i18n.strings(lang), (lang, key)


def test_turkish_charts_write_the_percent_sign_first(turkish):
    for fig in (charts.error_lines(score_table()),
                charts.normal_band(["2026-07", "2026-08"], [0.1, -0.4], [-0.1, -0.1], [0.2, 0.2], share=True)):
        assert all("%" in label and not label.endswith("%") for label in fig.layout.yaxis.ticktext)
        shown = [trace for trace in fig.data if trace.hovertemplate]
        assert shown and all("customdata" in trace.hovertemplate for trace in shown)
