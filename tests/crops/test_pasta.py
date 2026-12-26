import pandas as pd
import pytest

from hazelnut.crops import table
from hazelnut.crops.pasta import analyses as own
from hazelnut.crops.pasta import data as pasta
from hazelnut.site import core_pages as cp
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

COUNTRIES = {0: "World", 1: "Ghana", 2: "Somalia", 3: "Japan", 4: "Haiti"}
PARTNERS = pd.DataFrame({"partner": list(COUNTRIES), "name": list(COUNTRIES.values())})


def site(name):
    return pd.read_csv(SITE_DIR / "data" / "pasta" / f"{name}.csv")


def row(date, code, partner, tonnes, usd=1.0):
    return {"date": date, "flow": "X", "hs_code": code, "partner": partner, "net_kg": tonnes * 1000, "usd": usd}


def year_of(code, year, tonnes, usd):
    return [row(f"{year}-{m:02d}", code, 0, tonnes / 12, usd / 12) for m in range(1, 13)]


def changes(*pairs):
    return pd.DataFrame([{"year": 2000 + i, "durum_change": d, "pasta_change": p} for i, (d, p) in enumerate(pairs)])


def test_pasta_has_no_harvest_and_semolina_is_not_added():
    assert not cp.has_harvest(pasta.CROP) and "production_by_year" not in pasta.BUILDERS
    assert "seasonality" not in pasta.CROP.analyses
    assert [c for c, p in pasta.SPEC.products.items() if p == "pasta"] == ["190211", "190219"]


def test_a_buyer_of_egg_pasta_only_is_not_a_tiny_buyer_of_pasta():
    y = pd.DataFrame([row("2020", "190211", 0, 5), row("2020", "190211", 4, 3), row("2020", "190211", 3, 1),
                      row("2020", "190219", 0, 100), row("2020", "190219", 3, 60)])
    assert pasta.one_list_of_buyers(y)["partner"].tolist() == [0, 9001, 3, 0, 3]


def test_durum_yearly_divides_the_years_dollars_by_its_kilos():
    fx = pd.DataFrame({"date": [f"{y}-{m:02d}-10" for y in (2020, 2021) for m in range(1, 13)],
                       "usd_try": 10.0, "eur_try": 11.0, "eur_usd": 1.1})
    farm = pd.DataFrame([{"date": f"{y}-{m:02d}", "product": p, "try_kg": price} for p in ("durum", "other_wheat")
                         for y, price in ((2020, 2.0), (2021, 3.0)) for m in range(1, 13)])
    trade = pd.DataFrame(year_of("190219", 2020, 1200, 480_000) + year_of("190211", 2020, 1200, 720_000)
                         + year_of("190219", 2021, 2400, 1_320_000) + year_of("190211", 2021, 12, 6600))
    d = pasta.durum_yearly({"comtrade": trade, "partners": PARTNERS, "farm": farm, "fx_daily": fx}).set_index("year")
    assert d["pasta_usd_kg"].tolist() == pytest.approx([0.5, 0.55])
    assert d["durum_usd_kg"].tolist() == pytest.approx([0.2, 0.3])
    assert d.loc[2021, ["pasta_change", "durum_change"]].tolist() == pytest.approx([0.1, 0.5])


def test_africa_added_takes_the_most_an_unnamed_country_can_have_bought():
    y = pd.DataFrame([row("2005", "190219", 0, 100), row("2005", "190219", 1, 10), row("2005", "190219", 3, 4),
                      row("2010", "190219", 0, 500), row("2010", "190219", 1, 90), row("2010", "190219", 2, 200),
                      row("2010", "190219", 3, 50), row("2010", "190219", 9001, 160)])
    a = pasta.africa_added({"buyers_by_code": y, "partners": PARTNERS}).set_index("partner")
    assert a["added_t"].to_dict() == pytest.approx({"Somalia": 196, "Ghana": 80})  # Japan is not in Africa


CALM = [(0.05, 0.01)] * 5 + [(0.05, -0.01)] * 5


