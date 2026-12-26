"""The active site language, its strings and its number and date formats
(hazelnut.site.i18n)."""

import re
from pathlib import Path

import pytest

from hazelnut.site import i18n

REPO = Path(__file__).resolve().parents[2]
CROP_TEXTS = [p.relative_to(REPO).as_posix() for p in REPO.glob("src/hazelnut/crops/*/??.yml")]


def test_english_by_default():
    assert i18n.lang() == "en"
    assert i18n.LANG == "en"


@pytest.mark.parametrize("profile, expected", [
    ("tr", "tr"), ("en", "en"), ("preview,tr", "tr"), (" tr , preview", "tr"), ("preview", "en"),
])
def test_quarto_profile_sets_the_language(monkeypatch, profile, expected):
    monkeypatch.setenv("QUARTO_PROFILE", profile)
    assert i18n.lang() == expected


def test_site_lang_applies_outside_quarto(monkeypatch):
    monkeypatch.setenv("SITE_LANG", "tr")
    assert i18n.lang() == "tr"


def test_quarto_profile_wins_over_site_lang(monkeypatch):
    # A SITE_LANG left in the shell must not turn an English render Turkish.
    monkeypatch.setenv("QUARTO_PROFILE", "en")
    monkeypatch.setenv("SITE_LANG", "tr")
    assert i18n.lang() == "en"


def test_unknown_site_lang_is_an_error(monkeypatch):
    monkeypatch.setenv("SITE_LANG", "de")
    with pytest.raises(ValueError, match="SITE_LANG"):
        i18n.lang()


# --- t() --------------------------------------------------------------------------------

def test_t_fills_named_fields():
    assert i18n.t("format.month_year", month="October", year=2026) == "October 2026"


def test_t_leaves_plotly_placeholders_alone():
    hover = i18n.t("chart.price.local_hover", unit="TL")
    assert hover == "%{y:,.2f} TL/kg<extra></extra>"


def test_t_unknown_key_is_an_error():
    with pytest.raises(KeyError, match="no.such.key"):
        i18n.t("no.such.key")


def test_t_falls_back_to_english_for_a_todo_entry(turkish, monkeypatch):
    tr = dict(i18n.strings("tr"), **{"format.month_year": i18n.TODO})
    monkeypatch.setattr(i18n, "strings", lambda code: tr if code == "tr" else i18n._load("en"))
    assert i18n.t("format.month_year", month="Ekim", year=2026) == "Ekim 2026"


def test_template_fields():
    assert i18n.fields("{a} took %{y:.2f} of {b}, {a} %{x}") == {"a", "b", "x"}


def test_plural():
    assert i18n.plural("unit.months", 1) == "1 month"
    assert i18n.plural("unit.months", 14) == "14 months"


def test_join_names():
    assert i18n.join_names(["Italy"]) == "Italy"
    assert i18n.join_names(["Italy", "Germany"]) == "Italy and Germany"
    assert i18n.join_names(["A", "B", "C"]) == "A, B and C"


# --- key and field parity ---------------------------------------------------------------

def test_english_and_turkish_have_the_same_keys_and_fields():
    assert i18n.parity_problems(i18n.strings("en"), i18n.strings("tr")) == []


def test_parity_problems_name_the_key():
    en = {"a": "{x} and {y}", "b": "B", "c": "C {n}"}
    tr = {"a": "{x} ve {z}", "c": i18n.TODO, "d": "D"}
    assert i18n.parity_problems(en, tr) == [
        "a: fields differ (en {x, y}, tr {x, z})",
        "b: missing in tr",
        "d: not in en",
    ]


def test_turkish_todo_entries_fail_only_a_turkish_deploy(monkeypatch):
    tr = {"a": "A", "b": i18n.TODO}
    monkeypatch.delenv(i18n.DEPLOY_FLAG, raising=False)
    assert i18n.deploy_problems(tr) == []
    monkeypatch.setenv(i18n.DEPLOY_FLAG, "en")
    assert i18n.deploy_problems(tr) == []
    monkeypatch.setenv(i18n.DEPLOY_FLAG, "en,tr")
    assert i18n.deploy_problems(tr) == ["b: not translated (TODO) in tr"]
    assert i18n.deploy_problems(tr, deploying=["en"]) == []
    assert i18n.deploy_problems(tr, deploying=["en", "tr"]) == ["b: not translated (TODO) in tr"]


