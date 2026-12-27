import pandas as pd
import pytest

from hazelnut import crops
from hazelnut.crops.potato import analyses as own
from hazelnut.crops.potato import data as potato
from hazelnut.ingest import izmir, store
from hazelnut.site import i18n

PARTNERS = pd.DataFrame({"partner": [0, 31], "name": ["World", "Azerbaijan"]})
TRADE_COLUMNS = ["date", "flow", "hs_code", "partner", "net_kg", "usd"]


def months(first, last):
    return list(pd.period_range(first, last, freq="M").astype(str))


def prices(changed=None):
    span = months("2022-11", "2023-11")
    lira = dict.fromkeys(span, 10.0) | {"2022-11": 9.0} | (changed or {})
    return pd.DataFrame({"month": span, "try_kg": [lira[m] for m in span], "usd_kg": [lira[m] / 20 for m in span]})


def flows(after=100.0, back="2024-07"):
    """1,000 t every month until the ban, then `after`, and 1,000 t again from `back` on."""
    span = months("2017-12", "2024-12")
    return pd.DataFrame({"month": span, "export_t": [1000.0 if m < "2022-12" or m >= back else after for m in span]})


def yearly(sold):
    return pd.DataFrame({"year": list(sold), "flow": "export", "partner": "World", "net_kg": [t * 1000 for t in sold.values()]})


SOLD = {2015: 900.0, 2016: 9000.0, **dict.fromkeys(range(2018, 2023), 12_000.0), 2023: 1200.0}


def test_only_the_main_name_makes_the_price(tmp_path):
    folder = tmp_path / "izmir" / "potato"
    folder.mkdir(parents=True)
    rows = [f"2020-01-{day:02d},potato,{name},KG,{low},{low + 1}"
            for day in range(1, 8) for name, low in (("PATATES", 1), ("PATATES CALMA", 3))]
    (folder / "2020.csv").write_text("date,product,name,unit,low,high\n" + "\n".join(rows), encoding="utf-8")
    kept = potato.load_store("potato", tmp_path)["izmir"]
    assert set(kept["name"]) == {"PATATES CALMA"}
    assert izmir.monthly(kept)["try_kg"].tolist() == [3.5]


def test_a_month_without_weight_is_unknown_not_zero():
    rows = [("2020-01", "X", "0701", 0, 500_000.0, 1.0), ("2020-02", "X", "0701", 0, None, 9.0),
            ("2020-04", "X", "0701", 0, 700_000.0, 1.0), ("2020-04", "M", "0701", 0, 0.0, 5.0)]
    f = potato.flows_monthly({"comtrade": pd.DataFrame(rows, columns=TRADE_COLUMNS), "partners": PARTNERS}).set_index("month")
    assert f.loc["2020-01", "export_t"] == 500 and f.loc["2020-04", "export_t"] == 700
    assert f.loc[["2020-02", "2020-03"]].isna().all(axis=None) and pd.isna(f.loc["2020-04", "import_t"])


def test_a_few_trucks_have_no_value_per_kilo():
    rows = [("2026-07", "X", "0701", 0, 12_500.0, 19_000.0), ("2026-04", "X", "0701", 0, 100_000.0, 20_000.0)]
    values = potato.unit_values({"comtrade": pd.DataFrame(rows, columns=TRADE_COLUMNS), "partners": PARTNERS})
    assert values[["month", "usd_per_kg"]].values.tolist() == [["2026-04", 0.2]]


def test_ban_counts_months_and_names_the_lower_years():
    text = own.ban_found(flows(), yearly(SOLD), prices({"2023-01": 8.0, "2023-02": 8.5}))
    assert "in 2 months in lira, and in 2 in dollars" in text and "The data cannot tell" in text
    assert "1,200 t, 90% below" in text and "lower still in 2015, before this ban" in text
    assert "July 2024 was the first month" in text
    assert "lower still" not in own.ban_found(flows(), yearly(SOLD | {2015: 5000.0}), prices())
    assert "were not below" in own.ban_found(flows(), yearly(SOLD | {2023: 13_000.0}), prices())
    assert own.ban_found(flows(), yearly(SOLD), prices().iloc[:-1]) is None  # a month is missing


