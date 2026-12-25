"""Crops whose headline price is not an exchange price: their tables, their pages and their words."""

import html
import importlib.util
import json
import re
import sys
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from hazelnut import crops
from hazelnut.crops.wheat import data as wheat_data
from hazelnut.site import catalogue, catalogue_page, charts, config, data_made, i18n, price_words, workbook
from hazelnut.site import core_pages as cp
from hazelnut.site import crop_tables as ct
from hazelnut.site import page_helpers as ph
from hazelnut.site.config import GROUPS, REPO_ROOT, SITE_DIR, load_crops
from hazelnut.site.crops import crop_module
from hazelnut.site.validate import validate_site_data
from tests import made_up_crops as made_up

KINDS = list(made_up.SLUGS)
VALUE = ("export_value", "import_value")
PAGES = ("overview", "dashboard", "explorer-setup", "analyses-index", "seasonality", "trade", "unusual-months", "outlook")
TODAY = date(2026, 12, 26)
EXCHANGE = re.compile(r"exchange(?! rate)|borsa", re.I)


def _script(name):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """The invented crops beside the real ones, built by the weekly job's own script -> the site data folder."""
    root = tmp_path_factory.mktemp("made_up")
    patch = pytest.MonkeyPatch()
    patch.setattr(crops, "__path__", [*crops.__path__, str(root / "crops")])
    i18n._load.cache_clear()
    made_up.write_shared(root / "store", root / "interim")
    build = _script("build_site_data")
    for kind in KINDS:
        made_up.write_folder(root / "crops", kind)
        made_up.write_store(root / "store", kind)
    for slug in made_up.SLUGS.values():
        args = ["--crop", slug, "--interim", str(root / "interim"), "--store", str(root / "store"),
                "--out", str(root / "data"), "--today", TODAY.isoformat()]
        assert build.main(args) == 0
    yield root / "data"
    patch.undo()
    i18n._load.cache_clear()
    for name in [m for m in sys.modules if m.startswith("hazelnut.crops.invented")]:
        del sys.modules[name]


def table(built, kind, name):
    return pd.read_csv(built / made_up.SLUGS[kind] / f"{name}.csv")


# --- tables ---

@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_gives_a_full_monthly_price_table(built, kind):
    p = table(built, kind, "prices_monthly")
    assert list(p.columns) == ct.MONTHLY_COLUMNS
    assert p["month"].tolist() == made_up.MONTHS.tolist()
    assert p[["try_kg", "usd_kg", "eur_kg"]].notna().all().all() and p["season"].iloc[0] == "2004/05"
    assert p["try_kg"].to_numpy() == pytest.approx((p["usd_kg"] * p["usd_try"]).to_numpy())
    assert p["eur_kg"].to_numpy() == pytest.approx((p["try_kg"] / p["eur_try"]).to_numpy())


def test_the_price_is_what_its_kind_says(built):
    first = {kind: table(built, kind, "prices_monthly").iloc[0] for kind in KINDS}
    assert first["export_value"].usd_kg == pytest.approx(1.2) and first["import_value"].usd_kg == pytest.approx(1.2)
    assert first["world"].usd_kg == pytest.approx(0.9)
    assert first["wholesale"].try_kg == pytest.approx(2.0)  # between a low of 1.5 and a high of 2.5


@pytest.mark.parametrize("kind", KINDS)
def test_nothing_the_crop_does_not_have_counts_as_missing(built, kind):
    outputs = json.loads((built / made_up.SLUGS[kind] / "manifest.json").read_text(encoding="utf-8"))["outputs"]
    assert not [name for name, entry in outputs.items() if entry["stale"]]
    assert ("premium_monthly" in outputs) == (kind in made_up.WORLD) == ("production_by_year" in outputs)
    assert ("farm_monthly" in outputs) == (kind in made_up.FARM)
    assert outputs["exports_top"]["as_of"] == "2025"


def value_tables(kg, usd=1000.0):
    row = {"flow": "X", "hs_code": "990100", "partner": 0}
    return {
        "comtrade": pd.DataFrame([{**row, "date": "2005-01", "net_kg": 10_000.0, "usd": 20_000.0},
                                  {**row, "date": "2005-02", "net_kg": kg, "usd": usd},
                                  {**row, "date": "2005-03", "net_kg": 10_000.0, "usd": 30_000.0}]),
        "partners": pd.DataFrame({"partner": [0], "name": ["World"]}),
        "fx_daily": pd.DataFrame({"date": ["2005-01-01", "2005-02-01", "2005-03-01"], "usd_try": 1.5, "eur_try": 2.0,
                                  "eur_usd": 1.3}),
    }


