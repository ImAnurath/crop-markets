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


def test_a_month_with_fewer_than_three_trading_days_has_no_price():
    days = ["2024-01-05", "2024-01-05", "2024-01-08", "2024-02-05", "2024-02-06", "2024-02-07"]
    sales = pd.DataFrame([sale(day, "AYDIN", 60.0) for day in days])
    assert fig_data.priced(sales)["date"].str[:7].unique().tolist() == ["2024-02"]


def test_quiet_spell_counts_the_same_days_one_year_before():
    busy = [f"2025-{m}-{d}" for m in ("09", "10", "11") for d in ("03", "10", "17", "24")]
    d = fig_data.quiet_spell(pd.DataFrame({"date": [*busy, "2026-09-01", "2026-09-02", "2026-09-03", "2026-11-12"]}),
                             "2026-11-20").iloc[0]
    assert (d["since"], d["days"], d["days_before"]) == ("2026-10", 1, 7)
    assert fig_data.quiet_spell(pd.DataFrame({"date": busy}), "2025-11-30").iloc[0]["since"] is None


def test_exchange_and_export_leaves_unknown_months_empty():
    tables = {"tobb": pd.DataFrame([sale("2024-01-05", "AYDIN", 60.0), sale("2024-02-05", "AYDIN", 90.0)])
              .assign(product="dried_fig"),
              "nazilli": pd.DataFrame([sale("2024-01-05", "NAZILLI", 120.0)]).assign(product="dried_fig"),
              "comtrade": pd.DataFrame([trade("2024-01", 1_000_000.0, 5_000_000.0), trade("2024-02", 0.0, 500.0)]),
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

def test_exchange_sentence_leaves_out_fresh_figs_and_names_a_quiet_aydin():
    months = pd.period_range("2010-01", "2017-03", freq="M").astype(str)
    year = pd.Series(months).str[:4].astype(int)
    d = pd.DataFrame({"month": months, "of_export": 0.2 + 0.05 * (year - 2010)})
    d.loc[d["month"].str[5:].isin(["08", "09"]), "of_export"] = 5.0
    trading = pd.Series({"since": None, "days": 0, "days_before": 0})
    text = own.exchange_and_export_found(d, trading)  # 2017 has three months only and does not count
    assert "40% to 50%" in text and "in 2014–2016" in text and "20% to 30% in 2010–2012" in text
    assert "hardly traded" not in text
    quiet = pd.Series({"since": "2026-10", "days": 1, "days_before": 23})
    assert "hardly traded since October 2026: its days with sales fell from 23 to 1" in own.exchange_and_export_found(d, quiet)
    lull = pd.Series({"since": "2026-07", "days": 2, "days_before": 3})
    assert "hardly traded" not in own.exchange_and_export_found(d, lull)
    assert own.exchange_and_export_found(d.head(30), trading) is None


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
    assert times == pytest.approx(1.92, abs=0.05) and months >= 27


@pytest.mark.committed_data
def test_no_change_of_the_eu_checks_is_visible():
    effects = pd.read_csv(SITE_DIR / "data" / "dried-fig" / "event_effects.csv")
    assert len(effects) == 4 and (effects["share_as_big"] > 0.05).all()


@pytest.mark.committed_data
def test_the_export_value_jumps_only_when_fresh_figs_come_and_go():
    moves = pd.read_csv(SITE_DIR / "data" / "dried-fig" / "price_moves.csv")
    flagged = moves[moves["flag"].isin(["low", "high"])]
    assert set(flagged["month"].str[5:]) <= {"08", "09", "10"}  # the unusual exports page says so