@pytest.mark.parametrize("big, words", [
    ([(0.3, 0.4), (-0.3, -0.2)], "In big swings it has so far: in all 2 years"),
    ([(0.3, 0.4), (-0.3, -0.2), (0.4, -0.1)], "in 2 of them"),
    ([(0.3, -0.4), (-0.3, 0.2), (0.4, 0.1)], "No: durum wheat"),
])
def test_durum_sentence_follows_the_years_of_big_swings(big, words):
    assert words in own.durum_found(changes(*big, *CALM))


def test_durum_sentence_says_when_calm_years_may_be_chance():
    big = [(0.3, 0.4), (-0.3, -0.2)]
    assert "only 5 times, which can be chance" in own.durum_found(changes(*big, *CALM))
    assert "10 times, more than chance" in own.durum_found(changes(*big, *[(0.05, 0.01)] * 10))
    assert own.durum_found(changes(*big)) is None


def test_big_years_in_a_row_are_named_as_one_wave():
    assert own.one_wave([2007, 2008, 2009, 2022]) == (2007, 2009)
    assert own.one_wave([2007, 2008, 2022]) is None
    d = changes((0.3, 0.4), (0.4, 0.2), (-0.3, -0.2), *CALM)
    assert "2000 to 2002 was one price wave" in own.durum_found(d)


def test_running_year_is_compared_with_the_same_months():
    def months(year, n, kg):
        return [{"month": f"{year}-{m:02d}", "flow": "export", "product": "pasta", "partner": "World", "net_kg": kg}
                for m in range(1, n + 1)]
    assert own.running_change(pd.DataFrame(months(2020, 12, 10.0) + months(2021, 3, 12.0))) == (2021, 3, pytest.approx(0.2))
    assert own.running_change(pd.DataFrame(months(2020, 12, 10.0))) is None


@pytest.mark.parametrize("shares, words", [((0.8, 0.9), "neither of the two"), ((0.8, 0.01), "1 of the two")])
def test_rules_sentence_counts_the_unusual_years(shares, words):
    assert words in own.rules_found(pd.DataFrame({"share_as_big": shares}))


@pytest.mark.committed_data
def test_the_figures_match_the_checked_ones():
    y = site("growth_yearly").set_index("year")
    assert y.loc[2025, ["pasta_t", "semolina_t"]].tolist() == pytest.approx([1_351_647, 93_865], abs=1)  # UN, read live
    assert y.loc[2005, "pasta_t"] == pytest.approx(142_628, abs=1)
    assert 1_437_940 / y.loc[2025, "pasta_t"] - 1 == pytest.approx(0.06, abs=0.005)  # the unions' count, in the source text
    d = site("durum_yearly")
    assert own.big_years(d) == [2007, 2008, 2009, 2022]
    assert "0.87 over all 20 years, 0.38 without" in own.correlation_text(d)
    assert d["durum_change"].corr(d["other_wheat_change"]) > 0.95  # "almost the same way" on the page
    assert set(d.loc[d["durum_change"].abs().between(0.17, 0.27), "year"]) == set()  # the limit of 20% decides nothing


@pytest.mark.committed_data
def test_the_african_share_for_other_last_years_is_as_the_page_says():
    tables = pasta.load_store("pasta")
    y, total = tables["buyers_by_code"], site("growth_yearly").set_index("year")["pasta_t"]
    shares = []
    for last in (2022, 2023, 2024):
        added = pasta.africa_added(tables | {"buyers_by_code": y[y["date"].astype(int) <= last]})["added_t"].sum()
        shares.append(round(added / (total[last] - total[2005]), 2))
    assert (min(shares), max(shares)) == (0.42, 0.45)


@pytest.mark.committed_data
def test_only_italy_exports_more():
    role = table("roles", "pasta").iloc[0]
    assert (role["role"], role["rank"], role["headline"]) == ("pasta_exporter", 2, 1)


@pytest.mark.committed_data
def test_turkish_sentences_take_their_endings(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    text = own.growth_found(site("growth_yearly"), site("africa_added"), site("trade_monthly"))
    assert text.startswith("2005'te 142.628 ton olan ihracat 2025'te 1.351.647 tona çıktı.") and "%53'ü" in text
