import numpy as np
import pandas as pd
import pytest

from hazelnut.crops.olive_oil import analyses as own
from hazelnut.crops.olive_oil import data as olive_oil_data
from hazelnut.site import core_pages as cp
from hazelnut.site import i18n


def build(name, tables):
    return olive_oil_data.BUILDERS[name][0](tables)


def price(month, eur):
    """One day of trading at ``eur`` per kg (2 lira to the euro)."""
    lira = eur * 2.0
    return {"date": f"{month}-10", "exchange": "EDREMIT", "price_min": lira, "price_max": lira, "price_avg": lira,
            "quantity_kg": 1000.0, "trades": 1, "value_try": lira * 1000, "product": "extra_virgin", "code": "1", "n": 1}


def spain(month, eur, series="jaen_ev"):
    return {"date": month, "series": series, "currency": "EUR", "value": eur, "unit": "kg"}


def olives(by_year):
    return pd.DataFrame([{"area_code": 223, "area": "Türkiye", "item": "Olives", "element": "Production", "year": y,
                          "unit": "t", "value": v} for y, v in by_year.items()])


@pytest.fixture
def tables():
    months = pd.period_range("2005-01", "2006-12", freq="M").astype(str)
    return {
        "tobb": pd.DataFrame([price("2005-01", 3.0), price("2005-02", 5.0), price("2005-04", 4.0),
                              price("2005-05", 4.0), price("2005-11", 2.0)]),
        "world": pd.DataFrame([spain("2005-01", 4.0), spain("2005-02", 4.0), spain("2005-03", 4.0),
                               spain("2005-05", 4.0), spain("2005-04", 9.0, "other")]),
        "fx_daily": pd.DataFrame({"date": [f"{m}-01" for m in months], "eur_try": 2.0, "eur_usd": 1.25, "usd_try": 1.6}),
        "comtrade": pd.DataFrame([
            {"date": m, "flow": f, "hs_code": "1509", "partner": p, "net_kg": kg, "usd": 1.0} for m, f, p, kg in [
                ("2005-01", "X", 0, 5000.0), ("2005-01", "X", 842, 5000.0), ("2005-01", "M", 0, 7000.0),
                ("2005-02", "X", 0, 6000.0), ("2005-04", "X", 0, 8000.0)]]),
        "partners": pd.DataFrame({"partner": [0, 842], "name": ["World", "USA"]}),
    }


def test_gap_is_negative_when_turkey_is_cheaper(tables):
    g = build("spain_gap", tables)
    assert list(g.columns) == ["month", "tr_eur_kg", "es_eur_kg", "gap_pct"]
    g = g.set_index("month")
    assert g.loc["2005-01"].tolist() == pytest.approx([3.0, 4.0, -0.25])
    assert g.loc["2005-02", "gap_pct"] == pytest.approx(0.25)


def test_gap_is_empty_when_either_side_is_missing(tables):
    g = build("spain_gap", tables).set_index("month")
    assert np.isnan(g.loc["2005-03", "tr_eur_kg"]) and g.loc["2005-03", "es_eur_kg"] == 4.0
    assert g.loc["2005-04", "tr_eur_kg"] == 4.0 and np.isnan(g.loc["2005-04", "es_eur_kg"])
    assert g.loc[["2005-03", "2005-04"], "gap_pct"].isna().all()


def test_export_events_show_world_exports_beside_the_gap(tables):
    e = build("export_events", tables)
    assert list(e.columns) == ["month", "export_t", "gap_pct"]
    assert e["month"].tolist() == ["2005-01", "2005-02", "2005-03", "2005-04"]
    # March has no trade data and April no Spanish price: both stay empty.
    assert e["export_t"].tolist() == pytest.approx([5.0, 6.0, np.nan, 8.0], nan_ok=True)
    assert e["gap_pct"].tolist() == pytest.approx([-0.25, 0.25, np.nan, np.nan], nan_ok=True)


def test_bearing_has_yearly_changes_and_the_season_price(tables):
    tables["faostat_crops"] = olives({2003: 100.0, 2004: 150.0, 2005: 75.0})
    # Newer national figures are oil, not olives.
    tables["recent_production"] = pd.DataFrame([{"crop": "olive-oil", "year": 2006, "production_t": 9.0, "stage": "final"}])
    b = build("bearing", tables)
    assert list(b.columns) == ["year", "olives_t", "change_pct", "season_avg_usd"]
    assert b["year"].tolist() == [2003, 2004, 2005] and b["olives_t"].tolist() == [100.0, 150.0, 75.0]
    assert b["change_pct"].tolist() == pytest.approx([np.nan, 0.5, -0.5], nan_ok=True)
    # The season of the 2005 harvest starts in November 2005: 4 lira at 1.6 to the dollar.
    assert b["season_avg_usd"].iloc[2] == pytest.approx(2.5)


def test_cycle_is_measured_on_alternating_years(tables):
    tables["faostat_crops"] = olives({2000 + i: 20.0 if i % 2 else 10.0 for i in range(8)})
    assert olive_oil_data.cycle_correlation(build("bearing", tables)) < -0.9


# --- what the analysis pages say ---

def month_names(start, n):
    return pd.period_range(start, periods=n, freq="M").astype(str)


@pytest.mark.parametrize("last, word", [(0.236, "dearer"), (-0.2, "cheaper")])
def test_spain_sentence_follows_the_sign(last, word):
    gap = pd.DataFrame({"month": month_names("2024-01", 4), "gap_pct": [0.1, np.nan, -0.1, last]})
    text = own.spain_found(gap)
    assert f"{abs(last):.0%} {word}" in text and "3 months" in text


def test_cycle_sentence_depends_on_the_strength():
    even = pd.DataFrame({"year": range(2000, 2012), "olives_t": [10, 20] * 6, "season_avg_usd": [4.0, 3.0] * 6})
    even["change_pct"] = even["olives_t"].pct_change()
    assert "usually followed by" in own.cycle_found(even)
    flat = even.assign(olives_t=range(10, 22))
    flat["change_pct"] = [0.1, 0.1, -0.2, -0.2, 0.1, 0.1, -0.2, -0.2, 0.1, 0.1, -0.2, -0.2]
    assert "usually followed by" not in own.cycle_found(flat)


def test_export_limits_compare_twelve_months_each_side():
    t = pd.DataFrame({"month": month_names("2022-08", 24), "export_t": [100.0] * 12 + [50.0] * 12,
                      "gap_pct": [0.1] * 12 + [-0.3] * 12})
    text = own.export_limits_found(t, "2023-08-01")
    assert "600 t" in text and "1,200 t" in text and "−50%" in text and "+10%" in text and "−30%" in text
    assert own.export_limits_found(t.iloc[:20], "2023-08-01") is None  # not twelve months yet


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


def test_production_note_holds_when_the_first_newer_figure_is_a_fall():
    note = cp.production_foot("olive-oil", _made([3.0, 3.0, 3.0, None]))
    assert "2025" in note and "jump" not in note


def test_every_provider_is_named():
    names = " | ".join(row[0] for row in olive_oil_data.workbook_sources())
    expected = ("TOBB", "Comtrade", "European Commission", "IMF", "FAOSTAT", "Olive Council", "Central Bank")
    assert all(p in names for p in expected)


def test_early_months_may_have_no_price():
    assert olive_oil_data.CROP.gaps_before == "2014-07" and olive_oil_data.CROP.season_start == 11
