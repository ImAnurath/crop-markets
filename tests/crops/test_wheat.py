import numpy as np
import pandas as pd
import pytest

from hazelnut.crops.wheat import analyses as own
from hazelnut.crops.wheat import data as wheat_data
from hazelnut.forecast.dataset import DATA_DIR
from hazelnut.ingest import store
from hazelnut.site import i18n

PLACES = ("konya", "polatli", "eskisehir", "sanliurfa", "edirne", "corum")
PARTNERS = pd.DataFrame({"partner": [0, 643], "name": ["World", "Russian Federation"]})


def build(name, tables):
    return wheat_data.BUILDERS[name][0](tables)


def trade(month, flow, code, kg, usd, partner=0):
    return {"date": month, "flow": flow, "hs_code": code, "partner": partner, "net_kg": kg, "usd": usd}


def months(first, last):
    return pd.period_range(first, last, freq="M").astype(str)


def rain(start, end, mm=1.0):
    days = pd.date_range(start, end).strftime("%Y-%m-%d")
    return pd.DataFrame([(d, p, mm) for p in PLACES for d in days],
                        columns=["date", "location", "precipitation_sum"])


def yields(by_year):
    return pd.DataFrame([{"area_code": 223, "area": "Türkiye", "item": "Wheat", "element": "Yield", "year": y,
                          "unit": "kg/ha", "value": v} for y, v in by_year.items()])


def test_wheat_equivalent_uses_1_33():
    rows = [trade(m, "M", "1001", 2000.0, 500.0) for m in months("2020-01", "2020-12")]
    rows += [trade(m, "M", "1001", 2000.0, 500.0, 643) for m in months("2020-01", "2020-12")]
    rows += [trade(m, "X", "1101", 1000.0, 400.0) for m in months("2020-01", "2020-12")]
    m = build("milling_yearly", {"comtrade": pd.DataFrame(rows), "partners": PARTNERS})
    assert list(m.columns) == ["year", "wheat_import_t", "flour_export_t", "flour_wheat_equiv_t",
                               "wheat_usd_kg", "flour_usd_kg"]
    row = m.iloc[0]
    assert (row.year, row.wheat_import_t, row.flour_export_t) == (2020, 24.0, 12.0)
    assert row.flour_wheat_equiv_t == pytest.approx(12 * 1.33)
    assert (row.wheat_usd_kg, row.flour_usd_kg) == pytest.approx((0.25, 0.40))


def test_milling_skips_years_without_twelve_months():
    rows = [trade(m, "X", "1101", 1000.0, 400.0) for m in months("2020-01", "2021-11")]
    m = build("milling_yearly", {"comtrade": pd.DataFrame(rows), "partners": PARTNERS})
    assert m["year"].tolist() == [2020]
    # No import was reported in a full year: that is zero, and it has no price.
    assert m["wheat_import_t"].iloc[0] == 0 and np.isnan(m["wheat_usd_kg"].iloc[0])


@pytest.mark.parametrize("unknown", [np.nan, 0.0])  # Comtrade writes 0 when a weight was not reported
def test_year_with_an_unknown_weight_stays_unknown(unknown):
    rows = [trade(m, "X", "1101", 1000.0, 400.0) for m in months("2020-01", "2020-12")]
    rows[3]["net_kg"] = unknown
    row = build("milling_yearly", {"comtrade": pd.DataFrame(rows), "partners": PARTNERS}).iloc[0]
    assert np.isnan(row.flour_export_t) and np.isnan(row.flour_usd_kg)


def test_rain_year_runs_october_to_may():
    w = rain("2022-10-01", "2024-09-30", 0.0)
    w.loc[w["date"].isin(["2023-10-15", "2024-05-31"]), "precipitation_sum"] = 10.0
    w.loc[w["date"].isin(["2023-09-30", "2024-06-01"]), "precipitation_sum"] = 99.0
    w.loc[(w["date"] == "2023-12-01") & (w["location"] == "konya"), "precipitation_sum"] = 6.0
    r = build("rain_yield", {"weather": w, "faostat_crops": yields({2023: 2000.0, 2024: 3000.0})})
    assert list(r.columns) == ["year", "rain_mm", "yield", "yield_vs_trend"]
    assert dict(zip(r["year"], r["rain_mm"])) == pytest.approx({2023: 0.0, 2024: 21.0})


