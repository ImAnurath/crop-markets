import pandas as pd
import pytest

from hazelnut import crops
from hazelnut.crops.dried_apricot import analyses as own
from hazelnut.crops.dried_apricot import data as apricot
from hazelnut.forecast.dataset import DATA_DIR
from hazelnut.site import crop_tables as ct
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

PARTNERS = pd.DataFrame({"partner": [0], "name": ["World"]})


def trade(first, last, tonnes=100.0, usd=200_000.0):
    months = pd.period_range(first, last, freq="M").astype(str)
    return pd.DataFrame([(m, "X", "081310", 0, tonnes * 1000, usd) for m in months],
                        columns=["date", "flow", "hs_code", "partner", "net_kg", "usd"])


def farm(months, usd=0.5):
    """Fresh apricots at the given dollars, with a dollar at 2 TL."""
    days = pd.date_range("2020-01-01", "2021-12-31")
    return {"farm": pd.DataFrame({"date": months, "product": "fresh", "try_kg": usd * 2}), "partners": PARTNERS,
            "fx_daily": pd.DataFrame({"date": days.strftime("%Y-%m-%d"), "usd_try": 2.0, "eur_try": 4.0, "eur_usd": 2.0})}


def test_a_season_runs_from_august_to_july_and_must_be_whole():
    s = apricot.season_trade({"comtrade": trade("2020-07", "2021-09"), **farm(["2020-06", "2020-07", "2020-08"])})
    assert s["year"].tolist() == [2020]
    assert s.iloc[0][["exported_t", "export_usd", "usd_kg"]].tolist() == [1200, 2_400_000, 2]
    assert s["fresh_usd_kg"].tolist() == [0.5]


def test_a_harvest_without_all_three_months_has_no_farm_price():
    s = apricot.season_trade({"comtrade": trade("2020-08", "2021-07"), **farm(["2020-05", "2020-06", "2020-07"])})
    assert s["fresh_usd_kg"].isna().all()


def test_a_season_with_an_unknown_weight_has_no_weight():
    t = trade("2020-08", "2021-07")
    t.loc[3, "net_kg"] = None
    s = apricot.season_trade({"comtrade": t, **farm(["2020-06"])})
    assert s["exported_t"].isna().all() and s["usd_kg"].isna().all()


def test_hand_copied_harvests_only_fill_the_years_after_faostat():
    fao = pd.DataFrame({"item": "Apricots", "element": "Production", "area_code": [ct.TURKEY, ct.TURKEY, 1],
                        "year": [2023, 2024, 2024], "value": [5.0, 6.0, 99.0]})
    hand = pd.DataFrame({"year": [2024, 2025], "fresh_t": [7.0, 8.0], "estimate": [False, True], "source_url": "https://x"})
    out = apricot.fresh_harvest({"faostat_crops": fao, "fresh_harvest": hand})
    assert dict(zip(out["year"], out["fresh_t"])) == {2023: 5, 2024: 6, 2025: 8}
    assert out["estimate"].tolist() == [False, False, True]
    assert own.harvest_note(out).endswith("2025 is an estimate.") and "estimate" not in own.harvest_note(out[:2])


def test_world_shares_are_of_the_dollars_and_name_the_largest():
    rows = [(2024, f"c{i}", 10, 10) for i in range(9)] + [(2024, "Türkiye", 110, 10 * 11)]
    out = apricot.world_shares({"world_exports": pd.DataFrame(rows, columns=["year", "partner", "net_kg", "usd"])})
    assert len(out) == apricot.SHOWN + 1 and out["partner"].iloc[[0, -1]].tolist() == ["Türkiye", "Other"]
    assert out["share"].iloc[0] == pytest.approx(0.55) and out["share"].sum() == pytest.approx(1)
    assert (out["countries"] == 10).all()


# --- what the analysis pages say ---

SEASONS = pd.DataFrame({"year": [2005, 2006, 2009, 2010, 2013, 2014, 2024, 2025],
                        "exported_t": [100.0, 95.0, 100.0, 90.0, 100.0, 50.0, 100.0, 60.0],
                        "export_usd": [200.0, 200.0, 200.0, 200.0, 200.0, 180.0, 400.0, 360.0],
                        "usd_kg": [2.0, 2.1, 2.0, 2.2, 2.0, 3.6, 4.0, 6.0]})
WIDER = pd.DataFrame({"year": [2024], "share": [0.74], "weight_share": [0.53]})
WORLD = pd.DataFrame({"year": [2024, 2024, 2025, 2025], "partner": ["Türkiye", "Uzbekistan"] * 2,
                      "net_kg": [7e6, 3e6, 5e6, 5e6], "share": [0.8, 0.2, 0.7, 0.3], "weight_share": [0.7, 0.3, 0.5, 0.5]})


def test_frost_names_each_change(monkeypatch):
    text = own.frost_found(SEASONS)
    assert "fell 50% in weight but 10% in dollars" in text and "fell 40% and 10%" in text and "rose 80% and 50%" in text
    assert "2006 and 2010 they fell 5% and 10%" in text
    monkeypatch.setattr(i18n, "LANG", "tr")
    assert "miktarda %50, dolar bazında %10 azaldı" in own.frost_found(SEASONS)


