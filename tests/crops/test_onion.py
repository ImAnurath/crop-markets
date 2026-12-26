import pandas as pd
import pytest

from hazelnut import crops
from hazelnut.crops.onion import analyses as own
from hazelnut.crops.onion import data as onion
from hazelnut.ingest import izmir, store
from hazelnut.site import i18n

PARTNERS = pd.DataFrame({"partner": [0, 818], "name": ["World", "Egypt"]})


def months(first, last):
    return list(pd.period_range(first, last, freq="M").astype(str))


def prices(changed=None):
    span = months("2022-11", "2023-09")
    lira = dict.fromkeys(span, 8.0) | {"2022-11": 7.0} | (changed or {})
    return pd.DataFrame({"month": span, "try_kg": [lira[m] for m in span], "usd_kg": [lira[m] / 20 for m in span]})


def flows(during=100.0, before=(400.0, 300.0, 400.0, 500.0, 400.0)):
    """Exports of the same tonnage in every month of a season (December to November), imports in 2019 and 2026."""
    level = dict(zip(range(2017, 2022), before)) | {2022: during}
    span = months("2017-12", "2026-08")
    sold = [level.get(int(m[:4]) - (m[5:] != "12"), 50.0) for m in span]
    bought = [{"2019-02": 90_000.0, "2019-03": 38_000.0, "2026-07": 47_360.0, "2021-01": 900.0}.get(m) for m in span]
    return pd.DataFrame({"month": span, "export_t": sold, "import_t": bought})


HARVEST = pd.DataFrame({"year": [2017, 2018, 2025, 2026], "production_t": [2000.0, 1800.0, 3000.0, 2100.0]})


def test_flows_are_world_totals_and_a_month_without_a_row_is_unknown():
    rows = [("2020-01", "X", "070310", 0, 5000.0, 1.0), ("2020-03", "X", "070310", 0, 7000.0, 1.0),
            ("2020-03", "M", "070310", 0, 2000.0, 1.0)]
    trade = pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])
    f = onion.flows_monthly({"comtrade": trade, "partners": PARTNERS}).set_index("month")
    assert f.loc["2020-01", "export_t"] == 5 and f.loc["2020-03", "import_t"] == 2
    assert f.loc["2020-02"].isna().all() and pd.isna(f.loc["2020-01", "import_t"])


def test_a_few_crates_have_no_value_per_kilo():
    rows = [("2023-05", "X", "070310", 0, 4_999.0, 9000.0), ("2023-06", "X", "070310", 0, 5_000.0, 1000.0)]
    trade = pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])
    values = onion.unit_values({"comtrade": trade, "partners": PARTNERS})
    assert values[["month", "usd_per_kg"]].values.tolist() == [["2023-06", 0.2]]


def test_ban_compares_the_same_ten_months():
    text = own.ban_found(flows(), prices({"2023-01": 7.35}))
    assert "It came closest in January 2023: 5.0% above, in dollars." in text
    assert "Not visibly" in text and "1,000 t" in text and "75% below" in text and "less than in any" in text
    assert "less than in any" not in own.ban_found(flows(before=(90.0, 300.0, 400.0, 500.0, 400.0)), prices())
    assert "were not below" in own.ban_found(flows(during=900.0), prices())
    f = flows()
    f.loc[f["month"] == "2023-01", "export_t"] = 250.0
    assert "The largest month was January 2023, with 200 t." in own.ban_found(f, prices())


def test_ban_counts_the_months_below_novembers_price():
    text = own.ban_found(flows(), prices({"2023-01": 6.0, "2023-02": 5.0}))
    assert "not clear" in text and "in 2 of 10 months in lira, and in 2 in dollars" in text
    assert own.ban_found(flows(), prices().iloc[:-1]) is None  # a month is missing


def test_waves_name_the_years_and_the_unfinished_one():
    text = own.waves_found(flows(), HARVEST)
    assert "in 2 years: 128,000 t in 2019 and 47,400 t in 2026 (to August 2026)" in text
    assert "The next largest year was 2021, with 900 t." in text and "fell more" not in text
    assert "cut the import duty" in text and "down 10% in 2018, and an estimated 30% in 2026" in text