FIG = ct.TableSpec(headline="fig", products={"990100": "fig"}, top_export="fig", top_import="fig", price="export_value")


@pytest.mark.parametrize("kg, priced", [(5000.0, True), (4999.0, False), (0.0, False), (np.nan, False)])
def test_a_month_with_little_trade_or_no_weight_is_empty(kg, priced):
    p = ct.headline_monthly(value_tables(kg), load_crops()["wheat"], FIG)
    assert p["month"].tolist() == ["2005-01", "2005-02", "2005-03"]
    assert p["usd_kg"].notna().tolist() == [True, priced, True] and p["try_kg"].iloc[2] == pytest.approx(4.5)


def test_a_second_series_is_the_same_call_with_another_spec():
    tables = value_tables(9000.0)
    tables["comtrade"] = tables["comtrade"].assign(flow="M")
    assert ct.headline_monthly(tables, load_crops()["wheat"], replace(FIG, price="import_value"))["usd_kg"].iloc[0] == 2.0


def test_wrong_settings_are_named():
    with pytest.raises(ValueError, match="'barter'.*exchange, wholesale"):
        replace(FIG, price="barter")
    with pytest.raises(ValueError, match="wheat: 'exchanges' in crop.yml"):
        ct.core_builders(load_crops()["wheat"], FIG)


def test_the_farm_price_keeps_its_own_months(built):
    f = table(built, "wholesale", "farm_monthly")
    assert f["month"].iloc[-1] == "2025-12" and list(f.columns) == ["month", "season", "try_kg", "usd_kg", "eur_kg"]
    rate = table(built, "wholesale", "prices_monthly").set_index("month")["usd_try"]
    assert f["usd_kg"].iloc[-1] == pytest.approx(f["try_kg"].iloc[-1] / rate["2025-12"])


def test_yearly_partners_come_from_the_store(built):
    t = table(built, "export_value", "trade_yearly")
    assert list(t.columns) == ["year", "flow", "product", "partner", "net_kg", "usd"]
    y = t[(t["year"] == 2025) & (t["flow"] == "export")].set_index("partner")
    assert set(y.index) == {"World", "Germany", "Italy", "Russian Federation", "Other"}
    assert y.loc["Other", "usd"] == pytest.approx(0.15 * 6e6) and y.loc["Other", "net_kg"] == pytest.approx(0.1 * 5e6)
    top = table(built, "export_value", "exports_top")
    assert top["partner"].tolist() == ["Germany", "Italy", "Russian Federation", "Other"]
    assert top["share"].iloc[0] == pytest.approx(0.4 / 0.95)


def test_an_unknown_weight_of_other_countries_is_not_zero():
    yearly = pd.DataFrame([{"date": 2025, "flow": "X", "hs_code": "990100", "partner": p, "net_kg": kg, "usd": 10.0}
                           for p, kg in ((276, 0.0), (9002, np.nan))])
    t = ct.trade_yearly({"trade_yearly": yearly, "partners": pd.DataFrame({"partner": [276], "name": ["Germany"]})},
                        FIG.products)
    assert t["net_kg"].isna().all() and t["usd"].tolist() == [10.0, 10.0]


def test_yearly_partners_of_a_crop_with_monthly_countries_are_whole_years():
    months = pd.period_range("2024-01", "2025-06", freq="M").astype(str)
    raw = pd.DataFrame([{"date": m, "flow": "X", "hs_code": "1101", "partner": 368, "net_kg": 1.0, "usd": 2.0} for m in months])
    t = wheat_data.BUILDERS["trade_yearly"][0]({"comtrade": raw, "partners": pd.DataFrame({"partner": [368], "name": ["Iraq"]})})
    assert t.to_dict("records") == [{"year": 2024, "flow": "export", "product": "flour", "partner": "Iraq",
                                     "net_kg": 12.0, "usd": 24.0}]


def test_the_small_countries_of_monthly_trade_are_one_row_a_year():
    rows = [{"date": f"2024-{m:02d}", "flow": "X", "hs_code": "990100", "partner": p, "net_kg": kg, "usd": 1.0}
            for m in range(1, 13) for p, kg in ((9001, 2.0), (9002, np.nan))]
    t = ct.trade_yearly({"comtrade": pd.DataFrame(rows), "partners": pd.DataFrame({"partner": [0], "name": ["World"]})},
                        FIG.products)
    assert t[["partner", "net_kg", "usd"]].to_numpy().tolist() == [["Other", 24.0, 24.0]]


