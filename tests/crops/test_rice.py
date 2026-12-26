import pandas as pd
import pytest

from hazelnut.crops.rice import analyses as own
from hazelnut.crops.rice import data as rice
from hazelnut.ingest import comtrade
from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR

STORED = SITE_DIR / "data" / "rice"


def stored(name):
    return pd.read_csv(STORED / f"{name}.csv")


def imports(tonnes):
    """Tables with the given imports (tonnes by month) of all rice."""
    rows = [{"date": m, "flow": "M", "hs_code": "1006", "partner": 0, "net_kg": t * 1000, "usd": t * 500}
            for m, t in tonnes.items()]
    return {"comtrade": pd.DataFrame(rows), "partners": pd.DataFrame({"partner": [0], "name": ["World"]})}


def steady(**changed):
    months = pd.period_range("2017-01", "2024-12", freq="M").astype(str)
    return {m: 10.0 for m in months} | {k[1:].replace("_", "-"): v for k, v in changed.items()}


def test_duty_cuts_compare_the_same_months_a_year_before_and_after():
    cuts = rice.duty_cuts(imports(steady(m2018_06=40.0, m2018_07=4.0, m2017_03=20.0)))
    first = cuts.iloc[0]
    assert (first["during_t"], first["before_t"], first["after_t"]) == (90.0, 70.0, 60.0)
    assert first["change"] == pytest.approx(-0.9) and first["as_deep"] == 1 and first["changes"] == 95


def test_a_missing_weight_is_not_a_zero():
    tables = imports(steady())
    weights = tables["comtrade"]
    weights.loc[weights["date"] == "2019-02", "net_kg"] = None
    assert pd.isna(rice.duty_cuts(tables)["after_t"].iloc[0])


def cut(during, before, after, change):
    return {"first": "2018-01", "last": "2018-06", "during_t": during, "before_t": before, "after_t": after,
            "change": change, "as_deep": 2, "changes": 100}


def test_the_duty_sentence_names_the_cuts_that_did_not_raise_imports():
    every = own.import_duty_found(pd.DataFrame([cut(20, 10, 15, -0.5), cut(12, 10, 5, -0.8)]))
    assert every.startswith("Yes, in all 2 cuts") and "20% to 100% above" in every and "fell 50% to 80%" in every
    some = own.import_duty_found(pd.DataFrame([cut(20, 10, 15, -0.5), cut(9, 10, 5, 0.1)]))
    assert some.startswith("Not always: in 1 of 2") and "fell" not in some and "above the year before" not in some


def kinds(**changes):
    row = {"year": 2020, "paddy_in_kg": 100.0, "paddy_in_usd": 30.0, "rice_in_kg": 300.0, "rice_in_usd": 150.0,
           "rice_out_kg": 150.0, "rice_out_usd": 90.0, "source_url": ""}
    return rice.kinds({"kinds": pd.DataFrame([row, row | {"year": 2021} | changes])})


def test_kinds_are_added_up_only_in_the_figure_that_says_so():
    k = kinds().iloc[0]
    assert k["paddy_share"] == 0.25 and k["rice_usd_kg"] == 0.5 and k["paddy_usd_kg"] == pytest.approx(0.3)
    assert k["all_usd_kg"] == pytest.approx(0.45)
    assert "by 10% at most (2020/21)" in own.mix_found(kinds(paddy_in_kg=10.0, paddy_in_usd=3.0))
    assert "lifts it above" in own.mix_found(kinds(paddy_in_usd=200.0))


def changes(paddy, thai):
    return pd.DataFrame({"year": range(2005, 2005 + len(paddy)), "paddy_change": paddy, "thai_change": thai})


def test_a_link_that_one_year_carries_is_not_called_a_link():
    one = changes([None, .5, .1, -.1, .1, -.1, .05, -.05], [None, .9, -.1, .1, -.1, .1, -.05, .05])
    assert own.link(one)["year"] == 2006
    assert own.paddy_price_found(one).startswith("Not really: the link rests on one year, 2006")
    assert own.paddy_price_found(changes([None, .1, .2, -.1, .3, -.2], [None, .1, .2, -.1, .3, -.2])).startswith("Partly")
    assert own.paddy_price_found(changes([None, .1, -.1, .1, -.1], [None, .1, .1, -.1, -.1])).startswith("No clear link")


def test_turkish_sentences_have_no_gaps(monkeypatch):
    monkeypatch.setattr(i18n, "LANG", "tr")
    text = own.mix_found(kinds()) + own.import_duty_found(pd.DataFrame([cut(20, 10, 15, -0.5)]))
    assert "{" not in text and "%25" in text and "%10" in text


@pytest.mark.committed_data
def test_the_ministrys_seasons_add_up_to_the_un_months():
    trade = comtrade.read_corrected("rice")
    months = trade[trade["flow"] == "M"].assign(month=lambda d: pd.PeriodIndex(d["date"].astype(str), freq="M"))
    ours = months.groupby((months["month"] - 8).dt.year)["net_kg"].sum()
    kinds = pd.read_csv(rice.FOLDER / "kinds.csv").set_index("year")
    ministry = kinds["paddy_in_kg"] + kinds["rice_in_kg"]
    assert (ours.reindex(ministry.index) / ministry - 1).abs().max() < 0.03


@pytest.mark.committed_data
def test_the_uns_kinds_add_up_to_its_total():
    kinds = pd.read_csv(rice.FOLDER / "kinds_un.csv").groupby("year")["import_kg"].sum()
    total = stored("trade_yearly").query("flow == 'import' and partner == 'World'").set_index("year")["net_kg"]
    assert (kinds / total.reindex(kinds.index) - 1).abs().max() < 0.001


@pytest.mark.committed_data
def test_the_typed_figures_match_the_data():
    harvest = stored("production_by_year").set_index("year")["production_t"]
    assert harvest.loc[2019:2026].between(0.9e6, 1.1e6).all()  # "about a million tonnes of paddy a year"
    assert round(harvest[2025], -3) == 998_000                 # beside the 836,000 t of the US agriculture department
    assert stored("kind_shares")["milled"].min() > 0.75        # "mostly milled"


@pytest.mark.committed_data
def test_the_stored_findings():
    duty = own.import_duty_found(stored("duty_cuts"))
    assert duty.startswith("Yes, in all 3 cuts") and "fell 78% to 89%" in duty and "10 of 259" in duty
    assert own.link(stored("price_changes"))["year"] == 2008
