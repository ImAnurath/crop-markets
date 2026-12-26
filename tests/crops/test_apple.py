import numpy as np
import pandas as pd
import pytest

from hazelnut import crops
from hazelnut.crops.apple import analyses as own
from hazelnut.crops.apple import data as apple
from hazelnut.forecast.dataset import DATA_DIR
from hazelnut.ingest import izmir, store
from hazelnut.site import i18n

PARTNERS = pd.DataFrame({"partner": [0, 699], "name": ["World", "India"]})
FRESH, JUICE, STRONG = "080810", "200971", "200979"


def months(first, last):
    return list(pd.period_range(first, last, freq="M").astype(str))


def trade(rows):
    return pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])


def sold(span):
    """Each month: 10 t of fresh apples, 0.7 t of plain juice and 7.5 t of concentrate sold."""
    return [(m, "X", code, 0, kg, 1000.0) for m in span for code, kg in ((FRESH, 10e3), (JUICE, 700.0), (STRONG, 7500.0))]


SPAN = months("2020-09", "2021-08")


def seasons(rows):
    return apple.season_trade({"comtrade": trade(rows), "partners": PARTNERS}).set_index("year")


def test_a_season_runs_from_september_to_august_and_only_full_ones_count():
    s = seasons(sold(months("2020-09", "2022-03")))
    assert s.index.tolist() == [2020]
    assert s.loc[2020, ["fresh_t", "juice_t", "juice_import_t"]].tolist() == pytest.approx([120, 98.4, 0])


def test_juice_becomes_apples_by_its_strength():
    # 0.7 t of plain juice takes 1 t of apples, 7.5 t of concentrate 66 t.
    assert seasons(sold(SPAN)).loc[2020, "juice_apples_t"] == pytest.approx(12 * 67)


def test_the_range_of_the_apples_in_juice():
    s = seasons(sold(SPAN) + [("2020-10", "M", STRONG, 0, 7500.0, 1.0)]).loc[2020]
    # 12 t of apples in plain juice, and 82.5 t of concentrate (90 t with the imports left in).
    assert s["juice_low_t"] == pytest.approx(12 + 82.5 * 7) and s["juice_high_t"] == pytest.approx(12 + 82.5 * 10)
    assert s["juice_gross_t"] == pytest.approx(12 * 67)


def test_imported_juice_is_taken_off_and_fresh_imports_are_not():
    bought = [("2020-10", "M", STRONG, 0, 7500.0, 1.0), ("2020-10", "M", FRESH, 0, 50e3, 1.0)]
    s = seasons(sold(SPAN) + bought).loc[2020]
    assert s["juice_import_t"] == pytest.approx(7.5) and s["juice_apples_t"] == pytest.approx(12 * 67 - 66)
    assert s["fresh_t"] == pytest.approx(120)


def test_a_month_without_a_weight_makes_the_season_unknown():
    rows = [(m, f, c, p, np.nan if (m, c) == ("2020-12", STRONG) else kg, usd) for m, f, c, p, kg, usd in sold(SPAN)]
    s = seasons(rows).loc[2020]
    assert np.isnan(s["juice_t"]) and np.isnan(s["juice_apples_t"]) and s["fresh_t"] == pytest.approx(120)


def test_the_parts_of_a_harvest_add_up(monkeypatch):
    monkeypatch.setattr(apple.ct, "production_by_year",
                        lambda *_: pd.DataFrame({"year": [2020, 2021], "production_t": [2010.0, 5.0]}))
    use = apple.harvest_use({"comtrade": trade(sold(SPAN)), "partners": PARTNERS})
    assert use["year"].tolist() == [2020]
    assert use.loc[0, ["fresh", "juice", "rest"]].tolist() == pytest.approx([120 / 2010, 0.4, 1 - 120 / 2010 - 0.4])


# --- what the analysis pages say ---

TRADE = pd.DataFrame({"year": [2024, 2025], "fresh_t": [200.0, 60.0], "juice_t": [100.0, 60.0], "juice_import_t": [50.0, 45.0]})
HARVESTS = pd.DataFrame({"year": [2024, 2025], "production_t": [4000.0, 2000.0], "season_avg_usd": [1.0, 1.45]})
USE = pd.DataFrame({"year": [2024, 2025], "fresh": [0.05, 0.03], "juice": [0.2, 0.21], "rest": [0.75, 0.76],
                    "juice_low": [0.16, 0.17], "juice_high": [0.23, 0.243], "juice_gross": [0.4, 0.52]})


