import pandas as pd
import pytest

from hazelnut.crops.dried_fig import analyses as own
from hazelnut.crops.dried_fig import data as fig_data
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

COUNTRIES = {0: "World", 1: "Germany", 2: "France", 3: "Italy", 4: "Netherlands", 5: "USA"}
PARTNERS = pd.DataFrame({"partner": list(COUNTRIES), "name": list(COUNTRIES.values())})
FX = pd.DataFrame({"date": ["2024-01-10", "2024-02-10"], "usd_try": 30.0, "eur_try": 33.0, "eur_usd": 1.1})


def sale(day, exchange, price, product="natural"):
    return {"date": day, "exchange": exchange, "price_min": price, "price_max": price, "price_avg": price,
            "quantity_kg": 1000.0, "trades": 1.0, "value_try": price * 1000, "product": product, "code": "502", "n": 1}


def trade(date, kg, usd=1.0, partner=0):
    return {"date": date, "flow": "X", "hs_code": "080420", "partner": partner, "net_kg": kg, "usd": usd}


def test_only_one_exchange_and_natural_figs_from_2010():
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
              "comtrade": pd.DataFrame([trade("2024-01", 1_000_000.0, 5_000_000.0), trade("2024-02", 0.0, 500.0)]),
              "partners": PARTNERS, "fx_daily": FX}
    d = fig_data.exchange_and_export(tables).set_index("month")
    assert d.loc["2024-01", ["aydin_usd", "export_usd", "of_export"]].tolist() == pytest.approx([2, 5, 0.4])
    assert d.loc["2024-02", "aydin_usd"] == pytest.approx(3.0)
    assert d.loc["2024-02", ["export_usd", "of_export"]].isna().all()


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
    assert "almost no sales" not in text
    quiet = pd.Series({"since": "2026-10", "days": 1, "days_before": 23})
    assert "no sales at Aydın since October 2026: 1 day, against 23 a year before." in own.exchange_and_export_found(d, quiet)
    lull = pd.Series({"since": "2026-07", "days": 2, "days_before": 3})
    assert "almost no sales" not in own.exchange_and_export_found(d, lull)
    assert own.exchange_and_export_found(d.head(30), trading) is None


def test_turkish_exchange_sentence_takes_the_endings_of_its_years(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    d = pd.DataFrame({"month": [f"{y}-{m:02}" for y in range(2010, 2016) for m in range(1, 8)]})
    d["of_export"] = 0.2 + 0.05 * (d["month"].str[:4].astype(int) - 2010)
    text = own.exchange_and_export_found(d, pd.Series({"since": "2026-10", "days": 1, "days_before": 23}))
    assert text.startswith("Aydın fiyatı 2013-2015'te ihracat değerinin %35-45'i, 2010-2012'de %20-30'u düzeyindeydi.")
    assert "Ekim 2026'dan beri" in text


def buyers(four, others):
    return pd.DataFrame({"year": range(2019, 2019 + len(four)), "eu4_t": four, "others_t": others})


@pytest.mark.parametrize("four, others, words", [
    ([80, 90, 100, 69], [50, 50, 50, 51], "bought 31% less in 2022 than in 2021, their best year since 2019, while other countries bought about the same"),
    ([80, 90, 100, 69], [50, 50, 50, 60], "while other countries bought 20% more"),
    ([80, 90, 100, 69], [50, 50, 50, 40], "and other countries 20% less"),
    ([80, 90, 100, 95], [50, 50, 50, 40], "almost as much in 2022 (5% less) as in 2021"),
    ([80, 90, 100, 120], [50, 50, 50, 40], "more in 2022 than in any other year"),
])
def test_eu_sentence_compares_the_four_buyers_with_their_highest_year(four, others, words):
    text = own.eu_checks_found(pd.DataFrame({"share_as_big": [0.2, 0.3]}), buyers(four, others))
    assert text.startswith("Not in total exports: none of the 2 changes") and words in text


def test_eu_sentence_counts_the_unusual_years():
    text = own.eu_checks_found(pd.DataFrame({"share_as_big": [0.01, 0.3]}), buyers([1, 1], [1, 1]))
    assert text.startswith("In part: 1 of the 2 changes")


# --- the committed data ---

@pytest.mark.committed_data
def test_harvest_matches_the_checked_figures():
    data = SITE_DIR / "data" / "dried-fig"
    crop = pd.read_csv(data / "production_by_year.csv").set_index("year")
    # TÜİK, crop production statistics 2025 and the second estimate for 2026.
    assert crop["production_t"][[2024, 2025, 2026]].tolist() == [375_000, 367_720, 440_690] and crop["rank"][2024] == 1


@pytest.mark.committed_data
def test_no_change_of_the_eu_checks_is_visible():
    effects = pd.read_csv(SITE_DIR / "data" / "dried-fig" / "event_effects.csv")
    assert len(effects) == 4 and (effects["share_as_big"] > 0.05).all()


@pytest.mark.committed_data
def test_the_export_value_jumps_only_when_fresh_figs_come_and_go():
    moves = pd.read_csv(SITE_DIR / "data" / "dried-fig" / "price_moves.csv")
    flagged = moves[moves["flag"].isin(["low", "high"])]
    assert set(flagged["month"].str[5:]) <= {"08", "09", "10"}  # crop.yml's reason for having no page of unusual months
