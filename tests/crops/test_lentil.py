import pandas as pd
import pytest

from hazelnut.crops.lentil import analyses as own
from hazelnut.crops.lentil import data as lentil
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0, 124, 398], "name": ["World", "Canada", "Kazakhstan"]})
DATA = SITE_DIR / "data" / "lentil"


def trade(first, last, flow="X", tonnes=100.0, partner=0):
    months = pd.period_range(first, last, freq="M").astype(str)
    return pd.DataFrame([(m, flow, "071340", partner, tonnes * 1000, tonnes * 900) for m in months],
                        columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])


def flows(*rows):
    return pd.DataFrame(rows, columns=["year", "harvest_t", "imported_t", "exported_t"])


def fao(years, value=1000.0, area=223, item="Lentils, dry"):
    return pd.DataFrame({"item": item, "element": "Production", "area_code": area, "year": years, "value": value})


def test_faostat_gives_way_where_the_ministry_has_the_whole_harvest():
    f = pd.concat([fao([2023, 2024]), fao([2024], area=124), fao([2024], item="Rice")])
    kept = lentil.without_half_harvests(f, pd.DataFrame({"year": [2024]}))
    assert kept[["year", "area_code", "item"]].to_numpy().tolist() == [
        [2023, 223, "Lentils, dry"], [2024, 124, "Lentils, dry"], [2024, 223, "Rice"]]


def test_a_season_runs_from_june_to_may_and_an_import_free_month_counts_as_zero():
    days = pd.date_range("2016-01-01", "2018-12-31").strftime("%Y-%m-%d")
    fx = pd.DataFrame({"date": days, "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})
    t = pd.concat([trade("2016-05", "2018-04"), trade("2016-07", "2016-08", flow="M", tonnes=30.0)])
    d = lentil.season_flows({"comtrade": t, "partners": PARTNERS, "fx_daily": fx, "faostat_crops": fao([2015, 2016, 2017])})
    assert d.to_numpy().tolist() == [[2016, 1000, 60, 1200]]  # May 2016 alone and the 11 months of 2017 are no season


def test_the_share_assumes_every_home_grown_lentil_was_exported():
    f = flows((2015, 150, 0, 0), *((y, 100, 300, 200) for y in range(2016, 2021)))
    s = own.foreign_share(f)
    assert (s["first"], s["last"], s["grown"], s["sold"]) == (2016, 2020, 500, 1000)
    assert (s["least"], s["least_stock"], s["mixed"]) == pytest.approx((0.5, 0.35, 0.75))
    assert own.foreign_share(f.head(5)) is None


def test_a_harvest_large_enough_gets_the_other_sentence():
    f = flows(*((y, 300, 100, 200) for y in range(2015, 2021)))
    assert "large enough" in own.home_grown_found(f)
    assert "about" not in own.home_grown_found(f)


def test_the_months_after_the_notice_are_set_beside_the_same_months():
    t = pd.concat([trade("2024-01", "2025-12"), trade("2026-01", "2026-06", tonnes=150.0)])
    d = lentil.after_notice({"comtrade": t, "partners": PARTNERS})
    assert d.set_index("year")["exported_t"].to_dict() == {2024: 300, 2025: 300, 2026: 450}
    assert "more than in 2 of the 2 years before" in own.notice_found(d)


def test_no_months_after_the_notice_is_a_failed_table():
    with pytest.raises(ValueError, match="2026-04"):
        lentil.after_notice({"comtrade": trade("2024-01", "2026-03"), "partners": PARTNERS})


@pytest.mark.parametrize("gap, share, start", [(0.4, 0.17, "Not in the totals."), (-0.4, 0.17, "Not clearly."),
                                               (0.4, 0.01, "Not as a fall."), (-0.4, 0.01, "Yes, in 2022.")])
def test_the_ban_sentence_follows_the_result(gap, share, start):
    e = pd.DataFrame([{"event_key": "lentil_red_ban", "gap": gap, "months": 12, "share_as_big": share}])
    assert own.ban_found(e).startswith(start)
    assert "40%" in own.ban_found(e)


def shares(*rows):
    return pd.DataFrame(rows, columns=["year", "partner", "share"])


def test_the_supplier_sentence_knows_a_first_time():
    old = [(2023, "Canada", 0.8), (2023, "Kazakhstan", 0.1), (2024, "Canada", 0.6), (2024, "Kazakhstan", 0.3)]
    assert "for the first time" in own.suppliers_found(shares(*old, (2025, "Canada", 0.3), (2025, "Kazakhstan", 0.5)))
    assert "every year since 2023" in own.suppliers_found(shares(*old))
    two = shares(*old, (2025, "Kazakhstan", 0.5), (2025, "Canada", 0.3), (2026, "Kazakhstan", 0.5), (2026, "Canada", 0.3))
    assert "largest seller in 2 of the 4 years" in own.suppliers_found(two)


# --- the committed data ---


@pytest.mark.committed_data
def test_the_harvest_of_2024_counts_red_and_green():
    p = pd.read_csv(DATA / "production_by_year.csv").set_index("year")
    assert p.loc[[2023, 2024, 2025, 2026], "production_t"].round().tolist() == [474000, 476000, 279620, 426950]
    assert p.loc[2026, "estimate"] and not p.loc[2025, "estimate"]


@pytest.mark.committed_data
def test_the_overview_line_every_season_since_2021():
    f = pd.read_csv(DATA / "season_flows.csv").set_index("year")
    larger = f["exported_t"] > f["harvest_t"]
    assert larger.loc[2021:].all() and not larger.loc[2020]


@pytest.mark.committed_data
def test_the_overview_line_on_the_sellers():
    s = pd.read_csv(DATA / "supplier_shares.csv")
    s = s[s["year"] == 2025].set_index("partner")["share"]
    assert s["Kazakhstan"] > s["Canada"] > s["Russian Federation"] and s["Kazakhstan"] + s["Canada"] > 0.75


@pytest.mark.committed_data
def test_what_the_pages_say():
    f, red = pd.read_csv(DATA / "season_flows.csv"), pd.read_csv(DATA / "red_balance.csv")
    assert "exported 2,622,949 t. Even if" in own.home_grown_found(f)
    assert "about 26% of the exports would have been imported lentils, or 12% if" in own.home_grown_found(f)
    assert "2022/23 and 2023/24 gives 19% with the ministry's own table, red lentils only, and 21%" in own.home_grown_checks(f, red)
    assert "43% above" in own.ban_found(pd.read_csv(DATA / "event_effects.csv"))
    assert "sold 260,044 t, against 164,286 t" in own.notice_found(pd.read_csv(DATA / "after_notice.csv"))
