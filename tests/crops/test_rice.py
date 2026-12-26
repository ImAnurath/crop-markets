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
            "change": change, "as_deep": 2, "changes": 100, "higher_years": ""}


def test_the_duty_sentence_names_the_cuts_that_did_not_raise_imports():
    every = own.import_duty_found(pd.DataFrame([cut(20, 10, 15, -0.5), cut(12, 10, 5, -0.8)]))
    assert every.startswith("Yes, in all 2 cuts") and "20% to 100% above" in every and "fell 50% to 80%" in every
    some = own.import_duty_found(pd.DataFrame([cut(20, 10, 15, -0.5), cut(9, 10, 5, 0.1)]))
    assert some.startswith("Not always: in 1 of 2") and "fell" not in some and "above the year before" not in some


def shares(**second):
    """Two years of a quarter paddy, the second year changed as given: tonnes and dollars by kind."""
    base = {"paddy": (100.0, 30.0), "milled": (270.0, 140.0), "husked": (30.0, 10.0)}
    rows = [{"year": y, "kind": k, "import_kg": kg, "import_usd": usd, "source_url": ""}
            for y, year in ((2020, base), (2021, base | second)) for k, (kg, usd) in year.items()]
    rows.append(rows[0] | {"kind": "broken", "import_kg": 0.0, "import_usd": 0.0})
    return rice.kind_shares({"kinds_un": pd.DataFrame(rows)})


def test_the_value_without_paddy_leaves_only_the_paddy_out():
    k = shares().iloc[0]
    assert k["paddy"] == 0.25 and k["broken"] == 0 and k["rice_usd_kg"] == 0.5 and k["all_usd_kg"] == pytest.approx(0.45)


def test_the_mix_sentence_names_the_years_of_mostly_paddy():
    assert "more than half" not in own.mix_found(shares())
    much = own.mix_found(shares(paddy=(900.0, 270.0)))
    assert "more than half in 2021" in much and "by 30% in 2021, the most in any year" in much
    assert "lifts our import value above" in own.mix_found(shares(paddy=(100.0, 200.0)))
    assert own._years([2012, 2010, 2011]) == "2010–2012" and own._years([2010, 2012]) == "2010 and 2012"


def test_a_cut_names_the_years_nearby_that_imported_more_without_one():
    cuts = rice.duty_cuts(imports(steady(m2018_06=40.0, m2020_05=90.0)))
    assert cuts["higher_years"].tolist() == ["2020", "", "2020"]
    assert "the same months of 2020 saw more" in own.import_duty_found(cuts)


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
    text = own.mix_found(shares()) + own.import_duty_found(pd.DataFrame([cut(20, 10, 15, -0.5)]))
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
    k = stored("kind_shares").set_index("year")
    assert k["milled"].loc[2013:].min() > 0.5                  # "mostly milled now"
    assert k.index[k["paddy"] > 0.5].tolist() == [2010, 2011, 2012]  # "mostly paddy in 2010–2012"
    assert k.loc[[2006, 2007], "all_usd_kg"].round(2).tolist() == [0.33, 0.58]  # the jump the page describes
    assert k.loc[[2006, 2007], "milled"].round(2).tolist() == [0.42, 0.94]


@pytest.mark.committed_data
def test_the_stored_findings():
    duty = own.import_duty_found(stored("duty_cuts"))
    assert duty.startswith("Yes, in all 3 cuts") and "fell 78% to 89%" in duty and "10 of 259" in duty
    assert "the same months of 2015 and 2020 saw more" in duty
    assert "by 32% in 2012, the most in any year" in own.mix_found(stored("kind_shares"))
    assert own.link(stored("price_changes"))["year"] == 2008
