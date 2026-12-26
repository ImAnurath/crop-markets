"""Dashboard helpers in page_helpers: load-or-None, panel heads and computed takeaways."""
import re
from pathlib import Path

import pandas as pd
import pytest

from hazelnut.site import page_helpers as ph
from hazelnut.site.labels import METHODS, method_name

REPO = Path(__file__).resolve().parents[2]


# --- loading ----------------------------------------------------------------------------

def test_read_csv_or_none_reads_a_good_file(tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("x,y\n1,2\n", encoding="utf-8")
    df = ph.read_csv_or_none(f, required=("x", "y"))
    assert df is not None and df.to_dict("list") == {"x": [1], "y": [2]}


def test_read_csv_or_none_missing_file(tmp_path):
    assert ph.read_csv_or_none(tmp_path / "nope.csv") is None


@pytest.mark.parametrize("text", ["", "x,y\n", "\x00\x01garbage\n\"unclosed"])
def test_read_csv_or_none_empty_or_unreadable(tmp_path, text):
    f = tmp_path / "a.csv"
    f.write_text(text, encoding="utf-8")
    assert ph.read_csv_or_none(f, required=("x", "y")) is None


def test_read_csv_or_none_missing_required_column(tmp_path):
    f = tmp_path / "a.csv"
    f.write_text("x\n1\n", encoding="utf-8")
    assert ph.read_csv_or_none(f, required=("x", "y")) is None
    assert ph.read_csv_or_none(f) is not None


def test_read_csv_or_none_a_directory_is_unreadable(tmp_path):
    assert ph.read_csv_or_none(tmp_path) is None


def test_unavailable_html_has_the_exact_text():
    html = ph.unavailable_html()
    assert "This chart's data is not available in this refresh." in html
    assert 'class="chart-error"' in html


def test_panel_head_escapes_and_uses_h2():
    html = ph.panel_head_html("Price <b>", "A & B")
    assert '<h2 class="ptitle">Price &lt;b&gt;</h2>' in html
    assert '<div class="sub">A &amp; B</div>' in html


# --- method names -----------------------------------------------------------------------

def test_method_names_are_shared_with_the_workbook():
    from hazelnut.site import workbook

    assert workbook.method_name is method_name
    assert all(method_name(m) != m for m in METHODS)  # each has a readable name
    assert method_name("chronos") == "Chronos-Bolt"
    assert method_name("mystery") == "mystery"


# --- price history ----------------------------------------------------------------------

def _prices(values: dict[str, float]) -> pd.DataFrame:
    return pd.DataFrame({"month": list(values), "usd_kg": list(values.values())})


def test_shock_move_is_low_before_peak_to_peak():
    p = _prices({"2013-12": 3.3, "2014-01": 3.0, "2014-02": 2.9, "2014-03": 5.0,
                 "2014-04": 7.5, "2014-05": 1.0, "2014-06": 6.0})
    move = ph.shock_move(p, "2014-01", "2014-06")
    # the low must come before the peak: 1.0 in May (after the peak) does not count
    assert (move.low_month, move.low, move.peak_month, move.peak) == ("2014-02", 2.9, "2014-04", 7.5)
    assert move.months == 2


def test_shock_move_with_no_prices_in_the_window_is_none():
    assert ph.shock_move(_prices({"2013-12": 3.3}), "2014-01", "2014-06") is None


def test_price_subtitle_is_computed_from_the_prices():
    p = _prices({"2014-01": 3.0, "2014-03": 2.9, "2015-05": 7.59,
                 "2025-01": 3.69, "2025-10": 7.56})
    sub = ph.price_subtitle(p, [("the 2014 frost", ("2014-01", "2015-12")),
                                ("the 2025 short crop", ("2025-01", "2025-12"))])
    assert sub == ("The 2014 frost took the price from $2.90 to $7.59 in 14 months; "
                   "the 2025 short crop, from $3.69 to $7.56 in 9 months.")


def test_price_subtitle_without_shock_data_falls_back():
    sub = ph.price_subtitle(_prices({"2020-01": 3.0}), [("the 2014 frost", ("2014-01", "2015-12"))])
    assert sub == "Monthly exchange price; shaded periods are supply shocks."


# --- range ------------------------------------------------------------------------------

RANGE = pd.DataFrame({
    "horizon": [1, 3, 6], "target_month": ["2026-10", "2026-12", "2027-03"],
    "q05": [3.7, 3.2, 2.8], "q10": [3.94, 3.45, 3.0651], "q50": [4.26, 4.33, 4.35],
    "q90": [4.78, 5.40, 6.049], "q95": [5.06, 5.81, 6.66],
    "from_month": ["2026-09"] * 3, "from_usd": [4.2824] * 3,
})


def test_range_subtitle_uses_the_longest_horizon():
    assert ph.range_subtitle(RANGE) == (
        "If past 6-month moves repeat, 80% of the time the March 2027 price "
        "lands between $3.07 and $6.05."
    )


def test_range_coverage_note():
    ranges = pd.DataFrame({"method": ["naive_emp", "naive_emp", "sarima"], "horizon": [1, 6, 6],
                           "cov80": [0.81, 0.8312, 0.5]})
    assert ph.range_coverage_note(ranges, "naive_emp", 6) == (
        "In testing, the 80% range held 83% of the time at 6 months."
    )
    assert ph.range_coverage_note(ranges, "naive_emp", 3) is None
    assert ph.range_coverage_note(None, "naive_emp", 6) is None


def test_range_label_from_crops_yml_currencies():
    assert ph.range_currencies_label(("usd",)) == "USD"
    assert ph.range_currencies_label(("usd", "eur")) == "USD, EUR"


# --- exports ----------------------------------------------------------------------------

TOP = pd.DataFrame({"partner": ["Italy", "Germany", "France", "Other"],
                    "net_kg": [3e7, 2.5e7, 8e6, 1.9e7], "fob_usd": [1, 1, 1, 1],
                    "share": [0.2853, 0.2246, 0.0735, 0.1694]})


def test_exports_subtitle_names_the_top_partners_and_their_share():
    assert ph.exports_subtitle(TOP, "December 2025") == (
        "Italy and Germany took 51% of export volume in the 12 months to December 2025."
    )
    assert ph.exports_subtitle(TOP, "December 2025", n=3).startswith(
        "Italy, Germany and France took 58%")


def test_exports_subtitle_ignores_other_even_when_large():
    top = TOP.assign(share=[0.1, 0.05, 0.02, 0.83])
    assert ph.exports_subtitle(top, "December 2025", n=1).startswith("Italy took 10%")


# --- crop vs price ----------------------------------------------------------------------

def _harvests(n=12, months=12):
    """``n`` harvests with a price that rises for years but falls after every bigger harvest."""
    years = list(range(2001, 2001 + n))
    crop = pd.DataFrame({"year": years, "season": [f"{y}/{(y + 1) % 100:02d}" for y in years],
                         "crop_t": [(100 + 10 * i) * (1.3 if i % 2 else 1) for i in range(n)],
                         "season_avg_usd": [(1 + 0.2 * i) / (1.2 if i % 2 else 1) for i in range(n)]})
    prices = pd.DataFrame([{"month": str(m), "season": s, "usd_kg": 1.0 if i < months else None}
                           for y, s in zip(years, crop["season"])
                           for i, m in enumerate(pd.period_range(f"{y}-09", periods=12, freq="M"))])
    return crop, prices


def test_the_harvest_panel_compares_changes_not_levels():
    crop, prices = _harvests()
    assert crop["crop_t"].corr(crop["season_avg_usd"]) > 0  # both rose over the years
    changes = ph.yearly_changes(crop, "crop_t", prices)
    assert len(changes) == 11 and changes["harvest"].iloc[0] == pytest.approx(110 * 1.3 / 100 - 1)
    assert changes["harvest"].corr(changes["price"]) < -0.9
    assert ph.crop_price_subtitle(changes).startswith("A bigger harvest than the year before has usually come with a lower price")


def test_a_season_with_few_prices_gives_no_change():
    crop, prices = _harvests()
    few = prices["season"].eq("2005/06") & prices["month"].str[5:].astype(int).between(1, 8)  # 4 of 12 left
    prices.loc[few, "usd_kg"] = None
    assert not {2005, 2006} & set(ph.yearly_changes(crop, "crop_t", prices)["year"])
    assert ph.yearly_changes(*[_harvests(months=ph.MIN_PRICED_MONTHS - 1)[0], "crop_t",
                               _harvests(months=ph.MIN_PRICED_MONTHS - 1)[1]]).empty


def test_the_running_season_and_a_missing_year_give_no_change():
    crop, prices = _harvests()
    running = prices[~((prices["season"] == "2012/13") & (prices["month"] > "2013-06"))]  # 10 months so far
    assert ph.yearly_changes(crop, "crop_t", running)["year"].max() == 2011
    assert not {2004, 2005} & set(ph.yearly_changes(crop[crop["year"] != 2004], "crop_t", prices)["year"])
    assert ph.yearly_changes(crop, "crop_t", None).empty


@pytest.mark.parametrize("sign, words", [
    (-1, "has usually come with a lower price"), (1, "has not come with a lower price")])
def test_crop_price_subtitle_says_which_way(sign, words):
    changes = pd.DataFrame({"year": range(10), "harvest": range(10), "price": [sign * i for i in range(10)]})
    assert words in ph.crop_price_subtitle(changes)


def test_one_extreme_year_does_not_make_a_pattern(monkeypatch):
    """Dried figs: the harvest of 2007 alone (-28%, price +97%) turned "says little" into "usually"."""
    changes = pd.DataFrame({"year": range(2001, 2011),
                            "harvest": [0.1, -0.1, 0.1, -0.1, 0.0, 0.05, -0.9, 0.1, -0.1, 0.0],
                            "price": [0.1, -0.1, -0.1, 0.1, 0.0, 0.02, 2.0, 0.0, 0.0, 0.05]})
    text = ph.crop_price_subtitle(changes)
    assert text.startswith("How much the harvest changed says little") and "over 9 yearly changes" in text
    assert "2007 is left out" in text
    monkeypatch.setattr(ph.i18n, "LANG", "tr")
    assert "2007 dışarıda bırakıldı" in ph.crop_price_subtitle(changes)


def test_a_pattern_that_holds_without_any_one_year_leaves_none_out():
    changes = pd.DataFrame({"year": range(10), "harvest": range(10), "price": [-i for i in range(10)]})
    assert "left out" not in ph.crop_price_subtitle(changes)


def test_too_few_changes_say_so_and_give_no_correlation(monkeypatch):
    few = pd.DataFrame({"year": [2020, 2021, 2022], "harvest": [0.1, -0.1, 0.2], "price": [-0.1, 0.1, -0.2]})
    assert ph.crop_price_subtitle(few).startswith("Too few seasons to compare: only 3 yearly changes")
    monkeypatch.setattr(ph.i18n, "LANG", "tr")
    assert "korelasyon" not in ph.crop_price_subtitle(few, "export_value")


def test_shares_that_read_the_same_get_a_decimal():
    assert ph.fmt_pcts(0.061, 0.058) == ["6.1%", "5.8%"]
    assert ph.fmt_pcts(0.12, 0.058) == ["12%", "6%"]


# --- scoreboard -------------------------------------------------------------------------

def _board(ratios: dict[str, list[float]], n=(236, 234, 231)) -> pd.DataFrame:
    rows = []
    for m, rs in ratios.items():
        for h, r, k in zip((1, 3, 6), rs, n):
            rows.append({"method": m, "horizon": h, "n": k, "mae": r * 0.3, "ratio": r})
    return pd.DataFrame(rows)


DEV = _board({"chronos": [1.08, 1.07, 1.06], "naive": [1.0, 1.0, 1.0],
              "sarima": [1.04, 1.02, 1.04], "season_reg": [3.16, 1.63, 1.09]})


def test_scoreboard_rows_put_naive_first_then_by_mean_ratio():
    rows = ph.scoreboard_rows(DEV)
    assert [r[0] for r in rows] == ["naive", "sarima", "chronos", "season_reg"]
    assert rows[1][1] == "SARIMA" and rows[1][2] == {1: 1.04, 3: 1.02, 6: 1.04}


def test_scoreboard_subtitle_when_nothing_beats_naive():
    assert ph.scoreboard_subtitle(DEV) == (
        "Each method's error divided by naive's (the price stays where it is): above 1 is "
        "worse. None beat naive at any horizon."
    )


def test_scoreboard_subtitle_does_not_crown_a_winner():
    dev = _board({"naive": [1, 1, 1], "sarima": [0.98, 1.02, 1.04]})
    sub = ph.scoreboard_subtitle(dev)
    assert "1 of 3 method-horizon scores came in under 1" in sub
    assert "win" not in sub.lower() and "best" not in sub.lower()


def test_scoreboard_html_table_naive_amber_and_footnote():
    hold = _board({"chronos": [1.15, 0.998, 0.99], "naive": [1, 1, 1],
                   "sarima": [0.95, 1.02, 1.01]}, n=(24, 24, 24))
    html = ph.scoreboard_html(DEV, hold, "analyses/forecasting.qmd")
    assert html.count("<tr") == 1 + 4
    assert 'data-quarto-disable-processing="true"' in html  # keep Quarto off the table
    assert '<tr class="hl"><td>Naive</td>' in html
    assert '<th class="n" scope="col">1 mo</th>' in html and ">6 mo</th>" in html
    assert '<td class="n">3.16</td>' in html
    assert "over 231 to 236 forecasts per horizon" in html
    assert "scored once, never tuned on" in html
    assert "no method beat naive at every horizon" in html
    assert 'href="analyses/forecasting.qmd"' in html


def test_scoreboard_html_without_holdout_still_links_the_analysis():
    html = ph.scoreboard_html(DEV, None, "analyses/forecasting.qmd")
    assert "holdout" not in html.lower()
    assert 'href="analyses/forecasting.qmd"' in html


def test_scoreboard_holdout_names_methods_under_naive_everywhere():
    hold = _board({"naive": [1, 1, 1], "sarima": [0.9, 0.95, 0.99]}, n=(24, 24, 24))
    html = ph.scoreboard_html(DEV, hold, "x.qmd")
    assert "SARIMA came in under naive at every horizon" in html


def test_read_json_or_none(tmp_path):
    f = tmp_path / "m.json"
    f.write_text('{"as_of": "2026-09"}', encoding="utf-8")
    assert ph.read_json_or_none(f) == {"as_of": "2026-09"}
    assert ph.read_json_or_none(tmp_path / "nope.json") is None
    f.write_text("{not json", encoding="utf-8")
    assert ph.read_json_or_none(f) is None


def test_range_legend_names_both_lines_and_both_ranges():
    out = ph.range_legend_html()
    assert re.findall(r'class="(key-[^"]+)"', out) == ["key-middle", "key-today", "key-80", "key-90"]
    assert re.findall(r"</i>([^<]+)</li>", out) == [
        "Middle estimate", "Today's price", "80% range", "90% range"]


def test_range_legend_hides_with_the_chart():
    scss = (REPO / "site/theme/tokens.scss").read_text(encoding="utf-8")
    assert ".range-body.is-untested .range-legend" in scss


def test_shock_reasons_skip_a_shock_without_an_explanation():
    shocks = [("2014-01", "2015-12"), ("2030-01", "2030-12")]
    out = ph.shock_reasons_html(
        "Why?", shocks, {"2014": ("Frost & <loss>.", "PBS", "https://x.test/?a=1&b=2")})
    assert out.count("<li>") == 1 and "<strong>2014-15</strong>" in out and "2030" not in out
    assert "Frost &amp; &lt;loss&gt;." in out
    assert '<a href="https://x.test/?a=1&amp;b=2">PBS</a>' in out


def test_shock_reasons_with_nothing_to_explain():
    assert ph.shock_reasons_html("Why?", [("2030-01", "2030-12")], {}) == ""


def test_shock_years_label():
    shocks = [("2005-01", "2005-12"), ("2014-01", "2015-12"), ("2025-01", "2025-12")]
    assert ph.shock_years_label(shocks) == "2005, 2014-15 and 2025"
    assert ph.shock_years_label([("1999-06", "2001-02")]) == "1999-2001"


def test_scoreboard_html_links_method_names_to_their_methods_cards():
    html = ph.scoreboard_html(DEV, None, "x.qmd", methods_href="../methods.qmd")
    assert '<a href="../methods.qmd#naive">Naive</a>' in html
    assert "methods.qmd" not in ph.scoreboard_html(DEV, None, "x.qmd")


# --- Turkish ----------------------------------------------------------------------------

def test_price_subtitle_in_turkish_raises_a_dotted_i(turkish):
    p = _prices({"2014-01": 3.0, "2015-05": 7.59})
    assert ph.price_subtitle(p, [("ilk don", ("2014-01", "2015-12"))]) == (
        "İlk don, fiyatı 16 ay içinde 3,00 $ seviyesinden 7,59 $ seviyesine çıkardı.")


def test_exports_subtitle_in_turkish_names_destinations_in_turkish(turkish):
    assert ph.exports_subtitle(TOP, "Aralık 2025") == (
        "İtalya ve Almanya, Aralık 2025 ile biten 12 ayda ihracat hacminden %51 pay aldı."
    )