def test_no_untranslated_turkish_when_deploying_turkish():
    # Passes during development; with SITE_DEPLOY=en,tr it lists every TODO left in tr.yml.
    assert i18n.deploy_problems() == []


# --- formatters -------------------------------------------------------------------------

OLD_ODDS = re.compile(
    r"\b(8|9|eight|nine)[ -](times )?(in|out of)[ -](10|ten)\b"
    r"|10'da [89]|10 ayın 8'inde|on seferde (sekiz|dokuz)", re.I)


@pytest.mark.parametrize("name", ["site/i18n/en.yml", "site/i18n/tr.yml",
                                  "site/i18n/glossary.md", "site/methods.qmd", *CROP_TEXTS])
def test_ranges_are_written_as_percents(name):
    text = (REPO / name).read_text(encoding="utf-8")
    assert [m.group(0) for m in OLD_ODDS.finditer(text)] == []


@pytest.mark.parametrize("name", ["site/i18n/en.yml", "site/i18n/tr.yml",
                                  "site/i18n/glossary.md", "site/methods.qmd", *CROP_TEXTS])
def test_range_coverage_is_a_target_not_a_promise(name):
    text = (REPO / name).read_text(encoding="utf-8")
    assert [old for old in ("honest 80% range", "Dürüst bir %80", "%80 aralık ",
                             "İyi ayarlanmış")
            if old in text] == []


def test_turkish_puts_the_percent_sign_first():
    assert not [key for key, text in i18n.strings("tr").items() if re.search(r"\b\d+%(?!\{)", text)]


def test_english_formats():
    assert i18n.fmt_usd(4.128) == "$4.13"
    assert i18n.fmt_number(1234.5) == "1,234.50"
    assert i18n.fmt_tonnes(86440.4) == "86,440"
    assert i18n.fmt_pct(0.315, 1) == "31.5%"
    assert i18n.fmt_pct(0.8418) == "84%"
    assert i18n.fmt_pct(0.315, 1, signed=True) == "+31.5%"
    assert i18n.fmt_pct(-0.035, 1, signed=True) == "−3.5%"
    assert i18n.fmt_pct(0.0001, 1, signed=True) == "0.0%"
    assert i18n.fmt_pct(-0.0004, 1) == "0.0%"  # rounds to zero: no sign
    assert i18n.fmt_pct(-0.004) == "0%"
    assert i18n.fmt_pct(-0.03) == "-3%"
    assert i18n.fmt_signed(-0.1) == "−0.10"
    assert i18n.fmt_signed(0.001) == "0.00"
    assert i18n.month_name(10) == "October"
    assert i18n.month_name(10, short=True) == "Oct"
    assert i18n.month_label("2026-10") == "October 2026"
    assert i18n.month_label("2026") == "2026"


def test_turkish_formats(turkish):
    assert i18n.fmt_usd(4.128) == "4,13 $"
    assert i18n.fmt_number(4.128) == "4,13"
    assert i18n.fmt_number(1234.5) == "1.234,50"
    assert i18n.fmt_tonnes(86440) == "86.440"
    assert i18n.fmt_pct(0.315, 1) == "%31,5"
    assert i18n.fmt_pct(0.8418) == "%84"
    assert i18n.fmt_pct(-0.035, 1, signed=True) == "−%3,5"
    assert i18n.fmt_pct(0.315, 1, signed=True) == "+%31,5"
    assert i18n.fmt_pct(-0.0004, 1) == "%0,0"  # rounds to zero: no sign
    assert i18n.fmt_pct(-0.004) == "%0"
    assert i18n.fmt_pct(-0.03) == "−%3"
    assert i18n.fmt_signed(-0.1) == "−0,10"
    assert i18n.month_name(10) == "Ekim"
    assert i18n.month_name(10, short=True) == "Eki"
    assert i18n.month_label("2026-10") == "Ekim 2026"


@pytest.mark.parametrize("fn", [i18n.fmt_usd, i18n.fmt_number, i18n.fmt_tonnes, i18n.fmt_pct,
                                i18n.fmt_signed])
def test_missing_values_show_n_a(fn):
    assert fn(None) == "N/A"
    assert fn(float("nan")) == "N/A"


