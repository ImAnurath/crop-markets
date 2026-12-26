import numpy as np
import pandas as pd
import pytest

from hazelnut.crops.pistachio import analyses as own
from hazelnut.crops.pistachio import data as pistachio_data
from hazelnut.site import i18n

PARTNERS = pd.DataFrame({"partner": [0, 842], "name": ["World", "USA"]})


def months(first, last):
    return pd.period_range(first, last, freq="M").astype(str)


def trade(first, last, flow, code, kg, usd=1.0):
    return [{"date": m, "flow": flow, "hs_code": code, "partner": 0, "net_kg": kg, "usd": usd} for m in months(first, last)]


def tables(rows):
    return {"comtrade": pd.DataFrame(rows), "partners": PARTNERS}


def both(first, last, imported=(1000.0, 1000.0), exported=(1000.0, 1000.0)):
    """A month's (in shell, kernel) kilos for each flow."""
    return [row for flow, kilos in (("M", imported), ("X", exported)) for code, kg in zip(("080251", "080252"), kilos)
            for row in trade(first, last, flow, code, kg)]


def test_a_kilo_of_kernels_counts_as_two_in_shell():
    b = pistachio_data.nut_balance(tables(both("2020-01", "2020-12", (1000.0, 500.0), (1000.0, 1500.0))))
    assert list(b.columns) == ["year", "imported_t", "exported_t", "ceiling"]
    assert b.iloc[0].tolist() == pytest.approx([2020, 24.0, 48.0, 0.5])


def test_the_ceiling_is_never_above_all_of_the_exports():
    b = pistachio_data.nut_balance(tables(both("2020-01", "2020-12", (9000.0, 0.5), (1000.0, 500.0))))
    assert b["ceiling"].tolist() == [1.0]


def test_unfinished_years_and_unknown_weights_are_left_out():
    rows = both("2020-01", "2022-08")
    next(r for r in rows if r["date"] == "2021-03" and r["flow"] == "M")["net_kg"] = 0.0  # value without a weight
    assert pistachio_data.nut_balance(tables(rows))["year"].tolist() == [2020]


def test_the_old_shared_code_is_not_counted():
    rows = trade("2011-01", "2011-12", "X", "080250", 5000.0) + both("2012-01", "2012-12")
    assert pistachio_data.nut_balance(tables(rows))["year"].tolist() == [2012]


def harvest_tables(harvests):
    rows = both("2012-01", "2016-08", exported=(1000.0, 0.0001)) + trade("2014-09", "2015-08", "X", "080251", 1000.0)
    days = months("2012-09", "2016-08")
    farm = pd.DataFrame({"date": days, "product": "pistachio", "try_kg": [10.0 if m < "2014-09" else 20.0 for m in days]})
    fx = pd.DataFrame({"date": [f"{m}-01" for m in days], "usd_try": 2.0, "eur_try": 3.0, "eur_usd": 1.5})
    fao = pd.DataFrame([{"area_code": 223, "area": "Türkiye", "item": "Pistachios, in shell", "element": "Production",
                         "year": y, "unit": "t", "value": v} for y, v in harvests.items()])
    tobb = pd.DataFrame([{"date": f"{m}-10", "exchange": "GAZIANTEP", "price_min": 10.0, "price_max": 10.0, "price_avg": 10.0,
                          "quantity_kg": 1000.0, "trades": 1, "value_try": 10000.0, "product": "inshell", "code": 903, "n": 1}
                         for m in days])
    return tables(rows) | {"farm": farm, "fx_daily": fx, "faostat_crops": fao, "tobb": tobb}


def test_harvest_years_line_up_with_the_season_after_the_harvest():
    y = pistachio_data.harvest_years(harvest_tables({2012: 100.0, 2013: 50.0, 2014: 150.0, 2016: 90.0})).set_index("year")
    assert y.loc[2013, "harvest_change"] == -0.5 and y.loc[2014, "harvest_change"] == 2.0
    assert y.loc[2014, "export_t"] == pytest.approx(24.0) and y.loc[2014, "export_change"] == pytest.approx(1.0)
    assert y.loc[2014, "farm_change"] == pytest.approx(1.0)
    # 2015 has no harvest figure: no change is made up for it or the year after.
    assert np.isnan(y.loc[2015, "harvest_change"]) and np.isnan(y.loc[2016, "harvest_change"])
    assert np.isnan(y.loc[2016, "export_t"])  # the season has not started


def years(**columns):
    return pd.DataFrame({"year": range(2010, 2010 + len(columns["harvest_change"]))} | columns)


SWING = [0.5, -0.5, 0.6, -0.4, 0.5, -0.5]


def test_years_found_counts_the_turns_and_names_both_reactions():
    text = own.years_found(years(harvest_change=SWING, export_change=SWING, farm_change=[-x for x in SWING]))
    say = "pistachio.analyses.good_and_bad_years"
    assert text == " ".join([i18n.t(f"{say}.found_cycle", year=2010, falls=3, n=3, share="100%"),
                             i18n.t(f"{say}.export_strong", r="1.00", n=6), i18n.t(f"{say}.farm_strong", r="−1.00", n=6)])


def test_only_rises_with_a_known_next_harvest_are_counted():
    # Rises in 2010, 2011, 2013 and 2015; nothing is known after 2013 and 2015.
    assert own.turns(years(harvest_change=[0.1, 0.2, -0.1, 0.3, np.nan, 0.4])) == (1, 2)