def test_back_to_usual_compares_the_same_month_of_the_year():
    f = flows()
    f.loc[f["month"].str.endswith("-07") & (f["month"] < "2022-12"), "export_t"] = 5000.0
    assert own.back_to_usual(f) == "2024-08"  # July used to be five times as large
    assert own.back_to_usual(flows(back="2030-01")) is None


def pair(potatoes, onions):
    """One price a season, from July 2010 on."""
    span = months("2010-07", f"{2010 + len(potatoes)}-06")
    return pd.DataFrame({"month": span, "potato_usd": [potatoes[i // 12] for i in range(len(span))],
                         "onion_usd": [onions[i // 12] for i in range(len(span))]})


def test_pair_counts_seasons_that_moved_the_same_way():
    p = pair([1.0, 1.1, 1.0, 1.1, 1.0], [1.0, 2.0, 1.0, 2.0, 1.0])
    assert "Mostly. In dollars, both rose or both fell in 4 of 4 seasons" in own.pair_found(p)
    assert "Onion swings more" in own.pair_found(p)
    assert "Not visibly" in own.pair_found(pair([1.0, 1.1, 1.0, 1.1, 1.0], [1.0, 0.9, 1.0, 0.9, 1.0]))
    assert own.dearer_text(pair([1.0, 3.0], [2.0, 2.0])) == "Potatoes cost more than onions in 50% of the months."


def test_a_season_with_a_missing_month_is_not_compared():
    p = pair([1.0, 2.0, 4.0, 8.0], [1.0, 1.0, 1.0, 1.0])
    p.loc[p["month"] == "2012-03", "potato_usd"] = None
    assert own.season_changes(p)["year"].tolist() == [2013]


def imports(tonnes):
    return pd.DataFrame({"year": list(tonnes), "flow": "import", "partner": "World", "net_kg": pd.Series(list(tonnes.values()), dtype=float) * 1000})


def test_imports_name_2019_only_while_it_is_the_largest_year():
    f = pd.DataFrame({"month": ["2019-04", "2019-05"], "import_t": [30_000.0, 45_000.0]})
    text = own.imports_found(imports({2013: None, 2015: 40_000.0, 2019: 100_000.0}), f)
    assert "in 2019: 100,000 t, 2.5 times the next largest year on record, 2015. 75% came in April and May" in text
    assert own.imports_found(imports({2019: 100_000.0, 2027: 150_000.0}), f) == (
        "The largest year on record was 2027, with 150,000 t.")


def test_origins_and_the_quota_price():
    t = pd.DataFrame({"year": 2019, "flow": "import", "partner": ["World", "Egypt", "Germany", "India", "Other"],
                      "net_kg": [100.0, 45.0, 35.0, 5.0, 15.0]})
    assert own.origins_text(t) == "In 2019, 80% came from Egypt and Germany."
    p = pd.DataFrame({"month": own.QUOTA, "try_kg": [2.7, 3.4, 2.8, 1.8]})
    assert "2.70 TL in March to 3.40 TL in April and 2.80 TL in May. In June it was 1.80 TL." in own.quota_price_text(p)
    assert own.quota_price_text(p.iloc[1:]) == ""


def test_turkish_sentences(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    text = own.ban_found(flows(), yearly(SOLD), prices({"2023-01": 8.0}))
    assert "on iki ayın 1'inde lira olarak" in text and "Temmuz 2024'te" in text and "%90 az" in text
    assert "4 sezonun 4'ünde" in own.pair_found(pair([1.0, 1.1, 1.0, 1.1, 1.0], [1.0, 2.0, 1.0, 2.0, 1.0]))


# --- the committed data ---

@pytest.fixture(scope="module")
def tables():
    return potato.load_store("potato")


@pytest.fixture(scope="module")
def price():
    """The price as the pages show it, by month."""
    return pd.read_csv(store.REPO_ROOT / "site" / "data" / "potato" / "prices_monthly.csv").set_index("month")


@pytest.mark.committed_data
def test_the_price_is_one_name_with_one_gap(tables, price):
    assert set(tables["izmir"]["name"]) == {potato.MAIN}
    p = price.loc[:"2026-11", "try_kg"]
    assert list(p[p.isna()].index) == months("2025-03", "2025-06") and p.index[0] == "2005-01"


@pytest.mark.committed_data
def test_filling_the_gap_with_other_names_would_make_a_jump():
    """Next to the main name, the market's other potatoes were 5% cheaper before the gap and a third cheaper after it:
    no single factor brings both sides together, so nothing is joined."""
    market = store.read("izmir", "potato")
    price = lambda name: izmir.monthly(market[market["name"] == name]).set_index("month")["try_kg"]  # noqa: E731
    ratio = price("PATATES DIGER") / price(potato.MAIN)
    assert ratio[["2025-01", "2025-02"]].mean() == pytest.approx(0.95, abs=0.01)
    assert ratio[["2025-07", "2025-08"]].mean() == pytest.approx(0.68, abs=0.01)
    # PATATES, the name that ends in March 2021, was never level with it for a year
    old = (price("PATATES") / price(potato.MAIN)).dropna()
    assert old.groupby(old.index.str[:4]).mean().max() < 0.9


@pytest.mark.committed_data
def test_trade_matches_the_un_yearly_totals(tables):
    f = potato.flows_monthly(tables).set_index("month")
    sold = own.sold_by_year(potato.BUILDERS["trade_yearly"][0](tables))
    for year in (2018, 2023, 2025):
        assert f.loc[months(f"{year}-01", f"{year}-12"), "export_t"].sum() == pytest.approx(sold[year], rel=0.01)
    assert sold[2023] == pytest.approx(28_430, rel=0.01) and f.loc["2024-08", "import_t"] != 0
    assert f["import_t"].groupby(f.index.str[:4]).sum().idxmax() == "2019"


@pytest.mark.committed_data
def test_typed_totals_match_the_data(tables):
    """The ministry's 2025 report (HS 0701.90, seasons from July): 218,272, 260,445, 52,148, 14,710 and 284,134 t.
    Ours also hold seed potatoes, a few thousand tonnes a year. The source text says 292,000 t and 123,000 t."""
    f = potato.flows_monthly(tables).set_index("month")
    for year, ministry in {2020: 218_272, 2021: 260_445, 2022: 52_148, 2023: 14_710, 2024: 284_134}.items():
        ours = f.loc[months(f"{year}-07", f"{year + 1}-06"), "export_t"].sum()
        assert 0 <= ours - ministry < 9_000
    assert ours == pytest.approx(292_000, abs=500)
    # the ban page: 56,000 t from July 2022 to June 2023, where the ministry's 2026 report says 311,000 t
    assert f.loc[months("2022-07", "2023-06"), "export_t"].sum() == pytest.approx(56_000, abs=500)
    assert f.loc[months("2019-01", "2019-12"), "import_t"].sum() == pytest.approx(123_000, abs=500)


@pytest.mark.committed_data
def test_harvest_matches_the_published_change():
    """TÜİK: 6,400,000 t in 2025, 7.2% less than the 6,900,000 t of 2024; 6,200,000 t expected in 2026."""
    h = crops.table("production", "potato").set_index("year")["production_t"]
    assert h[2025] / 6_900_000 - 1 == pytest.approx(-0.0725, abs=1e-4)
    assert h[2026] / h[2025] - 1 == pytest.approx(-0.03125, abs=1e-5)


@pytest.mark.committed_data
def test_the_years_without_a_full_weight_were_worth_far_less_than_2019():
    t = pd.read_csv(store.REPO_ROOT / "site" / "data" / "potato" / "trade_yearly.csv")
    t = t[(t["flow"] == "import") & (t["partner"] == "World")].set_index("year")
    unknown = t[t["net_kg"].isna()]
    assert list(unknown.index) == [2006, 2007, 2008, 2009, 2013]
    assert round(unknown["usd"].max() / 1e6) == 17 and round(t.loc[2019, "usd"] / 1e6) == 56


@pytest.mark.committed_data
def test_the_price_often_falls_in_june(price):
    """The 2019 page says that the fall of June 2019 is not special."""
    p = price["try_kg"]
    falls = [y for y in range(2005, 2027) if p.get(f"{y}-06") < p.get(f"{y}-05")]
    assert 2019 in falls and len(falls) >= 11


@pytest.mark.committed_data
def test_the_headline_autumn_is_cheap_and_spring_is_dear(price):
    by_month = price["usd_kg"].groupby(price.index.str[5:].astype(int)).mean()
    assert by_month.idxmin() in (9, 10, 11) and by_month.idxmax() in (3, 4, 5)