def test_other_countries_are_never_ranked():
    monthly = pd.DataFrame({"month": "2025-01", "flow": "export", "product": "flour", "partner": ["Other", "Iraq", "Syria"],
                            "net_kg": [50.0, 30.0, 20.0], "usd": 1.0})
    assert ct.top_partners(monthly, "export", "flour", top=1)["partner"].tolist() == ["Iraq", "Other"]
    assert ph.yearly_shares(pd.concat([monthly.assign(month=f"2025-{m:02d}") for m in range(1, 13)]),
                            "flour").iloc[0].to_dict() == {"Iraq": 0.3, "Syria": 0.2}


def test_a_year_outside_the_ten_largest_is_a_gap_not_zero(built):
    t = table(built, "export_value", "trade_yearly")
    shares = ph.yearly_shares(t[t["flow"] == "export"], "invented_fig")
    assert np.isnan(shares.loc[2015, "Italy"]) and shares.loc[2016, "Italy"] > 0 and "Other" not in shares
    assert charts.share_lines(shares, spread_labels=True).data[1].y[2015 - 2005] is None or np.isnan(
        charts.share_lines(shares, spread_labels=True).data[1].y[2015 - 2005])


# --- validation ---

def check(built, tmp_path, kind, today=TODAY, change=None):
    import shutil

    out = tmp_path / made_up.SLUGS[kind]
    shutil.copytree(built / made_up.SLUGS[kind], out)
    if change:
        p = pd.read_csv(out / "prices_monthly.csv")
        p.loc[p["month"] == "2020-05", ["try_kg", "usd_kg", "eur_kg"]] = change
        p.to_csv(out / "prices_monthly.csv", index=False)
    return validate_site_data(load_crops()[made_up.SLUGS[kind]], out, today)


@pytest.mark.parametrize("kind", KINDS)
def test_an_old_farm_price_never_makes_a_crop_too_old(built, tmp_path, kind):
    assert check(built, tmp_path, kind) == []


def test_a_value_or_wholesale_price_may_have_an_empty_month_and_a_value_arrives_later(built, tmp_path):
    assert check(built, tmp_path / "a", "export_value", change=[np.nan] * 3) == []
    assert check(built, tmp_path / "b", "export_value", change=[-1.0] * 3)
    assert check(built, tmp_path / "c", "wholesale", change=[np.nan] * 3) == []
    assert check(built, tmp_path / "g", "world", change=[np.nan] * 3)
    assert check(built, tmp_path / "d", "export_value", today=date(2027, 2, 1)) == []
    assert check(built, tmp_path / "e", "export_value", today=date(2027, 3, 1))
    assert check(built, tmp_path / "f", "wholesale", today=date(2027, 2, 1))


# --- pages: the Python cells of the shared pages, run on the invented crops ---

def show_page(built, monkeypatch, page, kind):
    """What a shared page shows, as (visible text, everything it wrote, its explorer settings)."""
    shown, figures, explorer = [], [], {}
    monkeypatch.setattr(config, "SITE_DIR", built.parent)
    monkeypatch.setattr("hazelnut.site.outlook_pages.SITE_DIR", built.parent)
    monkeypatch.setattr(ph, "raw_html", shown.append)
    monkeypatch.setattr(charts, "show", lambda fig: figures.append(fig.to_json()))
    text = (REPO_ROOT / "site" / "_shared" / f"{page}.qmd").read_text(encoding="utf-8")
    scope = {"SLUG": made_up.SLUGS[kind], "ojs_define": explorer.update}
    for cell in re.findall(r"```\{python\}\n(.*?)```", text, re.S):
        exec(cell, scope)
    if page == "explorer-setup":
        shown.append(cp.explorer_lede_html(scope["crop"]))
    labels = " ".join(re.findall(r'(?:alt|aria-label|title)="([^"]*)"', " ".join(shown)))
    visible = html.unescape(re.sub(r"<[^>]+>", " ", " ".join(shown)) + " " + labels)
    return visible + " " + " ".join(json.dumps(json.loads(f), ensure_ascii=False) for f in figures), " ".join(shown), explorer


@pytest.mark.parametrize("lang", ["en", "tr"])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("page", PAGES)
def test_no_page_says_exchange_or_lacks_its_data(built, monkeypatch, page, kind, lang):
    monkeypatch.setattr(i18n, "LANG", lang)
    seen, written, explorer = show_page(built, monkeypatch, page, kind)
    assert not EXCHANGE.search(seen), EXCHANGE.search(seen)
    assert i18n.t("panel.unavailable") not in seen and "chart-error" not in written
    assert not re.search(r"\{\w+\}", re.sub(r"%\{[^}]*\}", "", seen)), "a field was left unfilled"
    if explorer:
        leaves = json.dumps({k: v for k, v in explorer["explorer"].items() if k != "ui"}, ensure_ascii=False)
        assert not EXCHANGE.search(leaves.replace('"exchanges":', ""))
        assert explorer["explorer"]["ui"]["exchange"] == explorer["explorer"]["ui"]["about"]["exchange"] == i18n.t("explorer.series")