def test_waves_claim_the_duty_only_for_the_two_known_years():
    f = flows()
    f.loc[f["month"] == "2021-01", "import_t"] = 20_000.0
    text = own.waves_found(f, HARVEST)
    assert "in 3 years" in text and "duty" not in text and "harvest" not in text
    assert "Almost never" in own.waves_found(f.assign(import_t=1.0), HARVEST)
    assert "harvest" not in own.waves_found(flows(), HARVEST.assign(production_t=2000.0))


def test_waves_name_the_larger_harvest_falls_without_imports():
    past = pd.DataFrame({"year": [2016, 2020, 2021, 2023, 2024], "production_t": [2000.0, 2000.0, 1000.0, 1000.0, 990.0]})
    text = own.waves_found(flows(), pd.concat([HARVEST, past]))
    assert "But after 2021, when" in text  # 2023 follows a gap, 2024 fell less


def test_origins_and_the_duty_free_price():
    t = pd.DataFrame({"year": 2019, "flow": "import", "partner": ["World", "Egypt", "Uzbekistan", "Iran", "Other"],
                      "net_kg": [100.0, 45.0, 35.0, 5.0, 15.0]})
    assert own.origins_text(t) == "In 2019, 80% came from Egypt and Uzbekistan."
    p = pd.DataFrame({"month": ["2019-01", "2019-04", "2019-05"], "try_kg": [2.0, 3.5, 1.5]})
    assert "2.00 TL in January to 3.50 TL in April. In May it was 1.50 TL." in own.duty_free_price_text(p)
    assert own.duty_free_price_text(p.iloc[:1]) == ""


def test_turkish_sentences(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert "ortalamasından %75 az" in own.ban_found(flows(), prices())
    assert "2019 yılında 128.000 ton" in own.waves_found(flows(), HARVEST)


# --- the committed data ---

@pytest.mark.committed_data
def test_trade_matches_the_un_yearly_totals():
    """The UN's yearly totals for HS 0703.10: 127,966 t bought in 2019; December 2018 is counted twice in the raw months."""
    tables = onion.load_store("onion")
    f = onion.flows_monthly(tables)
    year = f["month"].str[:4]
    y = tables["trade_yearly"]
    sold = y[(y["partner"] == 0) & (y["flow"] == "X") & (y["date"].astype(str) == "2018")]["net_kg"].sum() / 1000
    assert f.loc[year == "2019", "import_t"].sum() == pytest.approx(127_966, rel=1e-3)
    assert f.loc[year == "2018", "export_t"].sum() == pytest.approx(sold, rel=1e-3)
    assert list(own.waves(f).index) == [2019, 2026]


@pytest.mark.committed_data
def test_typed_export_totals_match_the_data():
    """The texts set the ministry's 91,000 t and 185,000 t beside our own totals of the same months."""
    sold = onion.flows_monthly(onion.load_store("onion")).set_index("month")["export_t"]
    assert sold[months("2022-09", "2023-08")].sum() == pytest.approx(75_000, abs=500)
    assert sold[months("2025-09", "2026-08")].sum() == pytest.approx(112_000, abs=500)
    assert sold["2023-09"] > sold["2023-08"] * 10


@pytest.mark.committed_data
def test_harvest_matches_the_published_change():
    """TÜİK: 2,889,931 t in 2025, 9.8% more than the 2,632,000 t of 2024; 2,000,000 t expected in 2026, 30.8% less."""
    h = crops.table("production", "onion").set_index("year")["production_t"]
    assert h[2025] / 2_632_000 - 1 == pytest.approx(0.0980, abs=1e-4)
    assert h[2026] / h[2025] - 1 == pytest.approx(-0.3079, abs=1e-4)


@pytest.mark.committed_data
def test_the_izmir_price_stayed_above_novembers_level():
    p = izmir.monthly(store.read("izmir", "onion"))
    p = p[p["product"] == "dry"].assign(usd_kg=lambda d: d["try_kg"])
    assert own.below_before(p, "try_kg") == 0
    assert set(months("2005-01", "2026-11")) <= set(p["month"])
