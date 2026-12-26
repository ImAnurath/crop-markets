import pandas as pd
import pytest

from hazelnut.crops.dried_fig import analyses as own
from hazelnut.crops.dried_fig import data as fig_data
from hazelnut.site.config import SITE_DIR

COUNTRIES = {0: "World", 1: "Germany", 2: "France", 3: "Italy", 4: "Netherlands", 5: "USA"}
PARTNERS = pd.DataFrame({"partner": list(COUNTRIES), "name": list(COUNTRIES.values())})
FX = pd.DataFrame({"date": ["2024-01-10", "2024-02-10"], "usd_try": 30.0, "eur_try": 33.0, "eur_usd": 1.1})


def sale(day, exchange, price, product="natural"):
    return {"date": day, "exchange": exchange, "price_min": price, "price_max": price, "price_avg": price,
            "quantity_kg": 1000.0, "trades": 1.0, "value_try": price * 1000, "product": product, "code": "502", "n": 1}


def trade(date, kg, usd=1.0, partner=0):
    return {"date": date, "flow": "X", "hs_code": "080420", "partner": partner, "net_kg": kg, "usd": usd}


def test_each_exchange_keeps_only_natural_figs_from_2010():
    tobb = pd.DataFrame([sale("2009-12-30", "AYDIN", 1.5), sale("2010-01-04", "AYDIN", 1.2),
                         sale("2010-01-04", "AYDIN", 5.0, "processed"), sale("2018-01-04", "NAZILLI", 12.0)])
    assert fig_data.natural(tobb, "AYDIN")["price_avg"].tolist() == [1.2]
    assert fig_data.natural(tobb, "NAZILLI")["price_avg"].tolist() == [12.0]


def test_exchange_and_export_leaves_unknown_months_empty():
    tables = {"tobb": pd.DataFrame([sale("2024-01-05", "AYDIN", 60.0), sale("2024-02-05", "AYDIN", 90.0)])
              .assign(product="dried_fig"),
              "nazilli": pd.DataFrame([sale("2024-01-05", "NAZILLI", 120.0)]).assign(product="dried_fig"),
              "comtrade": pd.DataFrame([trade("2024-01", 1000.0, 5000.0), trade("2024-02", 0.0, 500.0)]),
              "partners": PARTNERS, "fx_daily": FX}
    d = fig_data.exchange_and_export(tables).set_index("month")
    assert d.loc["2024-01", ["aydin_usd", "nazilli_usd", "export_usd", "of_export"]].tolist() == pytest.approx([2, 4, 5, 0.4])
    assert d.loc["2024-02", "aydin_usd"] == pytest.approx(3.0)
    assert d.loc["2024-02", ["nazilli_usd", "export_usd", "of_export"]].isna().all()


def test_a_missing_eu_buyer_makes_the_year_unknown():
    rows = [trade(2020, 10_000.0)] + [trade(2020, 1000.0, partner=p) for p in (1, 2, 3, 4)]
    rows += [trade(2021, 10_000.0)] + [trade(2021, 1000.0, partner=p) for p in (1, 2, 3)]
    d = fig_data.eu_buyers({"trade_yearly": pd.DataFrame(rows), "partners": PARTNERS,
                            "comtrade": pd.DataFrame(rows)}).set_index("year")
    assert d.loc[2020].tolist() == pytest.approx([4, 6, 10, 0.4])
    assert d.loc[2021, ["eu4_t", "others_t", "eu4_share"]].isna().all()


# --- what the analysis pages say ---

def test_exchange_sentence_gives_the_first_and_last_three_full_years():
    months = pd.period_range("2010-01", "2017-03", freq="M").astype(str)
    year = pd.Series(months).str[:4].astype(int)
    d = pd.DataFrame({"month": months, "of_export": 0.2 + 0.05 * (year - 2010)})
    text = own.exchange_and_export_found(d)  # 2017 has three months only and does not count
    assert "40% to 50%" in text and "in 2014–2016" in text and "20% to 30% in 2010–2012" in text
    assert own.exchange_and_export_found(d.head(30)) is None


def buyers(shares):
    d = pd.DataFrame({"year": range(2014, 2014 + len(shares)), "eu4_share": shares, "total_t": 100.0})
    return d.assign(eu4_t=d["eu4_share"] * 100)


def test_eu_sentence_says_whether_any_change_was_visible():
    quiet = own.eu_checks_found(pd.DataFrame({"share_as_big": [0.2, 0.3]}), buyers([0.5] * 3 + [0.35] * 3 + [0.3] * 3))
    assert quiet.startswith("Not visibly. After none of the 2 changes")
    assert "50% of the weight in 2014–2016, 40% in 2016–2018 and 30% in 2020–2022. The fall began before" in quiet
    flat = own.eu_checks_found(pd.DataFrame({"share_as_big": [0.01, 0.3]}), buyers([0.4] * 9))
    assert flat.startswith("After 1 of the 2 changes") and "began before" not in flat


# --- the committed data ---

@pytest.mark.committed_data
def test_harvest_and_exchange_gap_match_the_checked_figures():
    data = SITE_DIR / "data" / "dried-fig"
    crop = pd.read_csv(data / "production_by_year.csv").set_index("year")
    # TÜİK, crop production statistics 2025 and the second estimate for 2026.
    assert crop["production_t"][[2024, 2025, 2026]].tolist() == [375_000, 367_720, 440_690] and crop["rank"][2024] == 1
    # The reason Nazilli is not joined, as data.py states it.
    times, months = own.nazilli_times(pd.read_csv(data / "exchange_and_export.csv"))
    assert times == pytest.approx(1.85, abs=0.05) and months >= 37


@pytest.mark.committed_data
def test_no_change_of_the_eu_checks_is_visible():
    effects = pd.read_csv(SITE_DIR / "data" / "dried-fig" / "event_effects.csv")
    assert len(effects) == 4 and (effects["share_as_big"] > 0.05).all()