def test_as_of_stamp_in_turkish(turkish):
    assert i18n.as_of({"as_of": "2026-10"}).startswith("Veriler Ekim 2026 itibarıyla")


def test_plotly_locale():
    assert i18n.plotly_locale() == {"locale": "en", "separators": ".,"}


def test_plotly_locale_in_turkish_matches_plotlys_tr_locale(turkish):
    from hazelnut.site.plotly_locales import LOCALES

    fmt = LOCALES["tr"]["format"]
    assert i18n.plotly_locale() == {"locale": "tr", "separators": fmt["decimal"] + fmt["thousands"]}
    assert [i18n.month_name(m, short=True) for m in range(1, 13)] == fmt["shortMonths"]
    assert [i18n.month_name(m) for m in range(1, 13)] == fmt["months"]


def test_english_crop_names_match_crop_yml():
    from hazelnut.site.config import load_crops

    for crop in load_crops().values():
        assert i18n.t(f"crop.{crop.slug}.name") == crop.name
        assert i18n.t(f"crop.{crop.slug}.country") == crop.country


def test_unsigned_negative_percent_keeps_the_hyphen_in_english():
    assert i18n.fmt_pct(-0.03) == "-3%"


def test_unsigned_negative_percent_uses_the_minus_sign_in_turkish(turkish):
    assert i18n.fmt_pct(-0.03) == "−%3"
    assert i18n.fmt_pct(-0.315, 1) == "−%31,5"
    assert i18n.fmt_pct(0.03) == "%3"


# --- country names ----------------------------------------------------------------------

def test_country_key_folds_comtrade_names():
    assert i18n.country_key("Côte d'Ivoire") == "cote_d_ivoire"
    assert i18n.country_key("Serbia and Montenegro (...2005)") == "serbia_and_montenegro_2005"
    assert i18n.country_key("USA") == "usa"
    assert i18n.country_key("usa") == "usa"


# Long and abbreviated UN Comtrade names, and what the site says instead.
EN_RENAMED = {
    "Areas, nes": "Unspecified areas",
    "Bolivia (Plurinational State of)": "Bolivia",
    "Bosnia Herzegovina": "Bosnia and Herzegovina",
    "Br. Virgin Isds": "British Virgin Islands",
    "Brunei Darussalam": "Brunei",
    "Cayman Isds": "Cayman Islands",
    "Central African Rep.": "Central African Republic",
    "China, Hong Kong SAR": "Hong Kong",
    "China, Macao SAR": "Macao",
    "Christmas Isds": "Christmas Island",
    "Cook Isds": "Cook Islands",
    "Dem. People's Rep. of Korea": "North Korea",
    "Dem. Rep. of the Congo": "DR Congo",
    "Dominican Rep.": "Dominican Republic",
    "FS Micronesia": "Micronesia",
    "Faroe Isds": "Faroe Islands",
    "Fr. South Antarctic Terr.": "French Southern Territories",
    "Lao People's Dem. Rep.": "Laos",
    "Marshall Isds": "Marshall Islands",
    "Mayotte (Overseas France)": "Mayotte",
    "N. Mariana Isds": "Northern Mariana Islands",
    "Naoero": "Nauru",
    "Netherlands Antilles (...2010)": "Netherlands Antilles (to 2010)",
    "Other Asia, nes": "Other Asia",
    "Other Europe, nes": "Other Europe",
    "Rep. of Korea": "South Korea",
    "Rep. of Moldova": "Moldova",
    "Russian Federation": "Russia",
    "Serbia and Montenegro (...2005)": "Serbia and Montenegro (to 2005)",
    "Solomon Isds": "Solomon Islands",
    "State of Palestine": "Palestine",
    "Sudan (...2011)": "Sudan (to 2011)",
    "Turks and Caicos Isds": "Turks and Caicos Islands",
    "United Rep. of Tanzania": "Tanzania",
    "Viet Nam": "Vietnam",
}


