import pandas as pd
import pytest

from hazelnut.crops.maize import analyses as own
from hazelnut.crops.maize import data as maize_data
from hazelnut.ingest import store
from hazelnut.site import crop_tables as ct
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

DATA = SITE_DIR / "data" / "maize"
PARTNERS = pd.DataFrame({"partner": [0], "name": ["World"]})


def sale(day, product, exchange="KONYA"):
    return {"date": day, "exchange": exchange, "product": product, "price_avg": 10.0, "quantity_kg": 1000.0}


def duty(months, tonnes, rule):
    return pd.DataFrame({"month": months, "imported_t": tonnes, "exported_t": 1.0, "rule": rule})


def summer(year, tonnes, rule):
    return duty([f"{year}-{m:02d}" for m in (5, 6, 7)], tonnes, rule)


def test_yellow_and_dry_are_one_product_and_thin_months_go():
    days = [sale("2024-01-02", "yellow"), sale("2024-01-03", "yellow", "ADANA"), sale("2024-01-04", "dry"),
            sale("2024-01-05", "yellow"),
            sale("2024-02-01", "yellow"), sale("2024-02-02", "yellow"), sale("2024-02-02", "dry", "ADANA")]
    out = maize_data.one_grade(pd.DataFrame(days))
    assert set(out["product"]) == {"maize"} and set(out["exchange"]) == {"KONYA"}  # Adana: 1 day a month
    assert list(out["date"]) == ["2024-01-02", "2024-01-04", "2024-01-05"]


@pytest.mark.parametrize("month, is_open", [
    ("2024-09", False), ("2024-10", True), ("2024-12", True), ("2025-01", False), ("2025-03", False),  # 13 of 31 days
    ("2025-04", True), ("2025-07", True), ("2025-08", False), ("2026-04", False), ("2026-05", True), ("2026-08", False)])
def test_a_quota_counts_when_open_half_the_month(month, is_open):
    assert maize_data.quota_open(pd.Period(month, "M")) is is_open


def test_each_month_gets_its_duty_and_an_unchecked_one_none():
    rows = [{"date": m, "flow": f, "hs_code": "1005", "partner": 0, "net_kg": kg, "usd": 1.0}
            for m, f, kg in (("2021-12", "M", 9e6), ("2023-04", "M", 5e6), ("2023-05", "M", 4e6), ("2024-11", "M", 6e6),
                             ("2024-11", "X", 2e6), ("2027-01", "M", 1e6))]
    out = maize_data.duty_months({"comtrade": pd.DataFrame(rows), "partners": PARTNERS}).set_index("month")
    assert "2021-12" not in out.index
    assert out.loc[["2023-04", "2023-05", "2024-11"], "rule"].tolist() == ["before", "full", "quota"]
    assert out.loc["2024-11", ["imported_t", "exported_t"]].tolist() == [6000, 2000]
    assert pd.isna(out.loc["2027-01", "rule"])


@pytest.mark.parametrize("quota_t, start", [(700_000.0, "So far, yes."), (100_000.0, "Not every time.")])
def test_duty_sentence_compares_the_same_months(quota_t, start):
    both = pd.concat([summer(2023, 9e6, "full"), summer(2024, 400_000.0, "full"), summer(2025, quota_t, "quota")])
    text = own.duty_found(both)
    assert text.startswith(start) and "1.20 million t in 2024, without a quota" in text and "2023" not in text
    assert own.duty_found(summer(2024, 1.0, "full")) is None


def test_a_year_with_two_rules_or_a_missing_month_is_left_out():
    mixed = summer(2025, 1.0, ["full", "quota", "quota"])
    assert own.may_to_july(pd.concat([mixed, summer(2026, 1.0, "quota").iloc[:2]])) == ([], [])


def test_a_high_start_without_a_quota_makes_the_answer_unclear():
    early = pd.concat([duty([f"{y}-{m:02d}" for m in (1, 2, 3)], t, "full") for y, t in ((2024, 1e5), (2025, 2e5))])
    both = pd.concat([early, summer(2024, 4e5, "full"), summer(2025, 7e5, "quota")])
    assert own.duty_found(both).startswith("Not clear.") and own.duty_found(both).endswith("early 2025 was also high without a quota.")
    assert own.high_without_quota(early[early["month"] < "2025"]) is None


@pytest.mark.parametrize("year, said", [(2005, "te"), (2023, "te"), (2026, "da"), (2027, "de"), (2010, "da"), (2020, "de"), (2030, "da")])
def test_turkish_ending_of_a_year(monkeypatch, year, said):
    assert own._in(year) == str(year)
    monkeypatch.setattr(own.i18n, "LANG", "tr")
    assert own._in(year) == f"{year}'{said}"


@pytest.mark.parametrize("ratio, words", [(1.3, "30% more in Turkey"), (0.9, "10% less in Turkey")])
def test_price_gap_sentence_for_both_sides(ratio, words):
    months = [f"{y}-{m:02d}" for y in (2024, 2025) for m in range(1, 13)]
    text = own.price_gap_found(pd.DataFrame({"month": months, "ratio": [1.5] * 12 + [ratio] * 12}))
    assert words in text and "50% above in 2024" in text


@pytest.mark.committed_data
def test_dry_and_yellow_cost_the_same_where_one_exchange_has_both():
    t = store.read("tobb", "maize")
    sums = t.groupby([t["date"].str[:7], "exchange", "product"])[["value_try", "quantity_kg"]].sum()
    price = (sums["value_try"] / sums["quantity_kg"]).unstack("product").dropna()
    ratio = price["dry"] / price["yellow"]
    assert len(ratio) == 19 and ratio.median() == pytest.approx(1.01, abs=0.01)


@pytest.mark.committed_data
def test_published_figures():
    crop = pd.read_csv(DATA / "production_by_year.csv").set_index("year")["production_t"]
    assert crop[2024] == 8_100_000 and crop[2025] == 8_500_000  # TÜİK, crop production statistics 2025
    months = pd.read_csv(DATA / "duty_months.csv").set_index("month")
    assert months.loc["2023-08":"2023-12", "exported_t"].sum() == pytest.approx(2_427_457, rel=1e-4)
    assert own.may_to_july(months.reset_index())[0][0] == (2024, pytest.approx(1_430_498, rel=1e-4))


@pytest.mark.committed_data
def test_fixed_texts_match_the_data():
    yearly = ct.trade_yearly(maize_data.load_store("maize"), maize_data.SPEC.products)
    d = yearly[(yearly["flow"] == "import") & (yearly["year"] == 2025)].set_index("partner")["net_kg"]
    assert d["World"] / 1e9 == pytest.approx(5.1, abs=0.05)
    assert round((d["Ukraine"] + d["Russian Federation"]) / d["World"], 2) == 0.83
    for lang, share, tonnes in (("en", "83%", "5.1"), ("tr", "%83'ünü", "5,1")):
        words = i18n.strings(lang)
        assert share in words["maize.analyses.price_gap.limits"] and tonnes in words["maize.overview.h1_em"]