@pytest.mark.parametrize("lang, price", [("en", r"\bprices?\b"), ("tr", r"\bfiyat\w*")])
@pytest.mark.parametrize("kind", VALUE)
def test_a_trade_value_is_never_called_a_price(built, monkeypatch, kind, lang, price):
    monkeypatch.setattr(i18n, "LANG", lang)
    allowed = {"en": r"not a market price|times that price|world prices?|farm price|not a forecast of prices|at home and abroad",
               "tr": r"piyasa fiyatı değil\w*|dünya fiyat\w*|çiftçi fiyat\w*|fiyat tahmini değildir"}[lang]
    for page in PAGES:
        seen, _, _ = show_page(built, monkeypatch, page, kind)
        left = re.sub(allowed, "", seen, flags=re.I)
        found = re.search(rf".{{40}}{price}.{{20}}", left, re.I | re.S)
        assert not found, f"{page}: {found and found[0]}"
        assert i18n.t(f"core.price.{kind}.name") in i18n.lower(seen) or page not in ("overview", "dashboard", "seasonality", "unusual-months"), page


@pytest.mark.parametrize("lang, words", [("en", "TÜİK farm price, until December 2025"),
                                         ("tr", "TÜİK çiftçi fiyatı, son ay Aralık 2025")])
def test_the_farm_price_is_a_named_second_line(built, monkeypatch, lang, words):
    monkeypatch.setattr(i18n, "LANG", lang)
    assert words in show_page(built, monkeypatch, "dashboard", "wholesale")[0]
    assert "TÜİK" not in show_page(built, monkeypatch, "dashboard", "export_value")[0]


def test_live_crops_have_one_source_in_the_explorer():
    assert all(cp.explorer_providers(slug) == {} for slug in ("hazelnut", "wheat"))


def test_a_crop_names_a_farm_price_of_another_product(monkeypatch):
    spec = replace(FIG, farm="fresh")
    i18n.strings("en")
    monkeypatch.setitem(i18n._load("en"), "crop_data.series.farm_fresh", "TÜİK farm price of fresh figs")
    assert "Dashed: TÜİK farm price of fresh figs, until December 2025." in price_words.chart_foot(spec, "2025-12")


def test_a_panel_the_crop_does_not_have_is_marked_absent(built, monkeypatch):
    assert show_page(built, monkeypatch, "dashboard", "export_value")[1].count("data-absent") == 2  # gap, harvest
    assert "data-absent" not in show_page(built, monkeypatch, "dashboard", "wholesale")[1]


def test_yearly_countries_are_said_to_be_yearly(built, monkeypatch):
    for page in ("dashboard", "trade"):
        seen = show_page(built, monkeypatch, page, "export_value")[0]
        assert "exports in 2025" in seen.replace("\xa0", " ") or "exports and" in seen
        assert "12 months to" not in seen


def test_the_explorer_offers_the_price_and_the_farm_price(built, monkeypatch):
    cfg = show_page(built, monkeypatch, "explorer-setup", "wholesale")[2]["explorer"]
    assert [c["name"] for c in cfg["exchanges"]] == ["İzmir wholesale price", "TÜİK farm price"]
    izmir, farm = cfg["exchanges"]
    assert "CC BY 4.0" in izmir["terms"] and farm["source"] == "TÜİK farm prices" and cfg["notes"] == {}
    assert all("season" in [c["key"] for c in choice["columns"]] for choice in cfg["exchanges"])  # its filter


# --- workbook, catalogue, compare, methods, new_crop ---

@pytest.mark.parametrize("lang", ["en", "tr"])
@pytest.mark.parametrize("kind", KINDS)
def test_the_workbook_builds_without_an_exchange(built, monkeypatch, tmp_path, kind, lang):
    monkeypatch.setattr(i18n, "LANG", lang)
    slug = made_up.SLUGS[kind]
    book = load_workbook(workbook.build_workbook(built / slug, tmp_path / "b.xlsx", load_crops()[slug]))
    cells = [str(c) for sheet in book for row in sheet.iter_rows(values_only=True, max_row=30) for c in row if c is not None]
    assert not [c for c in [*cells, *book.sheetnames] if EXCHANGE.search(c)]
    assert not [c for c in cells if c == i18n.t("workbook.not_available")]
    assert (i18n.t("crop_data.sheet.farm.name") in book.sheetnames) == (kind in made_up.FARM)


