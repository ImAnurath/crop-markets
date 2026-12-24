"""Methods page, "How the data is made": the pipeline, the cleaning rules and what cleaning did."""

import json
import re

from hazelnut.ingest import prices
from hazelnut.site import data_made
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.crops import crop_module

QUALITY = {"bread": {"rows": 99656, "unit_fixed": 320, "dropped": 55, "dropped_kg_share": 0.000674, "months_missing": 0},
           "durum": {"rows": 4040, "unit_fixed": 12, "dropped": 3, "dropped_kg_share": 0.0, "months_missing": 18}}


def test_the_table_shows_each_crop_s_quality_numbers(tmp_path):
    (tmp_path / "wheat").mkdir()
    (tmp_path / "wheat" / "quality.json").write_text(json.dumps(QUALITY), encoding="utf-8")
    html = data_made.quality_table_html(load_crops(), tmp_path)
    for text in ("Bread wheat", "99,656", "320", "55", "0.07%", "Durum wheat", "18"):
        assert text in html
    assert html.count("<tr>") == 3  # the head and two products; crops without a file are left out


def test_no_table_without_quality_files(tmp_path):
    assert data_made.quality_table_html(load_crops(), tmp_path) == ""


def test_the_pipeline_has_its_six_steps_in_order():
    steps = re.findall(r"<strong>(.*?)</strong>", data_made.pipeline_html())
    assert steps == ["Fetch", "Store", "Clean", "Tables", "Checks", "Pages"]


def test_the_rules_state_the_limits_the_code_uses():
    text = data_made.rules_html()
    assert prices.KEEP == (0.6, 1.67) and prices.THIN_MONTH == 3
    assert "60%" in text and "167%" in text and "fewer than 3 sales" in text


def test_the_methods_page_shows_the_section():
    page = (SITE_DIR / "methods.qmd").read_text(encoding="utf-8")
    for part in ("pipeline_html()", "rules_html()", "quality_table_html(crops", "terms_html()"):
        assert f"data_made.{part}" in page


def test_every_crop_names_every_provider_it_uses():
    needed = {"wheat": {"TOBB", "Comtrade", "FPMA", "FAOSTAT", "Open-Meteo", "Central Bank"},
              "olive-oil": {"TOBB", "Comtrade", "European Commission", "IMF", "FAOSTAT", "Olive Council", "Central Bank"},
              "sunflower": {"TOBB", "Comtrade", "FPMA", "FAOSTAT", "Central Bank"}}
    for slug, providers in needed.items():
        names = " | ".join(row[0] for row in crop_module(slug).workbook_sources())
        assert all(p in names for p in providers), (slug, names)