def test_frost_gives_the_harvest_both_exports_and_the_price():
    text = own.frost_found(TRADE, HARVESTS)
    assert "harvest was 50% smaller" in text and "fresh exports fell 70% and juice exports 40%" in text
    assert text.endswith("rose 45% in dollars.")


def test_frost_says_nothing_the_numbers_do_not_carry():
    assert own.frost_found(TRADE[TRADE["year"] == 2025], HARVESTS) is None
    assert own.frost_found(TRADE.assign(juice_t=[60.0, 60.0]), HARVESTS) is None  # no fall
    assert own.frost_found(TRADE.assign(fresh_t=[200.0, np.nan]), HARVESTS) is None
    assert "dollars" not in own.frost_found(TRADE, HARVESTS.assign(season_avg_usd=[1.0, 0.9]))


def test_frost_says_where_the_falls_started_from():
    def with_2023(fresh, juice):
        before = pd.DataFrame({"year": [2023], "fresh_t": [fresh], "juice_t": [juice], "juice_import_t": [0.0]})
        harvest = pd.DataFrame({"year": [2023], "production_t": [4000.0], "season_avg_usd": [1.0]})
        return own.frost_found(pd.concat([before, TRADE]), pd.concat([harvest, HARVESTS]))

    assert with_2023(400.0, 90.0).endswith("had already fallen 50% the season before. Juice fell from a record.")
    text = with_2023(100.0, 110.0)
    assert "already" not in text and "record" not in text


def test_the_swings_are_only_named_when_no_effect_stands_out():
    assert "cannot be proven" in own.frost_compared(pd.DataFrame({"share_as_big": [0.1, 0.4]}))
    assert "proven" not in own.frost_compared(pd.DataFrame({"share_as_big": [0.1, 0.02]}))


def test_juice_range_and_a_year_with_more_juice_bought_than_sold():
    assert "7 to 10 kg" in own.juice_range(USE) and "it would be 17% to 24%." in own.juice_range(USE)
    assert own.juice_range(USE).endswith("it would be 52%.")
    text = own.harvest_use_found(USE.assign(juice=[0.2, -0.01]), TRADE)
    assert "bought more juice than it sold" in text and "-" not in text


def test_harvest_use_gives_the_last_harvest():
    text = own.harvest_use_found(USE, TRADE)
    assert "Of the 2025 harvest, 3% was exported fresh and about 21% as juice, after taking off imported juice. The rest was 76%." in text
    assert "75% of the weight it sold" in text


def test_turkish_puts_the_percent_sign_first_and_a_decimal_comma(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert "%50" in own.frost_found(TRADE, HARVESTS) and "%3'ü taze, yaklaşık %21'i elma suyu" in own.harvest_use_found(USE, TRADE)
    assert "%17-24 olur" in own.juice_range(USE)
    assert "8,8 kg" in own.factor_text() and "1,4 kg" in own.factor_text()


# --- the committed data ---

@pytest.mark.committed_data
def test_golden_has_every_month_and_more_farm_prices_than_starking():
    """Why Golden is the headline price."""
    monthly = izmir.monthly(store.read("izmir", "apple").query("product == 'golden'"))
    assert set(months("2005-01", "2025-12")) <= set(monthly["month"])
    farm = store.read("farm", "apple")["product"].value_counts()
    assert farm["golden"] > farm["starking"]


@pytest.mark.committed_data
def test_the_frost_season_against_the_one_before():
    """September to August, fresh: 194.8 kt, then 60.8 kt."""
    s = apple.season_trade(apple.load_store("apple")).set_index("year")
    assert s.loc[2024, "fresh_t"] == pytest.approx(194_800, rel=1e-3)
    assert s.loc[2025, "fresh_t"] == pytest.approx(60_800, rel=1e-3)


@pytest.mark.committed_data
def test_harvest_matches_the_published_figures():
    """TÜİK: 4,420,185 t in 2024, the same as FAOSTAT, and 2,286,700 t in 2025 (-48.3%)."""
    copied = crops.table("production", "apple").set_index("year")["production_t"]
    assert copied[2025] / 4_420_185 - 1 == pytest.approx(-0.4827, abs=1e-4)
    path = DATA_DIR / "faostat_crops.csv"
    if not path.exists():
        pytest.skip("FAOSTAT data is not in git")
    f = pd.read_csv(path)
    f = f[(f["item"] == "Apples") & (f["area_code"] == 223) & (f["element"] == "Production")]
    assert f.set_index("year")["value"][2024] == 4_420_185
