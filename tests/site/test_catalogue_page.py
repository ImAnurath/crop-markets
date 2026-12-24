"""The catalogue table on the home page and the parts of the compare page, as HTML."""

import json
import re

import pytest

from hazelnut.site import catalogue_page as page
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR, load_crops

CROPS = load_crops()
MONTHS = ["2026-09", "2026-10", "2026-11"]


def entry(slug="wheat", **changes):
    return {
        "slug": slug, "group": CROPS[slug].group, "as_of": "2026-11",
        "price": {"try": 1234.5, "usd": 0.3423, "eur": 1.5},
        "change_1y": {"try": 0.1234, "usd": -0.035, "eur": None},
        "spark": {"months": MONTHS, "try": [1.0, None, 3.0], "usd": [1.0, 2.0, 3.0], "eur": [None] * 3},
        "role": {"key": "flour_exporter", "rank": 1, "year": 2024},
        "top_buyer": {"partner": "Iraq", "share": 0.442},
        "production": {"t": 24750000.0, "year": 2026, "estimate": True},
        **changes,
    }


EMPTY = dict(price={"try": None, "usd": None, "eur": None}, change_1y={"try": None, "usd": None, "eur": None},
             role=None, top_buyer=None, production=None)


@pytest.fixture
def turkish(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<script.*?</script>", "", html, flags=re.S)))


def data(html):
    return json.loads(re.search(r'<script type="application/json"[^>]*>(.*?)</script>', html, re.S)[1])


def test_the_table_has_every_fact_without_javascript():
    html = page.catalogue_html([entry()], CROPS)
    assert 'href="wheat/index.qmd"' in html and 'href="/' not in html
    words = text(html)
    for fact in ("Wheat + flour", "Cereals", "1,234.50 TL", "+12.3%", "1st flour exporter, 2024", "Iraq (44%)",
                 "24,750,000 t (2026, estimate)", "November 2026"):
        assert fact in words, fact


def test_the_table_in_turkish(turkish):
    words = text(page.catalogue_html([entry()], CROPS))
    for fact in ("Buğday + un", "Tahıllar", "1.234,50 TL", "+%12,3", "Un ihracatında 1. sırada, 2024", "Irak (%44)",
                 "24.750.000 t (2026, tahmin)", "Kasım 2026"):
        assert fact in words, fact


def test_missing_values_show_na():
    html = page.catalogue_html([entry(**EMPTY)], CROPS)
    assert len(re.findall(r"<td[^>]*>N/A</td>", html)) == 5
    assert not re.search(r"\b(nan|None|null)\b", text(html))
    assert "Iraq (N/A)" in text(page.catalogue_html([entry(top_buyer={"partner": "Iraq", "share": None})], CROPS))


def test_controls_wait_for_the_script_and_are_real_buttons():
    html = page.catalogue_html([entry(), entry("sunflower")], CROPS)
    assert re.search(r'<div class="cat-tools" hidden>', html)
    assert re.findall(r'<button type="button" data-group="(\w+)" aria-pressed="(\w+)">', html) == [
        ("all", "true"), ("cereals", "false"), ("oils", "false")]
    assert re.findall(r'<button type="button" data-cur="(\w+)" aria-pressed="(\w+)">', html) == [
        ("try", "true"), ("usd", "false"), ("eur", "false")]
    picks = re.findall(r'<td class="pick"[^>]*>', html)
    assert len(picks) == 2 and all("hidden" in p for p in picks)
    assert 'aria-label="Select Sunflower to compare"' in html


def test_the_sparkline_breaks_at_a_gap():
    line = page.spark_path([1.0, None, 3.0, 4.0])
    assert line["d"].count("M") == 2
    assert line["end"].startswith("M")
    assert page.spark_path([None, None]) == {"d": "", "end": ""}
    flat = page.spark_path([2.0, 2.0])
    assert "nan" not in flat["d"].lower() and flat["d"].count("L") == 1


def test_the_page_data_is_what_the_script_needs():
    out = data(page.catalogue_html([entry(), entry("sunflower", **EMPTY)], CROPS))
    assert out["words"]["locale"] == "en-US" and out["words"]["na"] == "N/A"
    row = out["rows"][0]
    assert row["slug"] == "wheat" and row["name"] == "Wheat + flour" and row["group"] == "cereals"
    assert row["price"]["usd"] == 0.3423 and row["change"]["eur"] is None and row["rank"] == 1
    assert out["rows"][1]["rank"] is None and out["rows"][1]["buyer"] is None and out["rows"][1]["production"] is None


def test_text_cannot_close_the_data_block():
    html = page.catalogue_html([entry(top_buyer={"partner": "</script><b>x", "share": 0.1})], CROPS)
    assert "</script><b>" not in html and html.count("</script>") == html.count("<script")


@pytest.mark.parametrize("n, text_", [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (12, "12th"),
                                      (21, "21st"), (113, "113th")])
def test_english_ordinals(n, text_):
    assert page.ordinal(n) == text_


def test_every_group_and_role_has_a_name():
    import pandas as pd

    from hazelnut.site.config import GROUPS, REPO_ROOT

    for group in GROUPS:
        assert i18n.t(f"catalogue.group.{group}")
    for role in pd.read_csv(REPO_ROOT / "data" / "manual" / "turkey_roles.csv")["role"].unique():
        assert "{rank}" in i18n.t(f"catalogue.role.{role}")


def test_compare_shows_all_crops_without_javascript_and_marks_estimates():
    html = page.compare_html([entry(), entry("sunflower")], CROPS)
    assert "<noscript>" in html and "24,750,000 t (2026, estimate)" in text(html)
    assert re.findall(r'<button type="button" data-crop="([\w-]+)" aria-pressed="false">', html) == ["wheat", "sunflower"]
    assert 'data-prices="data/catalogue_prices.csv"' in html  # relative: the Turkish tree has its own copy
    assert 'role="status"' in html


def test_compare_has_words_for_every_problem():
    words = [d for d in map(json.loads, re.findall(r'<script type="application/json"[^>]*>(.*?)</script>',
             page.compare_html([entry()], CROPS), re.S)) if "words" in d][0]["words"]
    assert {"pick_two", "unknown_crop", "too_many", "no_common_month", "failed"} <= set(words["problem"])


def test_the_price_file_is_a_published_resource():
    import yaml

    quarto = yaml.safe_load((SITE_DIR / "_quarto.yml").read_text(encoding="utf-8"))
    assert "/data/**" in quarto["project"]["resources"]


def test_no_words_in_the_page_script():
    """The script's strings are selectors, codes and markup names; sentences come from the page."""
    script = (SITE_DIR / "assets" / "catalogue-page.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/|//[^\n]*", "", script, flags=re.S)
    literals = re.findall(r'"([^"\n]*)"', code)
    assert not [s for s in literals if re.search(r"[A-Z][a-z]+ [a-z]+ [a-z]+", s)]
