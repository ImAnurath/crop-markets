"""The optional texts a crop can add to the shared pages, and what the pages say without them."""
import numpy as np
import pandas as pd
import pytest

from hazelnut.site import catalogue_page, charts, i18n, price_words
from hazelnut.site import core_pages as cp
from hazelnut.site import outlook_pages as op
from hazelnut.site.config import load_crops
from hazelnut.site.crops import crop_module

WHEAT = load_crops()["wheat"]


@pytest.fixture
def own(monkeypatch):
    """Adds texts to every language as if a crop had written them."""
    real = i18n.strings

    def add(texts):
        monkeypatch.setattr(i18n, "strings", lambda code: {**real(code), **texts})
    return add


def test_a_crop_can_name_its_harvest(own):
    production = pd.DataFrame({"year": [2025, 2026], "estimate": [False, True], "production_t": [1.0, 2.0], "rank": [1, 1]})
    stats, newest = {"crop_year": 2026}, {"t": 750000, "year": 2025, "estimate": False}
    assert cp.production_label(stats, production, "wheat") == "Production, 2026 (estimate)"
    assert catalogue_page.production_text(newest, "wheat") == "750,000 t (2025)"
    assert "The harvest here" not in cp.production_foot("wheat", production)
    own({"wheat.page.harvest": "seed cotton"})
    assert cp.production_label(stats, production, "wheat") == "Production of seed cotton, 2026 (estimate)"
    assert catalogue_page.production_text(newest, "wheat") == "750,000 t of seed cotton (2025)"
    assert cp.production_foot("wheat", production).endswith("The harvest here is seed cotton.")


def test_a_named_harvest_in_turkish(own, turkish):
    own({"wheat.page.harvest": "yaş kayısı"})
    assert cp.production_label({"crop_year": 2025}, None, "wheat") == "Yaş kayısı üretimi, 2025"


def test_a_crop_can_name_its_world_price_and_add_notes(own):
    spec = crop_module("wheat").SPEC
    assert cp.premium_title("wheat", "exchange") == "Turkish price against the world price"
    before = price_words.chart_foot(spec, None, WHEAT)
    assert cp.own_text("wheat", "outlook.note") is None
    own({"wheat.page.world_price": "US price", "wheat.dashboard.price_note": "Lint only.", "wheat.outlook.note": "Own."})
    assert cp.premium_title("wheat", "exchange") == "The Turkish price against the US price"
    assert price_words.chart_foot(spec, None, WHEAT) == before + " Lint only."
    assert cp.own_text("wheat", "outlook.note") == "Own."


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_a_crop_without_a_harvest_is_not_promised_one(monkeypatch, lang):
    monkeypatch.setattr(i18n, "LANG", lang)
    word = {"en": "production", "tr": "üretim"}[lang]
    assert word in cp.explore_html(WHEAT) and word in cp.explorer_lede_html(WHEAT)
    summary = cp.analysis_summary("core.outlook", WHEAT)
    monkeypatch.setattr(cp, "has_harvest", lambda crop: False)
    assert word not in cp.explore_html(WHEAT).split("methods")[0] and word not in cp.explorer_lede_html(WHEAT)
    assert cp.analysis_summary("core.outlook", WHEAT) != summary


def test_goods_without_a_turkish_form_use_the_turkish_product(monkeypatch, turkish):
    texts = {"en": {"crop_data.goods.x": "raisins", "crop_data.product.x": "raisin"}, "tr": {"crop_data.product.x": "kuru üzüm"}}
    monkeypatch.setattr(i18n, "strings", lambda code: texts[code])
    assert cp.goods("x") == "kuru üzüm"


def test_the_harvest_before_is_known_only_from_its_own_row():
    production = pd.DataFrame({"year": [2024, 2025], "production_t": [np.nan, 5.0]})
    assert not cp.year_before({"crop_year": 2025}, production) and cp.year_before({"crop_year": 2026}, production)
    assert not cp.year_before({"crop_year": 2025}, None)


# --- seasonality ---------------------------------------------------------------------------

