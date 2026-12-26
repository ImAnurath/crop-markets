import pandas as pd
import pytest

from hazelnut.crops.barley import analyses as own
from hazelnut.crops.barley import data as barley_data
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0, 1], "name": ["World", "Iraq"]})
STORED = SITE_DIR / "data" / "barley"


def sale(exchange, product, price):
    return {"date": "2024-01-05", "exchange": exchange, "price_avg": price, "quantity_kg": 1000.0, "product": product}


def trade(month, flow, kg):
    """A row of ``trade_monthly``."""
    return {"month": month, "flow": flow, "product": "barley", "partner": "World", "net_kg": kg, "usd": 1.0}


def months(first, last):
    return pd.period_range(first, last, freq="M").astype(str)


def test_feed_and_white_barley_are_one_product():
    joined = barley_data.join_grades(pd.DataFrame([sale("CORUM", "feed", 8.0), sale("CORUM", "white", 8.2), sale("CORUM", "other", 1.0)]))
    assert joined["price_avg"].tolist() == [8.0, 8.2] and set(joined["product"]) == {"barley"}


def test_a_month_without_trade_is_zero_and_one_without_a_weight_is_unknown():
    rows = pd.DataFrame([trade("2024-01", "import", 5000.0), trade("2024-02", "export", 1000.0), trade("2024-03", "import", None)])
    tonnes = barley_data.monthly_tonnes(rows, "import")
    assert tonnes.iloc[:2].tolist() == [5.0, 0.0] and pd.isna(tonnes.iloc[2])


def test_a_tiny_shipment_gives_no_value_per_kilo():
    rows = [{"date": m, "flow": "M", "hs_code": "1003", "partner": 0, "net_kg": kg, "usd": 1000.0} for m, kg in (("2024-01", 50.0), ("2024-02", 200_000.0))]
    assert barley_data.unit_values({"comtrade": pd.DataFrame(rows), "partners": PARTNERS})["month"].tolist() == ["2024-02"]


def test_seasons_start_in_june_and_must_be_complete():
    rows = pd.DataFrame([trade(m, "import", 1000.0) for m in months("2020-01", "2022-08")])
    assert barley_data.season_tonnes(rows, "import").to_dict() == {2020: 12.0, 2021: 12.0}
    rows.loc[rows["month"] == "2021-01", "net_kg"] = None
    unknown = barley_data.season_tonnes(rows, "import")
    assert pd.isna(unknown[2020]) and unknown[2021] == 12.0


# --- what the analysis pages say ---

def duty_tables():
    rows = pd.DataFrame([trade(m, "import", kg) for span, kg in ((months("2022-05", "2023-04"), 100_000_000.0), (["2023-05"], 7_000_000.0),
                                                             (months("2023-06", "2024-05"), 1_000_000.0)) for m in span])
    premium = pd.DataFrame({"month": months("2021-09", "2026-05")})
    return rows, premium.assign(ratio=[0.9 if m < "2023-05" else 1.2 if m < "2024-05" else 1.1 if m < "2025-05" else 1.3 for m in premium["month"]])


def test_duty_sentence_keeps_the_first_month_apart():
    text = own.duty_found(*duty_tables())
    assert "bought 1,200,000 t" in text and "Another 7,000 t arrived that May, then 12,000 t" in text
    assert "cost 90% of the price in Rouen, France" in text and "it was 120%, 110% and 130%" in text


@pytest.mark.parametrize("gap, says", [(-0.74, "74% below"), (0.2, "20% above")])
def test_the_swing_sentence_says_how_common_the_gap_is(gap, says):
    text = own.swing_text(pd.DataFrame({"gap": [gap], "share_as_big": [0.39]}))
    assert says in text and "in 39% of ordinary" in text


def test_no_duty_sentence_with_an_unknown_month_or_a_short_table():
    rows, premium = duty_tables()
    assert own.duty_found(rows[rows["month"] < "2024-01"], premium) is None
    assert own.duty_found(rows, premium[premium["month"] < "2026-04"]) is None
    rows.loc[rows["month"] == "2022-08", "net_kg"] = None
    assert own.duty_found(rows, premium) is None


