"""The crops' own analysis pages: every page exists with its words, and the charts they share."""

import re

import pandas as pd
import pytest

from hazelnut.site import analyses as an
from hazelnut.site import charts, i18n
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.page_helpers import Event

SHARED = {"seasonality", "trade", "unusual-months", "outlook"}  # one template for every crop
OWN = [(slug, name) for slug, crop in load_crops().items() for name in crop.analyses if name not in SHARED]


@pytest.mark.parametrize("slug, name", OWN)
def test_every_question_has_a_page_and_words_in_both_languages(slug, name):
    text = (SITE_DIR / slug / "analyses" / f"{name}.qmd").read_text(encoding="utf-8")
    assert re.search(r'^title-tr: ".+"$', text, re.M)
    needed = ["title", "summary", "h1"]
    if "an.open_page(" in text:  # the page helper prints the limits too
        assert f'"{slug}", "{name}"' in text
        needed.append("limits")
    for lang in i18n.LANGS:
        for key in needed:
            assert i18n.strings(lang)[f"{slug}.analyses.{name.replace('-', '_')}.{key}"], (lang, name, key)


def test_every_analysis_page_is_listed():
    for slug, crop in load_crops().items():
        pages = {p.stem for p in (SITE_DIR / slug / "analyses").glob("*.qmd")} - {"index"}
        assert pages == set(crop.analyses), slug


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


def test_the_label_of_a_marked_dot_avoids_the_others():
    crowd = pd.DataFrame({"year": [2020, 2021, 2022, 2023], "x": [0.0, 0.5, 0.5, 1.0], "y": [0.0, 0.50, 0.56, 1.0]})
    marks = charts.change_scatter(crowd, "x", "y", highlight=[2021], x_title="Rain", y_title="Yield").data[1]
    assert marks.textposition[0] != "top center"  # 2022 is just above
    alone = crowd[crowd["year"] != 2022]
    assert charts.change_scatter(alone, "x", "y", highlight=[2021], x_title="", y_title="").data[1].textposition[0] == "top center"
