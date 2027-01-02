import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from hazelnut.crops.sunflower import data as sunflower_data
from hazelnut.crops.wheat import data as wheat_data
from hazelnut.site import crop_tables as ct
from hazelnut.site import seasons
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.site_data import stat_strip, write_site_data

NOW = datetime(2026, 11, 17, tzinfo=timezone.utc)


def daily(month, price, exchange="EDIRNE", product="bread", kg=1000.0):
    return {"date": f"{month}-10", "exchange": exchange, "price_min": price, "price_max": price,
            "price_avg": price, "quantity_kg": kg, "trades": 1, "value_try": price * kg,
            "product": product, "code": "808", "n": 1}


def trade(month, flow, code, partner, kg, usd):
    return {"date": month, "flow": flow, "hs_code": code, "partner": partner, "net_kg": kg, "usd": usd}


@pytest.fixture
def tables():
    months = pd.period_range("2005-01", "2006-12", freq="M").astype(str)
    fx = pd.DataFrame({"date": [f"{m}-01" for m in months], "eur_try": 2.0, "eur_usd": 1.25, "usd_try": 1.6})
    return {
        "tobb": pd.DataFrame([daily(m, 0.40 + i / 100, ex) for i, m in enumerate(months)
                              for ex in ("EDIRNE", "BANDIRMA")]),
        "comtrade": pd.DataFrame([
            trade("2006-01", "X", "1101", 0, 300.0, 90.0), trade("2006-01", "X", "1101", 368, 200.0, 60.0),
            trade("2006-01", "X", "1101", 760, 100.0, 30.0), trade("2006-01", "M", "1001", 0, 900.0, 180.0),
            trade("2006-01", "M", "1001", 643, 900.0, 180.0), trade("2006-02", "X", "1101", 0, np.nan, 50.0)]),
        "partners": pd.DataFrame({"partner": [0, 368, 760, 643],
                                  "name": ["World", "Iraq", "Syria", "Russian Federation"]}),
        "world": pd.DataFrame([
            {"date": "2006-01", "series": "russia_fob", "currency": "USD", "value": 0.20, "unit": "kg"},
            {"date": "2006-01", "series": "flour_retail_tr", "currency": "TRY", "value": 9.0, "unit": "kg"}]),
        "fx_daily": fx,
        "faostat_crops": pd.DataFrame([
            {"area_code": c, "area": a, "item": "Wheat", "element": "Production", "year": 2005, "unit": "t", "value": v}
            for c, a, v in [(223, "Türkiye", 20.0), (100, "India", 70.0), (79, "Germany", 10.0)]]),
        "recent_production": pd.DataFrame([
            {"crop": "wheat", "year": 2005, "production_t": 99.0, "stage": "final", "source_url": "https://x"},
            {"crop": "wheat", "year": 2006, "production_t": 21.0, "stage": "estimate", "source_url": "https://x"}]),
    }


def build(name, tables, mod=wheat_data):
    return mod.BUILDERS[name][0](tables)


@pytest.mark.parametrize("month, start, label", [
    ("2026-05", 6, "2025/26"), ("2026-06", 6, "2026/27"), ("2026-10", 11, "2025/26"), ("1999-09", 9, "1999/00")])
def test_season_labels(month, start, label):
    assert seasons.season_label(pd.Period(month, "M"), start) == label


def test_prices_are_converted_with_the_month_s_mean_rate(tables):
    p = build("prices_monthly", tables)
    assert list(p.columns) == ["month", "season", "try_kg", "usd_kg", "eur_kg", "usd_try", "eur_try", "exchanges"]
    first = p.iloc[0]
    assert (first.month, first.season, first.exchanges) == ("2005-01", "2004/05", 2)
    assert (first.try_kg, first.usd_kg, first.eur_kg) == pytest.approx((0.40, 0.25, 0.20))


def test_month_without_trades_stays_in_the_table_empty(tables):
    tables["tobb"] = tables["tobb"][tables["tobb"]["date"] != "2005-05-10"]
    p = build("prices_monthly", tables).set_index("month")
    assert np.isnan(p.loc["2005-05", "try_kg"]) and np.isnan(p.loc["2005-05", "usd_kg"])


def test_world_prices_come_in_both_currencies_without_retail(tables):
    w = build("world_monthly", tables)
    assert w.to_dict("records") == [
        {"month": "2006-01", "series": "russia_fob", "usd_kg": 0.20, "eur_kg": pytest.approx(0.16)}]


def test_premium_is_the_turkish_price_over_the_world_price(tables):
    row = build("premium_monthly", tables).iloc[0]
    assert (row.month, row.world_usd) == ("2006-01", 0.20)
    assert row.ratio == pytest.approx((0.52 / 1.6) / 0.20)


def test_trade_has_plain_flow_product_and_partner_names(tables):
    d = build("trade_monthly", tables)
    assert set(d["flow"]) == {"export", "import"} and set(d["product"]) == {"wheat", "flour"}
    assert "Iraq" in set(d["partner"])


