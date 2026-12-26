"""Cotton and yarn: the tables behind its two own analyses, and what their pages say."""

import numpy as np
import pandas as pd
import pytest

from hazelnut import crops
from hazelnut.crops.cotton import analyses as own
from hazelnut.crops.cotton import data as cotton
from hazelnut.forecast.dataset import DATA_DIR
from hazelnut.ingest import store
from hazelnut.site import i18n

PARTNERS = pd.DataFrame({"partner": [0, 842], "name": ["World", "USA"]})


def months(first, last):
    return list(pd.period_range(first, last, freq="M").astype(str))


def trade(rows):
    return pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])


def tables(import_lag=3):
    """A world price that wanders, and cotton imported at 90% of the world price ``import_lag`` months before."""
    span = months("2015-01", "2020-12")
    price = np.exp(np.cumsum(np.random.default_rng(1).normal(0, 0.05, len(span))))
    world = pd.DataFrame({"date": span, "series": "cotton_a", "currency": "USD", "value": price, "unit": "kg"})
    rows = [(m, "M", "5201", 0, 1e6, 0.9e6 * price[i - import_lag]) for i, m in enumerate(span) if i >= import_lag]
    days = pd.date_range("2015-01-01", "2020-12-31")
    fx = pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})
    return {"world": world, "comtrade": trade(rows), "partners": PARTNERS, "fx_daily": fx}


def test_the_pages_start_in_2005_though_the_world_bank_starts_in_1960(tmp_path):
    source = pd.DataFrame({"date": ["1960-01", "2004-12", "2005-01"], "series": "cotton_a", "currency": "USD",
                           "value": [0.6, 1.0, 1.1], "unit": "kg"})
    folder = tmp_path / "world" / "cotton"
    folder.mkdir(parents=True)
    for month, row in source.groupby("date"):
        row.to_csv(folder / f"{month[:4]}.csv", index=False)
    assert cotton.load_store("cotton", tmp_path)["world"]["date"].tolist() == ["2005-01"]


def test_import_price_sets_the_import_value_beside_the_earlier_world_price():
    p = cotton.import_price(tables())
    assert p["month"].iloc[0] == "2015-04"
    assert p["gap"].to_numpy() == pytest.approx(-0.1)
    assert p["world_before_usd"].iloc[3] == pytest.approx(p["world_usd"].iloc[0])


@pytest.mark.parametrize("lag", [0, 3, 5])
def test_lag_fit_finds_the_lag_that_was_put_in(lag):
    fit = cotton.lag_fit(tables(lag))
    assert fit.loc[fit["r"].idxmax(), "lag"] == lag
    assert fit["r"].max() == pytest.approx(1)


def test_flows_yearly_joins_the_two_yarn_codes():
    rows = [("2024", "M", "5201", 0, 1000e3, 2000e3), ("2024", "X", "5201", 0, 100e3, 200e3),
            ("2024", "M", "5205", 0, 50e3, 1.0), ("2024", "X", "5205", 0, 80e3, 300e3), ("2024", "X", "5206", 0, 20e3, 100e3)]
    f = cotton.flows_yearly({"trade_yearly": trade(rows), "partners": PARTNERS}).iloc[0]
    assert f[["year", "cotton_in_t", "cotton_out_t", "yarn_in_t", "yarn_out_t"]].tolist() == [2024, 1000, 100, 50, 100]
    assert f[["cotton_in_usd_kg", "yarn_out_usd_kg"]].tolist() == [2.0, 4.0]


# --- what the analysis pages say ---

FLOWS = pd.DataFrame({"year": [2022, 2023, 2024], "cotton_in_t": 1000.0, "yarn_in_t": [90.0, 60.0, 40.0],
                      "yarn_out_t": [50.0, 55.0, 70.0], "cotton_in_usd_kg": 1.7, "yarn_out_usd_kg": 3.0})


def test_cotton_to_yarn_says_whether_more_yarn_was_sold_than_bought():
    text = own.cotton_to_yarn_found(FLOWS)
    assert "In 2024 Turkey bought 1,000 t of raw cotton at $1.70" in text and "70 t of yarn at $3.00" in text
    assert "By weight it sold more yarn than it bought (40 t), as in 1 of the 3 years since 2022" in text
    before = own.cotton_to_yarn_found(FLOWS[FLOWS["year"] < 2024])
    assert "By weight it bought more yarn than it sold (60 t), as in 2 of the 2 years" in before