def test_two_falls_in_three_rises_is_what_chance_gives():
    changes = [0.1, -0.1, 0.1, -0.1, 0.1, 0.1, -0.1]  # 3 of 4: a cycle; without the last fall, 2 of 3
    nothing = dict(export_change=[np.nan] * 7, farm_change=[np.nan] * 7)
    assert own.years_found(years(harvest_change=changes, **nothing)).startswith("Usually: since 2010, 3 of 4")
    changes[-1] = np.nan
    assert own.years_found(years(harvest_change=changes, **nothing)).startswith("Not reliably: since 2010, 2 of 3")


def test_a_link_the_wrong_way_round_is_none():
    text = own.years_found(years(harvest_change=SWING, export_change=[-x for x in SWING], farm_change=SWING))
    assert "no clear link with the harvest" in text and "farm price shows no clear link" in text


def test_steady_harvests_have_no_cycle():
    assert "Not reliably" in own.years_found(years(harvest_change=[0.1, 0.2, 0.3, 0.4], export_change=[np.nan] * 4,
                                                   farm_change=[np.nan] * 4))


@pytest.mark.parametrize("imported, start", [(50.0, "At most 50% in 2021; the real share is unknown."), (100.0, "Nobody knows: ")])
def test_nuts_found(imported, start):
    b = pd.DataFrame({"year": [2020, 2021], "imported_t": [1.0, imported], "exported_t": 100.0, "ceiling": [0.01, imported / 100]})
    assert own.nuts_found(b).startswith(start)
    assert own.nuts_found(b.iloc[:0]) is None


def test_imports_after_compares_the_same_months():
    m = months("2023-01", "2024-08")
    imports = pd.DataFrame({"month": m, "import_t": [10.0 if x < "2024-01" else 15.0 for x in m]})
    assert own.imports_after(imports, "2023-12-20") == (8, pytest.approx(0.5))
    assert "then changed by +50%" in own.imports_text(imports, "2023-12-20")
    assert own.imports_after(imports, "2024-05-01") is None  # too few months yet


def test_no_jump_is_said_when_imports_did_not_rise():
    m = months("2023-01", "2024-08")
    assert "did not jump" in own.imports_text(pd.DataFrame({"month": m, "import_t": 10.0}), "2023-12-20")


def test_kernels_text_uses_the_latest_month_with_all_three():
    k = pd.DataFrame({"month": ["2026-07", "2026-08", "2026-09"], "exchange_usd": [40.0, 41.0, 42.0],
                      "export_usd": [18.0, 16.5, np.nan], "import_usd": [14.0, 16.6, np.nan]})
    text = own.kernels_text(k)
    assert all(part in text for part in ("August 2026", "$16.50", "$16.60", "$41.00"))


def test_a_month_needs_three_trading_days_of_the_product():
    def sale(day, product="inshell", exchange="GAZIANTEP"):
        return {"date": day, "product": product, "exchange": exchange}

    sales = pd.DataFrame([sale("2009-10-01"), sale("2009-10-01", exchange="SANLIURFA"), sale("2009-10-02"),
                          *(sale(f"2009-10-0{d}", "kernel") for d in (1, 2, 3)), *(sale(f"2009-11-0{d}") for d in (1, 2, 3))])
    kept = pistachio_data.enough_days(sales)
    assert sorted(set(zip(kept["product"], kept["date"].str[:7]))) == [("inshell", "2009-11"), ("kernel", "2009-10")]


@pytest.mark.committed_data
def test_the_store_has_no_month_with_too_few_days():
    raw, kept = pistachio_data.ct.load_store("pistachio")["tobb"], pistachio_data.load_store("pistachio")["tobb"]
    months = lambda t: set(t.loc[t["product"] == "inshell", "date"].astype(str).str[:7])  # noqa: E731
    dropped = months(raw) - months(kept)
    assert len(dropped) == 24 and "2009-10" in dropped and max(dropped) == "2011-10"


@pytest.mark.committed_data
def test_counted_turns_of_the_real_harvests():
    """FAO since 2005 and the ministry's 2025 figure: only 2005 and 2015 rose again the year after."""
    t = pistachio_data.load_store("pistachio") | {
        name: pd.read_csv(pistachio_data.ct.store.REPO_ROOT / "data" / folder / file)
        for name, (folder, file) in pistachio_data.INPUT_FILES.items()}
    t["recent_production"] = pistachio_data.ct.crop_folders.table("production")
    assert own.turns(pistachio_data.harvest_years(t)) == (9, 11)


@pytest.mark.committed_data
def test_published_figures():
    """UN Comtrade's yearly totals for Turkey in 2025 (in shell 38,603 t, kernels 12,293 t imported) against our
    corrected monthly rows, and the 2025 harvest in the ministry's table."""
    t = pistachio_data.load_store("pistachio")
    y = pistachio_data.ct.trade_yearly(t, pistachio_data.SPEC.products)
    row = y[(y["year"] == 2025) & (y["flow"] == "import") & (y["product"] == "pistachio_inshell") & (y["partner"] == "World")]
    assert row["net_kg"].iloc[0] == pytest.approx(38_602_988)
    b = pistachio_data.nut_balance(t).set_index("year")
    assert b.loc[2025, "imported_t"] == pytest.approx(38_603 + 2 * 12_293, rel=0.001)
    assert b.loc[2025, "ceiling"] == 1
    made = pistachio_data.ct.crop_folders.table("production", "pistachio").set_index("year")["production_t"]
    assert made[2025] == 147_269
