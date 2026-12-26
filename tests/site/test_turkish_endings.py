"""The Turkish possessive ending of a number, as its last word takes it."""
import pytest

from hazelnut.site import i18n

# The last word of every number from 0 to 99, with its ending as written by hand.
ONES = {1: "i", 2: "si", 3: "ü", 4: "ü", 5: "i", 6: "sı", 7: "si", 8: "i", 9: "u"}
TENS = {10: "u", 20: "si", 30: "u", 40: "ı", 50: "si", 60: "ı", 70: "i", 80: "i", 90: "ı"}


def test_every_whole_percent():
    want = {0: "ı", 100: "ü"} | TENS | {t + o: end for t in (0, *TENS) for o, end in ONES.items()}
    assert len(want) == 101
    assert {n: i18n.ending(f"%{n}") for n in range(101)} == {n: f"'{end}" for n, end in want.items()}


@pytest.mark.parametrize("number, case, out", [
    ("%33", "i", "'ü"), ("%57", "inde", "'sinde"), ("%62", "ini", "'sini"), ("%40", "ini", "'ını"),
    ("%10", "inde", "'unda"), ("%4", "ine", "'üne"), ("%6", "inden", "'sından"), ("%100", "inin", "'ünün"),
    ("%6,1", "i", "'i"), ("%0,3", "ini", "'ünü"), ("%5,0", "i", "'ı"), ("%12,40", "i", "'ı"),  # the decimals
    ("1.234", "i", "'ü"), ("1.000", "i", "'i"), ("2.500", "i", "'ü"), ("3.000.000", "i", "'u"),
    ("−%7", "i", "'si"), ("yok", "i", "")])
def test_endings_with_a_case(number, case, out):
    assert i18n.ending(number, case) == out


def test_a_text_asks_for_the_ending_in_its_field(monkeypatch):
    template = {"x": "ihracatın {share:'i}, ayların {months:'inde} %{y}"}
    monkeypatch.setattr(i18n, "strings", lambda code: template)
    assert i18n.t("x", share="%33", months="%57") == "ihracatın %33'ü, ayların %57'sinde %{y}"
    assert i18n.fields(template["x"]) == {"share", "months", "y"}


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_texts_use_only_known_endings(lang):
    endings = {m[2] for text in i18n.strings(lang).values() for m in i18n._FIELD.finditer(text) if m[2]}
    assert endings <= {*i18n._CASES, *i18n._PLACES} and (lang == "tr" or not endings)


@pytest.mark.parametrize("words, at, since, to", [
    ("2012", "'de", "'den", "'ye"), ("Ocak 2026", "'da", "'dan", "'ya"), ("2025", "'te", "'ten", "'e"),
    ("2023", "'te", "'ten", "'e"), ("Ağustos 2020", "'de", "'den", "'ye"), ("2024", "'te", "'ten", "'e"),
    ("2010", "'da", "'dan", "'a"), ("2019", "'da", "'dan", "'a"), ("2000", "'de", "'den", "'e"),
    ("Irak", "'ta", "'tan", "'a"), ("Irak ve Romanya", "'da", "'dan", "'ya"), ("ABD", "'de", "'den", "'ye"),
    ("Birleşik Krallık", "'ta", "'tan", "'a"), ("Birleşik Arap Emirlikleri", "'nde", "'nden", "'ne"),
    ("Fildişi Sahili", "'nde", "'nden", "'ne"), ("Faroe Adaları", "'nda", "'ndan", "'na"),
    ("Dominik Cumhuriyeti", "'nde", "'nden", "'ne"), ("Hindistan", "'da", "'dan", "'a"),
    ("Hollanda ve Mısır", "'da", "'dan", "'a"), ("Suriye", "'de", "'den", "'ye"),
    ("İsrail", "'de", "'den", "'e"), ("Portekiz", "'de", "'den", "'e"), ("Senegal", "'de", "'den", "'e"),
    ("Hong Kong (Çin)", "'de", "'den", "'e")])
def test_places_and_dates_take_the_ending_of_their_last_word(words, at, since, to):
    assert [i18n.ending(words, case) for case in ("de", "den", "ye")] == [at, since, to]
