"""Behaviour of the catalogue and compare functions in site/assets/catalogue.js, run
under Node (tests/site/catalogue_js_harness.js). Skipped when node is not installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from hazelnut.site.config import SITE_DIR

NODE = shutil.which("node")
HARNESS = Path(__file__).with_name("catalogue_js_harness.js")
SCRIPT = SITE_DIR / "assets" / "catalogue.js"
KNOWN = ["hazelnut", "wheat", "olive-oil", "sunflower", "fig"]

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def js(name: str, *args):
    done = subprocess.run([NODE, str(HARNESS), str(SCRIPT), name, json.dumps(args)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_script_tag_adds_one_global():
    out = js("globals")
    assert out["added"] == ["CropCatalogue"]
    assert {"parseSelection", "rebase", "sortRows", "formatPrice"} <= set(out["functions"])


# --- the compare link -------------------------------------------------------------------

@pytest.mark.parametrize("search, slugs, problem", [
    ("?crops=wheat,sunflower", ["wheat", "sunflower"], None),
    ("?crops=wheat%2Csunflower&from=2015-01", ["wheat", "sunflower"], None),
    ("?crops=wheat,cocoa,sunflower", ["wheat", "sunflower"], "unknown_crop"),
    ("?crops=wheat", ["wheat"], "pick_two"),
    ("?crops=wheat,cocoa", ["wheat"], "pick_two"),
    ("?crops=wheat,wheat", ["wheat"], "pick_two"),
    ("?crops=wheat,wheat,sunflower,", ["wheat", "sunflower"], None),
    ("?crops=fig,wheat,olive-oil,sunflower,hazelnut", ["fig", "wheat", "olive-oil", "sunflower"], "too_many"),
    ("?crops=", [], "pick_two"),
    ("", [], "pick_two"),
])
def test_selection_from_the_url(search, slugs, problem):
    assert js("parseSelection", search, KNOWN) == {"slugs": slugs, "problem": problem}


@pytest.mark.parametrize("bad", [
    "<img src=x onerror=alert(1)>", "%3Cscript%3E", "__proto__", "constructor", "../wheat", "WHEAT", "%", "%E0%A4%A"])
def test_only_known_slugs_leave_the_url(bad):
    out = js("parseSelection", f"?crops={bad},wheat,sunflower", KNOWN)
    assert out == {"slugs": ["wheat", "sunflower"], "problem": "unknown_crop"}


@pytest.mark.parametrize("search, start, cur", [
    ("?crops=wheat&from=2015-01&cur=usd", "2015-01", "usd"),
    ("?cur=try", None, "try"),
    ("?cur=eur", None, "eur"),
    ("", None, None),
    ("?from=2015-13&cur=gbp", None, None),
    ("?from=2015-00", None, None),
    ("?from=2015-1", None, None),
    ("?from=2015-01-01", None, None),
    ("?from=2015-01%0A&cur=usd%0A", None, None),
    ("?from=%3Cb%3E2015-01&cur=%3Cb%3E", None, None),
    ("?cur=USD", None, None),
    ("?cur=constructor&from=__proto__", None, None),
])
def test_only_valid_options_leave_the_url(search, start, cur):
    assert js("parseOptions", search) == {"from": start, "cur": cur}


def test_compare_link_round_trips():
    link = js("compareLink", ["wheat", "olive-oil"], "2015-01", "usd")
    assert link == "compare.html?crops=wheat,olive-oil&from=2015-01&cur=usd"
    search = link.removeprefix("compare.html")
    assert js("parseSelection", search, KNOWN) == {"slugs": ["wheat", "olive-oil"], "problem": None}
    assert js("parseOptions", search) == {"from": "2015-01", "cur": "usd"}
    assert js("compareLink", ["wheat", "fig"], None, None) == "compare.html?crops=wheat,fig"


# --- the compare chart ------------------------------------------------------------------

MONTHS = ["2020-01", "2020-02", "2020-03", "2020-04"]


def test_rebase_starts_where_every_crop_has_a_price():
    series = {"months": MONTHS, "values": {"wheat": [1, 2, 4, 5], "fig": [None, None, 10, None]}}
    assert js("rebase", series, "2020-01") == {
        "months": ["2020-03", "2020-04"], "values": {"wheat": [100, 125], "fig": [100, None]}}


def test_rebase_starts_no_earlier_than_asked():
    series = {"months": MONTHS, "values": {"wheat": [1, 2, 4, 5], "fig": [1, 1, 2, 3]}}
    out = js("rebase", series, "2020-02")
    assert out == {"months": MONTHS[1:], "values": {"wheat": [100, 200, 250], "fig": [100, 200, 300]}}
    assert js("rebase", series, None)["months"] == MONTHS


@pytest.mark.parametrize("fig, start", [([None] * 4, "2020-01"), ([0, 0, 0, 0], "2020-01"), ([1, 1, 1, 1], "2021-01")])
def test_rebase_without_a_common_month_is_empty(fig, start):
    series = {"months": MONTHS, "values": {"wheat": [1, 2, 4, 5], "fig": fig}}
    assert js("rebase", series, start) == {"months": [], "values": {"wheat": [], "fig": []}}


def test_series_from_price_rows_line_up_by_month():
    rows = [{"month": "2020-02", "crop": "wheat", "usd_kg": "0.25"}, {"month": "2020-01", "crop": "wheat", "usd_kg": ""},
            {"month": "2020-02", "crop": "fig", "usd_kg": 3}, {"month": "2020-03", "crop": "fig", "usd_kg": None},
            {"month": "2019-01", "crop": "hazelnut", "usd_kg": 4}]
    assert js("seriesOf", rows, ["wheat", "fig"], "usd") == {
        "months": ["2020-01", "2020-02", "2020-03"],
        "values": {"wheat": [None, 0.25, None], "fig": [None, 3, None]}}


# --- the table --------------------------------------------------------------------------

ROWS = [{"n": "b", "v": 2}, {"n": "x", "v": None}, {"n": "c", "v": 10}, {"n": "y"}, {"n": "a", "v": -1}]


@pytest.mark.parametrize("direction, order", [("asc", "abcxy"), ("desc", "cbaxy")])
def test_sort_puts_missing_values_last_in_both_directions(direction, order):
    assert "".join(r["n"] for r in js("sortRows", ROWS, "v", direction)) == order


def test_sort_orders_text_by_the_given_locale():
    rows = [{"n": "Zeytin"}, {"n": "Çay"}, {"n": "Defne"}, {"n": "Ceviz"}]
    assert [r["n"] for r in js("sortRows", rows, "n", "asc", "tr")] == ["Ceviz", "Çay", "Defne", "Zeytin"]


@pytest.mark.parametrize("value, currency, locale, text", [
    (0.2514, "usd", "en", "0.251"),
    (0.2514, "eur", "tr", "0,251"),
    (0.2514, "try", "en", "0.25"),
    (1, "usd", "en", "1.00"),
    (3.9086, "usd", "en", "3.91"),
    (1234.5, "try", "en", "1,234.50"),
    (1234.5, "try", "tr", "1.234,50"),
    (0, "usd", "en", "0.000"),
])
def test_price_decimals(value, currency, locale, text):
    assert js("formatPrice", value, currency, locale, "N/A") == text


def test_a_missing_price_is_the_given_text():
    assert js("formatPrice", None, "usd", "en", "N/A") == "N/A"
    assert js("formatPrice", None, "usd", "tr", "yok") == "yok"