def seasons(n, held):
    """``n`` seasons from September; October is above May in ``held`` of them, and on average."""
    rows = []
    for s in range(n):
        months = pd.period_range(f"{2000 + s}-09", periods=12, freq="M").astype(str)
        high, low = (1.4, 0.8) if s < held else (0.99, 1.0)
        rows += [(m, s, high if m[5:] == "10" else low if m[5:] == "05" else 1.05) for m in months]
    return pd.DataFrame(rows, columns=["month", "season", "usd_kg"])


@pytest.mark.parametrize("n, held, start, end", [
    (20, 19, "Yes, there is a clear pattern.", "October was above May in 19 of 20 seasons."),
    (20, 13, "Only weakly.", "But October was above May in only 13 of 20 seasons."),
    (3, 3, "There are too few seasons to tell.", "October was above May in 3 of 3 seasons.")])
def test_seasonality_answers_its_question_and_counts_the_seasons(n, held, start, end):
    from hazelnut.site import page_helpers as ph
    prices = seasons(n, held)
    text = cp.seasonality_found(prices, ph.seasonal_profile(prices), WHEAT, "exchange")
    assert text.startswith(start) and text.endswith(end)


# --- outlook ---------------------------------------------------------------------------------

def test_equal_misses_are_not_set_against_each_other():
    test = pd.DataFrame({"horizon": range(1, 13), "error": 0.12, "last_year_error": 0.12})
    assert "no better than" in op.test_text(test) and "against" not in op.test_text(test)
    d = pd.DataFrame({"year": range(2010, 2020), "actual": 100.0, "estimate": 110.0, "average": 110.0, "last": 130.0})
    assert "no better than" in op.harvest_text("wheat", d)


def test_a_harvest_tested_on_few_years_shows_no_score():
    d = pd.DataFrame({"year": range(2020, 2024), "actual": 100.0, "estimate": 101.0, "average": 130.0, "last": 130.0})
    assert op.harvest_text("wheat", d) == i18n.t("core.outlook.harvest_few")


def test_several_events_of_one_product_each_get_a_chart_and_a_sentence(monkeypatch):
    effects = pd.DataFrame({"event_key": ["a", "b"], "flow": "export", "product": "flour", "first_month": ["2020-01", "2024-07"],
                            "months": 12, "gap": [-0.3, 0.2], "ordinary": 90, "share_as_big": 0.0})
    monkeypatch.setattr(op, "table", lambda *a: effects)
    monkeypatch.setattr(op, "effect_band", lambda *a: pd.DataFrame(
        {c: ["2020-01"] if c == "month" else [1.0] for c in ("month", "actual_t", "low_t", "high_t", "expected_t")}))
    monkeypatch.setattr(op, "t", lambda key, **kw: key if key.startswith("event.") else i18n.t(key, **kw))
    shown = []
    monkeypatch.setattr(op.cp, "panel", lambda title, *a: shown.append(title))
    op.effect_panel("wheat", "export", "flour", "Flour")
    assert shown == ["Flour (event.a)", "Flour (event.b)"]
    op.effect_panel("wheat", "export", "flour", "Flour", event="b")
    assert shown[2:] == ["Flour"]
    found = op.effects_found("wheat")
    assert "January 2020" in found and "July 2024" in found


# --- charts ----------------------------------------------------------------------------------

def test_yearly_lines_ignore_columns_they_do_not_draw():
    df = pd.DataFrame({"year": [2020, 2022], "tonnes": [1.0, 2.0], "source": ["FAO", "TÜİK"]})
    assert list(charts.yearly_lines(df, {"tonnes": "Harvest"}).data[0].y) == [1.0, None, 2.0]


def test_price_lines_have_a_legend_only_beside_another_line():
    months = pd.period_range("2024-01", periods=24, freq="M").astype(str)
    prices = pd.DataFrame({"month": months, "try_kg": 10.0, "usd_kg": 1.0, "eur_kg": 0.9, "usd_try": 10.0})
    world = prices[["month", "usd_kg", "eur_kg"]]
    assert not charts.price_lines(prices).layout.showlegend
    fig = charts.price_lines(prices, world=world, world_name="World")
    assert fig.layout.showlegend and fig.layout.legend.y < 0  # below the plot: the buttons are above it
    assert fig.layout.height > charts.price_lines(prices).layout.height


def test_a_wrapped_name_keeps_its_space():
    assert charts._wrapped("Birleşik Krallık") == "Birleşik <br>Krallık"