def test_every_english_country_entry_is_its_comtrade_name_or_a_plain_one():
    countries = {k: v for k, v in i18n.strings("en").items() if k.startswith("country.")}
    assert len(countries) >= 160
    renamed = {f"country.{i18n.country_key(comtrade)}": shown for comtrade, shown in EN_RENAMED.items()}
    assert renamed.items() <= countries.items()
    assert all(i18n.country_name(comtrade) == shown for comtrade, shown in EN_RENAMED.items())
    for key, name in countries.items():
        if key not in renamed:
            assert key == f"country.{i18n.country_key(name)}" and i18n.country_name(name) == name
    assert not [n for n in countries.values() if re.search(r"\bnes\b|Isds|\bRep\.|\.\.\.", n)]


@pytest.mark.parametrize("text, inside", [("İç Antep fıstığı", "iç Antep fıstığı"), ("Ilık", "ılık"),
                                          ("Kuru incir", "kuru incir"), ("Olive oil", "olive oil")])
def test_a_name_inside_a_sentence_loses_only_its_first_capital(turkish, text, inside):
    assert i18n.lower_first(text) == inside


def _exports(data_dir, crop, partners):
    folder = data_dir / crop
    folder.mkdir(parents=True)
    rows = "".join(f'2020-01,shelled,"{p}",1.0,2.0\n' for p in partners)
    (folder / "exports_monthly.csv").write_text(
        "month,product,partner,net_kg,fob_usd\n" + rows, encoding="utf-8")


def test_missing_countries_lists_destinations_without_an_entry(tmp_path):
    _exports(tmp_path, "hazelnut", ["Italy", "Isle of Atlantis", "Germany", "Isle of Atlantis"])
    _exports(tmp_path, "apricot", ["USA", "Rep. of Nowhere"])
    assert i18n.missing_countries(tmp_path) == ["Isle of Atlantis", "Rep. of Nowhere"]
    assert i18n.missing_countries(tmp_path / "absent") == []


# A development gate: in CI (refreshed Comtrade data) it is deselected, and
# scripts/check_countries.py warns instead (Ruling F1).
def test_every_destination_in_the_site_data_has_a_country_entry():
    if not list((i18n.SITE_DIR / "data").glob("*/exports_monthly.csv")):
        pytest.skip("no site data")
    assert i18n.missing_countries() == []


def test_country_names_in_turkish(turkish):
    assert i18n.country_name("Italy") == "İtalya"
    assert i18n.country_name("USA") == "ABD"
    assert i18n.country_name("Côte d'Ivoire") == "Fildişi Sahili"
    assert i18n.country_name("italy") == "İtalya"  # a key works as well as a name


def test_a_country_without_an_entry_is_shown_as_it_is(turkish):
    assert i18n.country_name("Atlantis") == "Atlantis"


def test_crop_source_names():
    assert i18n.crop_source_name("national") == "national"
    assert i18n.crop_source_name("giresun") == "giresun"


def test_crop_source_names_in_turkish(turkish):
    assert i18n.crop_source_name("national") == "ulusal"


# --- case -------------------------------------------------------------------------------

def test_case_in_english():
    assert i18n.upper_first("italy took") == "Italy took"
    assert i18n.upper_first("") == ""
    assert i18n.lower("Hazelnut") == "hazelnut"
    assert i18n.lower("Iris") == "iris"


def test_case_in_turkish_keeps_dotted_and_dotless_i(turkish):
    assert i18n.upper_first("ikinci don") == "İkinci don"
    assert i18n.upper_first("ılık kış") == "Ilık kış"
    assert i18n.upper_first("2014 donu") == "2014 donu"
    assert i18n.lower("İNCİR") == "incir"
    assert i18n.lower("IĞDIR") == "ığdır"
    assert i18n.lower("Fındık") == "fındık"


def test_missing_countries_also_reads_the_trade_tables(tmp_path):
    (tmp_path / "wheat").mkdir()
    (tmp_path / "wheat" / "trade_monthly.csv").write_text(
        "month,flow,product,partner,net_kg,usd\n2024-01,export,flour,Isle of Atlantis,1,1\n"
        "2024-01,export,flour,World,1,1\n", encoding="utf-8")
    assert i18n.missing_countries(tmp_path) == ["Isle of Atlantis"]


def test_a_crop_named_after_a_place_keeps_its_capital(turkish):
    from hazelnut.site.config import load_crops
    crops = load_crops()
    assert i18n.crop_inside(crops["pistachio"]) == "Antep fıstığı" and i18n.crop_inside(crops["wheat"])[0].islower()
