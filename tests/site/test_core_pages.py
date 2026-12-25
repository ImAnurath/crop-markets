"""The sentences and blocks of the pages every store-fed crop shares."""

import pandas as pd
import pytest

from hazelnut.site import core_pages as cp
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR, load_crops

WORLD = "the Russian export price"


def test_headline_names_the_latest_month_and_the_peak():
    prices = pd.DataFrame({"month": ["2024-01", "2024-02", "2024-03"], "usd_kg": [0.486, 0.332, None]})
    assert cp.headline_subtitle(prices) == ("$0.332 per kg in February 2024. The highest month was "
                                            "January 2024, at $0.486.")


@pytest.mark.parametrize("last, words", [(1.5, "50% above"), (0.8, "20% below")])
def test_premium_sentence_follows_the_number(last, words):
    premium = pd.DataFrame({"month": ["2024-01", "2024-02", "2024-03"], "ratio": [1.2, 1.3, last]})
    text = cp.premium_subtitle(premium, WORLD)
    assert f"In March 2024 the Turkish price was {words} {WORLD}." in text
    assert "Since January 2024" in text


def test_partner_sentence_skips_the_other_bucket():
    top = pd.DataFrame({"partner": ["Other", "Iraq", "Syria", "Sudan"], "share": [0.5, 0.3, 0.15, 0.05]})
    text = cp.partners_subtitle(top, "exports", "flour", "December 2025")
    assert text == "Iraq and Syria took 45% of the flour exports in the 12 months to December 2025."


def test_imports_that_are_tiny_beside_exports():
    exports, imports = pd.DataFrame({"net_kg": [1e8]}), pd.DataFrame({"net_kg": [5e5]})
    assert cp.tiny_imports(exports, imports) and not cp.tiny_imports(imports, exports)
    assert not cp.tiny_imports(exports, None)


def test_every_photo_is_there_and_credited():
    credits = (SITE_DIR / "assets" / "CREDITS.md").read_text(encoding="utf-8")
    for slug in ("wheat", "olive-oil", "sunflower"):
        photo = cp.PHOTOS[slug]
        assert (SITE_DIR / "assets" / f"{slug}.jpg").is_file()
        assert photo.author in credits and photo.page in credits
        block = cp.hero_photo_html(load_crops()[slug])
        assert photo.author in block and photo.licence in block and photo.page in block and 'alt="' in block


def test_unit_values_keep_missing_months_open():
    units = pd.DataFrame({"month": ["2024-01", "2024-03"], "flow": ["import"] * 2, "product": ["wheat"] * 2,
                          "usd_per_kg": [0.3, 0.31]})
    s = cp.monthly_series(units[units["product"] == "wheat"], "usd_per_kg")
    assert list(s.index) == ["2024-01", "2024-02", "2024-03"] and pd.isna(s["2024-02"])


def _made(ranks):
    return pd.DataFrame({"year": range(2022, 2022 + len(ranks)), "rank": ranks})


@pytest.mark.parametrize("lang, name", [("en", "International Olive Council"), ("tr", "Uluslararası Zeytin Konseyi")])
def test_the_olive_oil_production_note_says_where_the_source_changes(monkeypatch, lang, name):
    monkeypatch.setattr(i18n, "LANG", lang)
    note = cp.production_foot("olive-oil", _made([3.0, 3.0, None, None]))
    assert name in note and "2024" in note


def test_the_production_note_is_silent_when_one_source_gives_every_year():
    plain = cp.production_foot("wheat", _made([3.0, None]))
    assert cp.production_foot("olive-oil", _made([3.0, 3.0])) == plain
    assert "Olive" not in plain


def test_production_label_without_any_crop_year_names_no_year():
    # FAOSTAT failed on the first build, so neither a figure nor a year is known.
    assert cp.production_label({"crop_year": None}, None) == "Production"


def test_production_note_holds_when_the_first_newer_figure_is_a_fall():
    note = cp.production_foot("olive-oil", _made([3.0, 3.0, 3.0, None]))
    assert "2025" in note and "jump" not in note
