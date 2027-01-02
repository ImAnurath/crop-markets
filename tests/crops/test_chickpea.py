import re

import pandas as pd
import pytest

from hazelnut.crops.chickpea import analyses as own
from hazelnut.crops.chickpea import data as chickpea_data
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0, 1], "name": ["World", "Iraq"]})
FX = pd.DataFrame({"date": ["2024-01-10", "2024-02-10"], "usd_try": 30.0, "eur_try": 33.0, "eur_usd": 1.1})


def sale(day, exchange, product, price, code):
    return {"date": day, "exchange": exchange, "price_min": price, "price_max": price, "price_avg": price,
            "quantity_kg": 1000.0, "trades": 1.0, "value_try": price * 1000, "product": product, "code": code, "n": 1}


def trade(month, flow, kg, usd):
    return {"date": month, "flow": flow, "hs_code": "071320", "partner": 0, "net_kg": kg, "usd": usd}


def test_natural_and_standard_are_one_product():
    tobb = pd.DataFrame([sale("2024-01-05", "CORUM", "natural", 30.0, "701"),
                         sale("2024-01-06", "CORUM", "standard", 31.0, "704"),
                         sale("2024-01-06", "CORUM", "row", 20.0, "705"),
                         sale("2024-01-06", "CORUM", "siftings", 5.0, "706")])
    joined = chickpea_data.join_grades(tobb)
    assert joined["price_avg"].tolist() == [30.0, 31.0] and set(joined["product"]) == {"chickpea"}


def test_exchanges_with_a_dearer_grade_are_left_out():
    tobb = pd.DataFrame([sale("2010-01-05", ex, "standard", 3.0, "704") for ex in ("CORUM", "DENIZLI", "BANDIRMA")])
    assert chickpea_data.join_grades(tobb)["exchange"].tolist() == ["CORUM"]


def test_three_prices_are_set_against_the_farm_price():
    tables = {
        "tobb": pd.DataFrame([sale("2024-01-05", "CORUM", "chickpea", 27.0, "701"),
                              sale("2024-02-05", "CORUM", "chickpea", 30.0, "701")]),
        "farm": pd.DataFrame({"date": ["2024-01"], "product": ["chickpea"], "try_kg": [30.0]}),
        "comtrade": pd.DataFrame([trade("2024-01", "X", 10_000.0, 11_000.0), trade("2024-02", "X", 0.0, 500.0)]),
        "partners": PARTNERS, "fx_daily": FX}
    d = chickpea_data.three_prices(tables).set_index("month")
    assert d.loc["2024-01", ["farm_usd", "exchange_usd", "export_usd", "export_eur"]].tolist() == pytest.approx([1.0, 0.9, 1.1, 1.0])
    assert d.loc["2024-01", ["exchange_ratio", "export_ratio"]].tolist() == pytest.approx([0.9, 1.1])
    # No farm price and no reported export weight in February: both stay unknown.
    assert d.loc["2024-02", "exchange_usd"] == pytest.approx(1.0)
    assert d.loc["2024-02", ["farm_usd", "export_usd", "exchange_ratio"]].isna().all()


def test_imports_against_exports_need_a_full_year():
    rows = [trade(f"{y}-{m:02d}", flow, kg, 1.0) for y, last in ((2023, 12), (2024, 8)) for m in range(1, last + 1)
            for flow, kg in (("M", 3000.0), ("X", 4000.0))]
    d = chickpea_data.in_and_out({"comtrade": pd.DataFrame(rows), "partners": PARTNERS})
    assert d.iloc[0].tolist() == pytest.approx([2023, 36.0, 48.0, 0.75]) and len(d) == 1


# --- what the analysis pages say ---

def test_three_prices_sentence_uses_the_last_full_year():
    months = pd.period_range("2023-01", "2025-03", freq="M").astype(str)
    d = pd.DataFrame({"month": months, "exchange_ratio": 0.9, "export_ratio": 1.1})
    d.loc[d["month"] >= "2024-01", "exchange_ratio"] = 0.8
    d.loc[d["month"] >= "2025-01", "exchange_ratio"] = 0.1
    text = own.three_prices_found(d)
    assert "since 2023" in text and "In 2024: 80% and 110%" in text


def test_a_short_table_gives_no_sentence():
    assert own.three_prices_found(pd.DataFrame({"month": ["2024-01"], "exchange_ratio": [1.0], "export_ratio": [1.0]})) is None
    assert own.in_and_out_found(pd.DataFrame({"year": [], "imported_t": [], "exported_t": [], "import_export_ratio": []})) is None


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_the_ratio_chart_is_in_percent(monkeypatch, lang):
    monkeypatch.setattr(i18n, "LANG", lang)
    ratios = pd.DataFrame({"exchange_ratio": [0.8, 1.1], "export_ratio": [0.9, 1.2]}, index=pd.Index([2024, 2025], name="year"))
    fig = own.ratio_lines(ratios, {"exchange_ratio": "a", "export_ratio": "b"})
    assert not fig.layout.yaxis.ticksuffix
    assert fig.layout.yaxis.tickformat == ".0%" if lang == "en" else "%100" in fig.layout.yaxis.ticktext


def flows(first, *imported):
    """One year per import figure, against exports of 1,000 t."""
    return pd.DataFrame({"year": range(first, first + len(imported)), "imported_t": [float(v) for v in imported],
                         "exported_t": 1000.0, "import_export_ratio": [v / 1000 for v in imported]})


@pytest.mark.parametrize("imported, says", [
    ((10, 1200, 900, 1060), "imports were 106% of exports. Imports were larger in 2 of the 3 years since 2006, and in none before."),
    ((1200, 900), "Imports were larger in 1 of the 2 years since 2005."),
    ((10, 900), "Exports have been larger every year since 2005.")])
def test_in_and_out_counts_the_years_with_larger_imports(imported, says):
    assert own.in_and_out_found(flows(2005, *imported)).endswith(says)


def test_turkish_counts_and_shares_carry_their_endings(turkish):
    text = own.in_and_out_found(flows(2005, 10, 1200, 900, 1060))
    assert "ihracatın %106'sı düzeyindeydi" in text and "3 yılın 2'sinde ithalat" in text


# --- the committed data ---

@pytest.mark.committed_data
def test_harvest_and_trade_match_the_published_figures():
    crop = pd.read_csv(SITE_DIR / "data" / "chickpea" / "production_by_year.csv").set_index("year")["production_t"]
    assert crop[2024] == 575_000 and crop[2025] == 412_809  # TÜİK, crop production statistics 2025
    flows = pd.read_csv(SITE_DIR / "data" / "chickpea" / "in_and_out.csv").set_index("year")
    # UN Comtrade's own total for the year, asked for separately from the months.
    assert flows.loc[2018, ["imported_t", "exported_t"]].tolist() == pytest.approx([120_981, 164_092], rel=1e-4)
    assert flows["import_export_ratio"][[2023, 2024, 2025]].round(2).tolist() == [1.09, 0.78, 1.06]
    text = own.in_and_out_found(flows.loc[:2025].reset_index())
    assert "larger in 7 of the 14 years since 2012, and in none before" in text


@pytest.mark.committed_data
def test_the_headline_is_true_for_the_year_it_names():
    flows = pd.read_csv(SITE_DIR / "data" / "chickpea" / "in_and_out.csv").set_index("year")
    for lang in ("en", "tr"):
        year = int(re.search(r"\d{4}", i18n.strings(lang)["chickpea.overview.h1_em"])[0])
        assert flows.loc[year, "imported_t"] > flows.loc[year, "exported_t"]
