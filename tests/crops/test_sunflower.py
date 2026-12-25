import numpy as np
import pandas as pd
import pytest

from hazelnut.crops.sunflower import analyses as own
from hazelnut.crops.sunflower import data as sunflower_data

PARTNERS = pd.DataFrame({"partner": range(9), "name": ["World", "Russian Federation", "Ukraine", "Romania", "Bulgaria",
                                                      "Moldova", "Serbia", "Iraq", "Syria"]})


def build(name, rows):
    return sunflower_data.BUILDERS[name][0]({"comtrade": pd.DataFrame(rows), "partners": PARTNERS})


def trade(month, flow, code, partner, kg):
    return {"date": month, "flow": flow, "hs_code": code, "partner": partner, "net_kg": kg, "usd": 1.0}


def year_of(year, flow, code, partner, kg):
    return [trade(f"{year}-{m:02d}", flow, code, partner, kg) for m in range(1, 13)]


def test_oil_is_the_sum_of_both_codes():
    rows = (year_of(2022, "M", "151211", 0, 3000.0) + year_of(2022, "M", "151219", 0, 1000.0)
            + year_of(2022, "X", "151219", 0, 2000.0) + year_of(2022, "M", "1206", 0, 9000.0)
            + year_of(2022, "M", "151211", 1, 3000.0))
    f = build("oil_flows", rows)
    assert list(f.columns) == ["year", "imported_t", "exported_t", "export_import_ratio"]
    assert f.iloc[0].tolist() == pytest.approx([2022, 48.0, 24.0, 0.5])


def test_flows_skip_years_without_twelve_months():
    rows = year_of(2022, "M", "151211", 0, 3000.0) + year_of(2023, "M", "151211", 0, 3000.0)[:11]
    assert build("oil_flows", rows)["year"].tolist() == [2022]


def test_oil_is_unknown_when_one_code_has_value_but_no_weight():
    rows = year_of(2022, "M", "151211", 0, 3000.0) + year_of(2022, "M", "151219", 0, 1000.0)
    rows[0]["net_kg"] = 0.0
    assert np.isnan(build("oil_flows", rows)["imported_t"].iloc[0])


def test_ratio_is_empty_without_imports():
    f = build("oil_flows", year_of(2022, "X", "151219", 0, 2000.0))
    assert f["imported_t"].iloc[0] == 0 and np.isnan(f["export_import_ratio"].iloc[0])


def test_oil_partners_rank_each_flow():
    rows = [trade("2024-01", "M", "151211", 1, 300.0), trade("2024-01", "M", "151219", 2, 100.0),
            trade("2024-01", "X", "151219", 7, 50.0), trade("2024-01", "X", "151219", 0, 50.0)]
    p = build("oil_partners", rows)
    assert list(p.columns) == ["flow", "partner", "net_kg", "usd", "share"]
    assert list(zip(p["flow"], p["partner"], p["share"])) == [
        ("import", "Russian Federation", 0.75), ("import", "Ukraine", 0.25), ("export", "Iraq", 1.0)]


def test_supplier_shares_sum_to_one():
    rows = [trade(m, "M", code, p, 100.0 * p) for m in ("2022-01", "2022-03", "2022-04")
            for code in ("1206", "151211", "151219") for p in range(1, 9)]
    rows += [trade("2022-01", "M", "1206", 0, 3600.0), trade("2022-01", "X", "1206", 1, 5.0),
             trade("2019-12", "M", "1206", 1, 5.0)]
    s = build("supplier_shares", rows)
    assert list(s.columns) == ["quarter", "product", "partner", "share"]
    assert set(s["quarter"]) == {"2022Q1", "2022Q2"} and set(s["product"]) == {"seed", "oil"}
    assert s.groupby(["quarter", "product"])["share"].sum().tolist() == pytest.approx([1.0] * 4)
    # The smallest suppliers are one group.
    assert "Other" in set(s["partner"]) and not {"World", "Russian Federation"} & set(s["partner"])


def test_same_suppliers_are_named_in_every_quarter():
    rows = [trade(m, "M", "1206", p, 1000.0 if p == big else 10.0) for m, big in (("2022-01", 1), ("2022-04", 8))
            for p in range(1, 9)]
    s = build("supplier_shares", rows)
    names = s.groupby("quarter")["partner"].agg(set)
    assert names["2022Q1"] == names["2022Q2"] >= {"Russian Federation", "Syria"}


def test_tables_without_a_month_column_have_a_date():
    tables = {"comtrade": pd.DataFrame([trade("2024-02", "M", "1206", 1, 1.0), trade("2024-01", "X", "151219", 7, 1.0)])}
    assert sunflower_data.AS_OF["supplier_shares"](tables) == "2024-02"
    assert sunflower_data.AS_OF["oil_partners"](tables) == "2024-01"


# --- what the analysis pages say ---

def month_names(start, n):
    return pd.period_range(start, periods=n, freq="M").astype(str)


def test_europe_measures_monthly_changes():
    level = np.cumprod(1 + np.tile([0.05, -0.03, 0.02, -0.04], 9))
    d = pd.DataFrame({"month": month_names("2020-01", 36), "local_usd": level, "world_usd": level / 1.1, "ratio": 1.1})
    assert own.change_correlation(d) == pytest.approx(1.0)
    assert "move together closely" in own.europe_found(d) and "1.10" in own.europe_found(d)


def test_changes_are_not_measured_across_a_gap():
    d = pd.DataFrame({"month": ["2020-01", "2020-02", "2020-06"], "local_usd": [1.0, 1.1, 9.0],
                      "world_usd": [1.0, 1.1, 1.0]})
    assert len(own.monthly_changes(d)) == 1


def test_oil_sentence_names_both_partners():
    flows = pd.DataFrame({"year": [2023, 2024], "imported_t": [900.0, 1000.0], "exported_t": [600.0, 700.0],
                          "export_import_ratio": [0.67, 0.7]})
    partners = pd.DataFrame({"flow": ["import", "import", "export"], "partner": ["Ukraine", "Other", "Iraq"],
                             "share": [0.4, 0.6, 0.5]})
    text = own.oil_found(flows, partners)
    assert "2024" in text and "70%" in text and "Ukraine" in text and "Iraq" in text


def test_war_shock_measures_from_the_month_before():
    p = pd.DataFrame({"month": month_names("2022-01", 8), "usd_kg": [.6, .7, .9, .8, .7, np.nan, .5, .4]})
    text = own.war_found(p, "2022-02-24")
    assert "50%" in text and "March 2022" in text and "July 2022" in text


def test_one_low_month_is_not_a_return():
    # Sunflower 2022: May fell below January on one exchange, June was back up, August stayed down.
    p = pd.DataFrame({"month": month_names("2022-01", 9), "usd_kg": [.689, .697, .995, .903, .686, .776, np.nan, .662, .586]})
    assert "August 2022" in own.war_found(p, "2022-02-24")


def test_every_provider_is_named():
    names = " | ".join(row[0] for row in sunflower_data.workbook_sources())
    assert all(p in names for p in ("TOBB", "Comtrade", "FPMA", "FAOSTAT", "Central Bank"))


def test_the_off_season_has_no_price():
    assert sunflower_data.CROP.gap_months == (4, 5, 6, 7) and sunflower_data.CROP.max_lag_months == 5