def test_duty_found_leaves_out_the_month_it_began_in():
    m = pd.DataFrame({"month": months("2007-07", "2010-07")})
    m["tonnes"] = [10.0] * 12 + [999.0] + [4.0] * 12 + [7.0] * 12
    text = own.duty_found(m)
    assert "fell 60%, from 120 t to 48 t" in text and "risen to 84 t" in text
    assert own.duty_found(m.assign(tonnes=[4.0] * 13 + [10.0] * 24)) is None  # no fall
    assert own.duty_found(m.drop(index=3)) is None  # a month is missing
    assert own.duty_found(m.assign(tonnes=[10.0] * 13 + [4.0] * 12 + [3.0] * 12)) is None  # no rise after it


def fit(best):
    return pd.DataFrame({"lag": range(7), "r": [0.9 if lag == best else 0.5 for lag in range(7)], "months": 100})


def test_import_price_found_names_the_lag_that_fits_best():
    prices = pd.DataFrame({"gap": [-0.02, -0.01, 0.05]})
    text = own.import_price_found(fit(3), prices)
    assert "In about 3 months" in text and "0.90, against 0.50" in text and "more than 1.0% below" in text
    assert "above" in own.import_price_found(fit(3), -prices)
    assert "In about 2 months" in own.import_price_found(fit(2), prices)
    assert "Within the month" in own.import_price_found(fit(0), prices)


def test_import_price_found_gives_a_range_when_neighbours_fit_as_well():
    near = fit(3)
    near.loc[near["lag"].isin([2, 4]), "r"] = 0.88
    assert "In 2 to 4 months, best at about 3 (" in own.import_price_found(near, pd.DataFrame({"gap": [0.01]}))


def test_turkish_puts_the_percent_sign_first(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert "3 yılın 1'inde" in own.cotton_to_yarn_found(FLOWS)
    assert "%1,0 altından" in own.import_price_found(fit(3), pd.DataFrame({"gap": [-0.01]}))


# --- the committed data ---

@pytest.fixture(scope="module")
def stored():
    if not (DATA_DIR / "fx_daily.csv").exists():
        pytest.skip("exchange rates are not in git")
    return cotton.load_store("cotton") | {"fx_daily": pd.read_csv(DATA_DIR / "fx_daily.csv")}


@pytest.mark.committed_data
def test_the_record_month_is_march_2011():
    """The ICAC puts the Cotlook A Index's record on 8 March 2011, at 2.44 dollars a pound (5.38 a kilo)."""
    w = store.read("world", "cotton")
    top = w.loc[w["value"].idxmax()]
    assert top["date"] == "2011-03" and top["value"] < 2.44 * 2.20462


@pytest.mark.committed_data
def test_the_import_value_follows_three_months_later(stored):
    f = cotton.lag_fit(stored).set_index("lag")["r"]
    assert f.idxmax() == cotton.LAG and f[cotton.LAG] == pytest.approx(0.94, abs=0.02)


@pytest.mark.committed_data
def test_monthly_trade_adds_up_to_the_yearly_figures(stored):
    """Only after the doubled months are corrected."""
    yearly = cotton.flows_yearly(stored).set_index("year")["cotton_in_t"]
    t = cotton.BUILDERS["trade_monthly"][0](stored)
    t = t[(t["flow"] == "import") & (t["product"] == "cotton_lint") & (t["partner"] == "World")]
    for year in (2016, 2018, 2025):
        assert t.loc[t["month"].str.startswith(str(year)), "net_kg"].sum() / 1000 == pytest.approx(yearly[year], rel=2e-3)


@pytest.mark.committed_data
def test_harvest_is_seed_cotton_and_joins_the_ministry_figures():
    """Agriculture ministry: 2,243,000 t in 2024, the same as FAOSTAT, 1,935,000 t in 2025 (-13.7%)."""
    copied = crops.table("production", "cotton").set_index("year")["production_t"]
    assert copied[2025] / 2_243_000 - 1 == pytest.approx(-0.1373, abs=1e-4)