def test_two_codes_of_one_product_are_added_up():
    raw = pd.DataFrame([trade("2024-01", "M", "151211", 643, 100.0, 90.0), trade("2024-01", "M", "151219", 643, 50.0, 60.0),
                        trade("2024-02", "M", "151211", 643, 100.0, 90.0), trade("2024-02", "M", "151219", 643, np.nan, 60.0)])
    d = build("trade_monthly", {"comtrade": raw, "partners": pd.DataFrame({"partner": [643], "name": ["Russian Federation"]})},
              sunflower_data)
    assert d["net_kg"].iloc[0] == 150.0 and d["usd"].tolist() == [150.0, 150.0]
    # A total with an unknown part is unknown, not smaller.
    assert np.isnan(d["net_kg"].iloc[1])


def test_top_partners_share_without_world(tables):
    top = build("exports_top", tables)
    assert top["partner"].tolist() == ["Iraq", "Syria"] and top["share"].tolist() == pytest.approx([2 / 3, 1 / 3])
    assert build("imports_top", tables)["partner"].tolist() == ["Russian Federation"]


def test_a_few_kilos_make_no_unit_value():
    world = pd.DataFrame([("2012-09", "import", "olive_oil", "World", kg, usd) for kg, usd in ((2, 636.0), (4_999, 30_000.0), (5_000, 25_000.0))],
                         columns=["month", "flow", "product", "partner", "net_kg", "usd"])
    assert ct.unit_values(world)["usd_per_kg"].tolist() == [5.0]
    assert ct.unit_values(world.assign(net_kg=world["net_kg"] * 10), min_tonnes=50)["usd_per_kg"].tolist() == [0.5]


@pytest.mark.parametrize("slug", sorted(load_crops()))
def test_no_committed_unit_value_comes_from_under_five_tonnes(slug):
    folder = SITE_DIR / "data" / slug
    if not (folder / "unit_values.csv").exists():
        pytest.skip("no unit values")
    trade = pd.read_csv(folder / "trade_monthly.csv")
    world = trade[trade["partner"] == "World"][["month", "flow", "product", "net_kg"]]
    shown = pd.read_csv(folder / "unit_values.csv").merge(world, on=["month", "flow", "product"])
    assert shown.loc[shown["net_kg"] < 5_000, ["month", "flow", "product", "net_kg"]].values.tolist() == []


def test_unit_value_skips_months_without_weight(tables):
    tonnes = tables["comtrade"].eval("net_kg = net_kg * 1000\nusd = usd * 1000")
    uv = build("unit_values", tables | {"comtrade": tonnes})
    assert uv.to_dict("records") == [
        {"month": "2006-01", "flow": "export", "product": "flour", "usd_per_kg": pytest.approx(0.30)},
        {"month": "2006-01", "flow": "import", "product": "wheat", "usd_per_kg": pytest.approx(0.20)}]


def test_production_ranks_countries_and_adds_recent_estimates(tables):
    p = build("production_by_year", tables)
    assert p["year"].tolist() == [2005, 2006] and p["production_t"].tolist() == [20.0, 21.0]
    assert p["rank"].iloc[0] == 2 and np.isnan(p["rank"].iloc[1])
    assert p["estimate"].tolist() == [False, True] and p["season"].tolist() == ["2005/06", "2006/07"]
    assert p["season_avg_usd"].iloc[0] == pytest.approx(np.mean([0.45 + i / 100 for i in range(12)]) / 1.6)


def test_each_configured_exchange_has_its_table(tables):
    ex = build("ex_bandirma", tables)
    assert list(ex.columns) == ["month", "season", "try_kg", "usd_kg", "trade_days", "quantity_kg"] and len(ex) == 24


def test_quality_numbers_are_written_beside_the_tables(tables, tmp_path):
    crop = load_crops()["wheat"]
    write_site_data(crop, tables, tmp_path / "wheat", NOW)
    q = json.loads((tmp_path / "wheat" / "quality.json").read_text(encoding="utf-8"))
    assert q["bread"] == {"rows": 48, "unit_fixed": 0, "dropped": 0, "dropped_kg_share": 0.0, "months_missing": 0}
    assert not (tmp_path / "wheat" / "price_range.csv").exists()


def test_stats_without_previous_month_are_null_not_nan(tables):
    crop = load_crops()["wheat"]
    tables["tobb"] = tables["tobb"][tables["tobb"]["date"] != "2006-11-10"]
    stats = stat_strip(build("prices_monthly", tables), None, local=crop.local_currency, crop_col=None)
    assert stats["as_of"] == "2006-12" and stats["usd_mom"] is None and stats["try_mom"] is None
    json.dumps(stats, allow_nan=False)


@pytest.mark.parametrize("unweighed_usd, expected", [(1.0, 300.0), (50.0, None)])
def test_a_missing_world_weight_is_the_sum_of_the_countries_when_they_cover_the_value(unweighed_usd, expected):
    # Comtrade drops the world weight when a single small country did not report one.
    rows = [("2021-11", "X", "1101", 0, 0.0, 100.0 + unweighed_usd), ("2021-11", "X", "1101", 368, 200.0, 60.0),
            ("2021-11", "X", "1101", 760, 100.0, 40.0), ("2021-11", "X", "1101", 800, 0.0, unweighed_usd)]
    tables = {"comtrade": pd.DataFrame(rows, columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"]),
              "partners": pd.DataFrame({"partner": [0, 368, 760, 800], "name": ["World", "Iraq", "Syria", "Uganda"]})}
    out = ct.trade_monthly(tables, {"1101": "flour"}).set_index("partner")["net_kg"]
    assert (pd.isna(out["World"]) if expected is None else out["World"] == expected) and pd.isna(out["Uganda"])