def seasons(imports):
    return pd.DataFrame({"year": range(2010, 2010 + len(imports)), "harvest_t": [1e6 * (i + 5) for i in range(len(imports))],
                         "imported_t": [float(v) for v in imports], "exported_t": 10.0})


@pytest.mark.parametrize("imports, says", [
    ((900, 800, 700, 600, 500, 400, 300, 200), ("also the most in that time", "tended to follow short ones")),
    ((100, 200, 300, 400, 500, 600, 700, 800), ("not the most in that time", "were not followed by more imports")),
    ((500, 100, 900, 300, 300, 800, 200, 500), ("not the most in that time", "no clear link"))])
def test_harvest_sentence_has_a_variant_for_every_result(imports, says):
    text = own.harvest_found(seasons(imports))
    assert "smallest harvest since 2010, that of 2010 (5,000,000 t)" in text and all(part in text for part in says)
    assert own.harvest_found(seasons(imports[:7])) is None


def test_the_scatter_names_the_smallest_harvest_and_the_two_largest_imports():
    assert own.marked_harvests(seasons((500, 100, 900, 300, 300, 800, 200, 500))) == [2010, 2012, 2015]


def test_turkish_shares_carry_their_endings(turkish):
    assert "fiyatın %90'ı düzeyindeydi" in own.duty_found(*duty_tables())


# --- the committed data ---

@pytest.mark.committed_data
def test_harvest_and_trade_match_the_published_figures():
    crop = pd.read_csv(STORED / "production_by_year.csv").set_index("year")["production_t"]
    assert crop[2021] == 5_750_000 and crop[2025] == 6_000_000  # TÜİK, crop production statistics
    d = pd.read_csv(STORED / "harvest_trade.csv").set_index("year")
    assert round(d.loc[2024, "imported_t"], -3) == 154_000  # the ministry's barley report of July 2025 gives 154 thousand tonnes
    trade_rows = pd.read_csv(STORED / "trade_monthly.csv")
    bought = barley_data.monthly_tonnes(trade_rows, "import")
    # UN Comtrade's own total for the year, asked for separately from the months.
    assert bought[bought.index.year == 2021].sum() == pytest.approx(2_383_900, rel=1e-3)


@pytest.mark.committed_data
def test_the_headline_is_true():
    d = pd.read_csv(STORED / "harvest_trade.csv").set_index("year")
    assert (d["imported_t"].fillna(0) < 0.5 * d["harvest_t"]).all()  # grows most of its barley
    assert d.loc[2021, "imported_t"] > 2 * d.loc[2020, "imported_t"] and d.loc[2023, "imported_t"] < 0.5 * d.loc[2022, "imported_t"]
    bought = barley_data.monthly_tonnes(pd.read_csv(STORED / "trade_monthly.csv"), "import")
    assert str(bought.idxmax()) == "2021-08"  # said on the duty page
    text = own.harvest_found(d.reset_index())
    assert "since 2005, that of 2021 (5,750,000 t)" in text and "also the most" in text and "tended to follow short ones" in text
    # Said under the duty page: a large harvest in 2023, a small one in 2025 and more imports after it.
    assert d.loc[2023, "harvest_t"] == d.loc[2007:, "harvest_t"].max() and d.loc[2025, "harvest_t"] < d["harvest_t"].quantile(0.2)
    assert d.loc[2025, "imported_t"] > 5 * d.loc[2024, "imported_t"]


@pytest.mark.committed_data
def test_white_barley_costs_about_the_same_as_feed_barley_at_the_same_exchange():
    from hazelnut.ingest import store

    b = store.read("tobb", "barley")
    b = b[(b["price_avg"] > 0) & (b["quantity_kg"] > 0)].assign(month=b["date"].str[:7])
    both = b.groupby(["exchange", "month", "product"])["price_avg"].median().unstack().dropna()
    ratio = (both["white"] / both["feed"]).groupby("exchange").agg(["median", "size"])
    ratio = ratio.loc[ratio["size"] >= 12, "median"]
    assert len(ratio) == 8 and ratio.between(0.97, 1.08).all() and ratio.between(0.98, 1.02).sum() >= 6


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_rouen_is_credited(monkeypatch, lang):
    monkeypatch.setattr(i18n, "LANG", lang)
    assert any("Rouen" in what for _, what, _, _ in barley_data.workbook_sources())
