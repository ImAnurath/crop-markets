import re
from types import SimpleNamespace

import pytest
import yaml

from hazelnut.crops.hazelnut import data as hazelnut_data
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import SITE_DIR, load_crops

CROP = load_crops()["hazelnut"]


def hrefs(html):
    return re.findall(r'href="([^"]+)"', html)


def test_sheet_names_follow_the_language_after_import(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "en")
    assert list(hazelnut_data.workbook_sheets())[0] == "Prices"
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert list(hazelnut_data.workbook_sheets())[0] == "Fiyatlar"
    assert list(hazelnut_data.workbook_sheet_notes())[0] == "Fiyatlar"
    assert hazelnut_data.explorer_sheets()["Giresun"] == "Fiyatlar"


def test_crop_nav_marks_the_active_page():
    html = ph.crop_nav_html(CROP, "dashboard", depth=1)
    assert html.count('aria-current="page"') == 1
    assert re.search(r'href="\.\./hazelnut/dashboard\.qmd" aria-current="page"', html)


def test_crop_nav_links_from_an_analysis_page():
    links = hrefs(ph.crop_nav_html(CROP, "analyses", depth=2))
    assert links[:4] == ["../../hazelnut/index.qmd", "../../hazelnut/dashboard.qmd",
                         "../../hazelnut/analyses/index.qmd", "../../hazelnut/explorer.qmd"]


def test_crop_nav_ends_with_the_workbook_in_the_active_language(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    html = ph.crop_nav_html(CROP, "overview", depth=1)
    assert hrefs(html)[-1] == "../downloads/hazelnut-market-data-tr.xlsx"
    assert "Genel bakış" in html


def test_every_crop_has_a_name_in_both_languages():
    for slug in load_crops():
        for code in i18n.LANGS:
            assert i18n.strings(code)[f"crop.{slug}.name"] not in ("", i18n.TODO)


def test_a_crop_without_a_name_entry_is_an_error():
    with pytest.raises(KeyError):
        i18n.crop_name(SimpleNamespace(slug="pepper", name="Pepper"))


@pytest.mark.parametrize("lang, words", [("en", ["Crops", "Methods", "Downloads"]),
                                         ("tr", ["Ürünler", "Yöntemler", "İndirmeler"])])
def test_top_bar_has_crops_methods_downloads(lang, words):
    site = yaml.safe_load((SITE_DIR / f"_quarto-{lang}.yml").read_text(encoding="utf-8"))["website"]
    assert [i["text"] for i in site["navbar"]["right"]] == words
    assert [i["href"] for i in site["navbar"]["right"]] == ["index.qmd", "methods.qmd", "downloads.qmd"]


def test_every_crop_page_shows_its_navigation():
    for page in [p for slug in load_crops() for p in SITE_DIR.glob(f"{slug}/**/*.qmd")]:
        depth = len(page.relative_to(SITE_DIR).parts) - 1
        text = page.read_text(encoding="utf-8")
        for included in re.findall(r"include (?:\.\./)+_shared/([\w-]+\.qmd)", text):
            text += (SITE_DIR / "_shared" / included).read_text(encoding="utf-8")
        opened = depth == 2 and f'an.open_page("{page.parts[-3]}", "{page.stem}")' in text  # prints the bar
        assert opened or re.search(rf'crop_nav_html\(crop, "\w+", depth={depth}\)', text), page