def test_year_without_full_rain_is_left_out():
    w = rain("2020-10-01", "2024-03-31")  # 2024 stops in March
    w = w[~((w["date"] == "2022-01-05") & (w["location"] == "edirne"))]  # 2022 lacks one day at one place
    tables = {"weather": w, "faostat_crops": yields(dict.fromkeys(range(2020, 2025), 2000.0))}
    assert build("rain_yield", tables)["year"].tolist() == [2021, 2023]
    tables["weather"] = w[w["location"] != "corum"]
    with pytest.raises(ValueError, match="full rain"):
        build("rain_yield", tables)


def test_yield_is_measured_against_a_linear_trend():
    y = {2021: 1000.0, 2022: 2200.0, 2023: 2800.0, 2024: 4000.0}
    r = build("rain_yield", {"weather": rain("2020-10-01", "2024-05-31"), "faostat_crops": yields(y)})
    trend = np.polyval(np.polyfit(list(y), list(y.values()), 1), list(y))
    assert r["yield_vs_trend"].tolist() == pytest.approx((np.array(list(y.values())) / trend - 1).tolist())


def test_weather_is_loaded_for_wheat(tmp_path):
    store.upsert("weather", "wheat", rain("2024-01-01", "2024-01-02"), ["date", "location"], tmp_path)
    assert len(wheat_data.load_store("wheat", tmp_path)["weather"]) == 12


@pytest.mark.committed_data
def test_correlation_matches_research():
    path = DATA_DIR / "faostat_crops.csv"
    if not path.exists():
        pytest.skip("FAOSTAT data is not in git")
    r = build("rain_yield", {"weather": store.read("weather", "wheat"), "faostat_crops": pd.read_csv(path)})
    r = r[r["year"].between(2001, 2024)]
    assert len(r) == 24
    assert r["rain_mm"].corr(r["yield_vs_trend"]) == pytest.approx(0.63, abs=0.05)


# --- what the analysis pages say ---

def month_names(start, n):
    return pd.period_range(start, periods=n, freq="M").astype(str)


def test_price_gap_names_the_extreme_years():
    premium = pd.DataFrame({"month": month_names("2020-01", 36), "ratio": [1.2] * 12 + [0.9] * 12 + [1.5] * 12})
    text = own.price_gap_found(premium)
    assert "December 2022" in text and "50% more" in text
    assert "10% below in 2021" in text and "50% above in 2022" in text


def test_price_gap_in_turkish_says_higher_and_lower(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    premium = pd.DataFrame({"month": month_names("2020-01", 36), "ratio": [1.2] * 12 + [0.9] * 12 + [1.5] * 12})
    text = own.price_gap_found(premium)
    assert "2021 yılında %10 daha düşüktü, 2022 yılında %50 daha yüksekti." in text


def test_grain_to_flour_uses_the_last_year_with_both_numbers():
    milling = pd.DataFrame({"year": [2023, 2024], "wheat_import_t": [10e6, np.nan],
                            "flour_wheat_equiv_t": [4e6, 5e6]})
    text = own.grain_to_flour_found(milling)
    assert "2023" in text and "40%" in text and "2024" not in text


def test_rain_states_the_shared_part_of_the_variation():
    d = pd.DataFrame({"year": range(2001, 2007), "rain_mm": [300, 320, 340, 360, 380, 400],
                      "yield_vs_trend": [-.1, -.05, -.02, .02, .05, .1]})
    text = own.rain_found(d)
    r = d["rain_mm"].corr(d["yield_vs_trend"])
    assert f"{r * r:.0%}" in text and "6 harvests" in text


def test_every_provider_is_named():
    names = " | ".join(row[0] for row in wheat_data.workbook_sources())
    assert all(p in names for p in ("TOBB", "Comtrade", "FPMA", "FAOSTAT", "Open-Meteo", "Central Bank"))