def test_the_izmir_credit_is_in_the_sources(built):
    terms = [row[3] for row in crop_module(made_up.SLUGS["wholesale"]).workbook_sources()]
    assert "İzmir Büyükşehir Belediyesi Açık Veri Portalı, CC BY 4.0" in terms[0]


def test_a_crop_can_say_what_it_takes_from_a_shared_source(monkeypatch):
    i18n.strings("en")
    monkeypatch.setitem(i18n._load("en"), "wheat.source.fpma", "Russian wheat for export")
    rows = ct.workbook_sources(("tobb", "fpma"), "wheat")
    assert rows[0] == ct.workbook_sources(("tobb",))[0] and rows[1][1] == "Russian wheat for export"


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_catalogue_and_compare_name_the_other_prices(built, monkeypatch, lang):
    monkeypatch.setattr(i18n, "LANG", lang)
    chosen = {slug: load_crops()[slug] for slug in made_up.SLUGS.values()}
    entries = json.loads(json.dumps(catalogue.build_catalogue(chosen, built, None, None)))["crops"]
    assert [e["slug"] for e in entries] == list(chosen)
    home, compare = (render(entries, chosen) for render in (catalogue_page.catalogue_html, catalogue_page.compare_html))
    for page in (home, compare):
        for kind in KINDS:
            assert f"<small>{i18n.t(f'core.price.{kind}.short')}</small>" in page
    assert html.escape(i18n.t("catalogue.foot_mixed"), quote=False) in home
    assert html.escape(i18n.t("compare.foot_mixed"), quote=False) in compare
    assert set(catalogue.catalogue_prices(chosen, built, None)["crop"]) == set(chosen)


def test_a_catalogue_of_exchange_prices_keeps_its_note():
    live = {slug: crop for slug, crop in load_crops().items() if slug in ("hazelnut", "wheat")}
    assert not catalogue_page.mixed([{"slug": slug} for slug in live], live)


def test_methods_explains_the_other_prices_only_when_a_crop_has_them(built):
    assert data_made.price_terms({"hazelnut": None, "wheat": None}) == ()
    assert data_made.price_terms(dict.fromkeys(made_up.SLUGS.values())) == ("wholesale", "trade_value", "farm")
    page = data_made.terms_html(("wholesale", "trade_value", "farm"))
    assert "not a market price" in page and "TÜİK" in page


@pytest.mark.parametrize("lang, words", [("en", ("June 2016", "December 2018", "halves")),
                                         ("tr", ("Haziran 2016", "Aralık 2018", "yarıya"))])
def test_methods_says_that_two_months_are_halved(monkeypatch, lang, words):
    monkeypatch.setattr(i18n, "LANG", lang)
    assert all(word in data_made.rules_html() for word in words)


@pytest.mark.parametrize("kind", KINDS)
def test_new_crop_writes_pages_without_an_exchange(built, tmp_path, kind):
    slug = made_up.SLUGS[kind]
    pages = {p.stem if p.stem != "index" else p.parent.name: p.read_text(encoding="utf-8")
             for p in _script("new_crop").write_pages(slug, tmp_path)}
    assert not [name for name, text in pages.items() if EXCHANGE.search(text)]
    assert pages["explorer"].count(f"../data/{slug}/prices_monthly.csv") == 2
    assert pages["explorer"].count(f"../data/{slug}/farm_monthly.csv") == (2 if kind in made_up.FARM else 0)
    if kind in VALUE:
        assert not re.search(r"(?i)\bprice(?!s_monthly)|fiyat", " ".join(pages.values()))


# --- groups and words ---

def test_every_group_has_a_name_and_a_button(monkeypatch):
    names = {lang: [i18n.strings(lang)[f"catalogue.group.{g}"] for g in GROUPS] for lang in i18n.LANGS}
    assert len(GROUPS) == 8 and all(len(set(n)) == 8 for n in names.values())


def test_live_crops_keep_exchange_wording():
    assert {price_words.price_kind(slug) for slug in ("hazelnut", "wheat", "olive-oil", "sunflower")} == {"exchange"}
    assert price_words.what_it_is("exchange") == ""
    assert price_words.chart_foot(wheat_data.SPEC) == (
        "Solid: the median of the Turkish exchanges. Dotted: Russian wheat (export price). "
        "A month without trades is left empty. The TL view uses a log scale.")
    assert (SITE_DIR / "wheat" / "explorer.qmd").is_file()