def test_frost_says_nothing_when_a_season_is_missing_or_the_pattern_is_gone():
    assert own.frost_found(SEASONS[SEASONS["year"] != 2013]) is None
    assert own.frost_found(SEASONS.assign(export_usd=SEASONS["export_usd"].replace(180.0, 220.0))) is None
    assert own.frost_found(SEASONS.assign(exported_t=SEASONS["exported_t"].replace(90.0, 60.0))) is None


def test_world_share_compares_the_last_two_years():
    text = own.world_share_found(WORLD, WIDER)
    assert "80% in dollars and 70% in weight in 2024. In 2025 it fell to 70% and 50%" in text
    assert "about 74% in dollars and 53% in weight" in text and "exported 3,000 t in 2024 and 5,000 t in 2025" in text
    assert own.world_share_found(WORLD[WORLD["year"] == 2025], WIDER) is None
    assert own.world_share_found(WORLD, WIDER[:0]) is None
    assert own.world_share_found(WORLD.assign(share=0.5), WIDER) is None


def test_the_wider_share_adds_what_others_bought():
    columns = ["year", "partner", "net_kg", "usd"]
    out = apricot.wider_share({
        "world_exports": pd.DataFrame([(2024, "Türkiye", 60, 80), (2024, "France", 20, 10), (2025, "Türkiye", 1, 1)], columns=columns),
        "not_reporting": pd.DataFrame([(2024, "Iran", 20, 10)], columns=columns)})
    assert out.to_dict("records") == [{"year": 2024, "share": 0.8, "weight_share": 0.6}]


# --- the committed data ---

@pytest.mark.committed_data
def test_the_next_harvest_has_a_range():
    e = pd.read_csv(SITE_DIR / "data" / "dried-apricot" / "harvest_estimate.csv")
    assert e.iloc[-1][["estimate", "low", "high"]].notna().all()


@pytest.fixture(scope="module")
def tables():
    fx = DATA_DIR / "fx_daily.csv"
    if not fx.exists():
        pytest.skip("the exchange rates are not in git")
    return apricot.load_store("dried-apricot") | {"fx_daily": pd.read_csv(fx)}


@pytest.mark.committed_data
def test_last_seasons_match_the_figures_of_the_aegean_exporters(tables):
    """Ekonomi, 2025-08-08: 74,774 t and 377.4 million dollars in 2024/25, 66,178 t and 398 million in 2023/24."""
    s = apricot.season_trade(tables).set_index("year")
    assert s.loc[[2023, 2024], "exported_t"].tolist() == pytest.approx([66_178, 74_774], rel=0.02)
    assert s.loc[[2023, 2024], "export_usd"].tolist() == pytest.approx([398e6, 377.4e6], rel=0.02)


@pytest.mark.committed_data
def test_the_copied_world_table_agrees_with_the_store_and_the_role(tables):
    w = tables["world_exports"].set_index(["year", "partner"])
    ours = ct.world_yearly(ct.trade_monthly(tables, apricot.SPEC.products), "export", "dried_apricot")
    for year in (2024, 2025):
        assert w.loc[(year, "Türkiye"), "net_kg"] == pytest.approx(ours.loc[year, "net_kg"], rel=0.001)
    shares = apricot.world_shares(tables)
    top = shares[shares["year"] == 2024].iloc[0]
    role = crops.table("roles", "dried-apricot").iloc[0]
    assert top["partner"] == "Türkiye" and role["rank"] == 1 and role["share"] == pytest.approx(top["share"], abs=1e-4)


@pytest.mark.committed_data
def test_the_countries_named_as_not_reporting_do_not_report_but_sell_to_turkey(tables):
    names = {"Iran", "Tajikistan", "Afghanistan"}
    assert not names & set(tables["world_exports"]["partner"])
    t = ct.trade_yearly(tables, apricot.SPEC.products)
    assert names <= set(t[(t["year"] == 2025) & (t["flow"] == "import") & (t["net_kg"] > 1e6)]["partner"])


@pytest.mark.committed_data
def test_the_figures_written_in_the_texts_match_the_stored_ones(tables):
    """The texts name them as plain words, so a new figure must fail here."""
    e = own.exporters().set_index("period")["exported_t"]
    season = e["2025-01/2025-12"] - e["2025-01/2025-07"] + e["2026-01/2026-07"]
    assert season == 29_158 and round(1 - season / e["2024-08/2025-07"], 2) == 0.61
    t = ct.trade_monthly(tables, apricot.SPEC.products)
    t = t[(t["partner"] == "World") & (t["flow"] == "import")].set_index("month")["net_kg"] / 1000
    assert round(t["2024-08":"2025-07"].sum(), -3) == 6_000 and round(t["2025-08":"2026-07"].sum(), -2) == 16_400
    h = tables["fresh_harvest"].set_index("year")["fresh_t"]
    assert h.index.max() == 2026 and h[2026] / h[2025] == pytest.approx(3, abs=0.25)
    wide = apricot.wider_share(tables).iloc[0]
    assert (round(wide["share"], 2), round(wide["weight_share"], 2)) == (0.74, 0.53)
