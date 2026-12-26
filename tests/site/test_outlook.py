"""Expected export volumes, unusual months, event effects and early harvest estimates."""

import numpy as np
import pandas as pd
import pytest

from hazelnut.site import outlook as ol


def seasonal(n=150, noise=0.05, start="2010-01", seed=1):
    rng = np.random.default_rng(seed)
    month = np.arange(n)
    values = 100 * np.exp(0.5 * np.sin(2 * np.pi * month / 12) + 0.002 * month + rng.normal(0, noise, n))
    return pd.Series(values, index=pd.period_range(start, periods=n, freq="M"))


def test_forecast_never_sees_the_months_it_predicts():
    s = seasonal()
    changed = s.copy()
    changed.iloc[120:] = 1.0
    a, b = ol.backtest(s), ol.backtest(changed)
    pd.testing.assert_frame_equal(a[a["origin"] <= 120].drop(columns="actual"),
                                  b[b["origin"] <= 120].drop(columns="actual"))


def test_forecast_keeps_the_season_and_the_test_beats_last_year():
    s = seasonal()
    out = ol.outlook(s)
    assert list(out.columns) == ["month", "horizon", "expected_t", "low_t", "high_t", "last_year_t"]
    assert out["month"].tolist() == pd.period_range(s.index[-1] + 1, periods=12, freq="M").astype(str).tolist()
    truth = 100 * np.exp(0.5 * np.sin(2 * np.pi * np.arange(150, 162) / 12) + 0.002 * np.arange(150, 162))
    assert np.abs(np.log(out["expected_t"] / truth)).max() < 0.12
    assert (out["low_t"] < out["expected_t"]).all() and (out["expected_t"] < out["high_t"]).all()
    test = ol.outlook_test(s)
    assert test["horizon"].tolist() == list(range(1, 13)) and (test["error"] < test["last_year_error"]).all()
    assert test["covered"].between(0.6, 0.95).all() and (test["n"] >= 24).all()


def test_beats_last_year_needs_the_first_six_months_to_be_better():
    test = pd.DataFrame({"horizon": range(1, 13), "error": 0.2, "last_year_error": 0.3})
    assert ol.passes(test)
    assert not ol.passes(test.assign(error=0.28))  # better, but by less than 10%
    assert not ol.passes(test.assign(error=np.nan))


def test_a_drop_is_flagged_and_normal_seasons_rarely_are():
    s = seasonal()
    assert (ol.unusual_exports(s)["flag"] != "").mean() < 0.12
    s.iloc[130] *= 0.3
    out = ol.unusual_exports(s)
    row = out.set_index("month").loc[str(s.index[130])]
    assert row["flag"] == "low" and row["export_t"] < row["low_t"]


def test_a_missing_month_stays_empty_and_is_not_flagged():
    s = seasonal()
    s.iloc[130] = np.nan
    row = ol.unusual_exports(s).set_index("month").loc[str(s.index[130])]
    assert np.isnan(row["export_t"]) and row["flag"] == ""


def test_price_moves_flag_only_what_was_large_for_its_time():
    steps = np.random.default_rng(5).uniform(-0.03, 0.03, 80)
    prices = pd.Series(np.exp(steps.cumsum()), index=pd.period_range("2015-01", periods=80, freq="M"))
    prices.iloc[60:] *= 1.5
    out = ol.price_moves(prices).set_index("month")
    assert out.loc["2020-01", "flag"] == "high" and out.loc["2020-01", "change"] > 0.4
    assert (out["flag"] != "").mean() < 0.12
    prices.iloc[70] = np.nan
    assert ol.price_moves(prices).set_index("month").loc[["2020-11", "2020-12"], "change"].isna().all()


def test_event_effect_is_told_apart_only_when_it_is_larger_than_ordinary_gaps():
    s = seasonal()
    s.iloc[130:142] *= 0.4
    effect, path = ol.event_effect(s, str(s.index[130]))
    assert effect["gap"] == pytest.approx(-0.6, abs=0.08) and effect["share_as_big"] < 0.05
    assert len(path) == 12 and (path["actual_t"] < path["low_t"]).mean() > 0.8
    quiet, _ = ol.event_effect(seasonal(), str(s.index[130]))
    assert quiet["share_as_big"] > 0.1


def test_event_effect_waits_for_enough_months_after_the_event():
    s = seasonal()
    assert ol.event_effect(s, str(s.index[-3])) is None


def harvests(n=50):
    rng = np.random.default_rng(3)
    return pd.Series(100 * np.exp(0.4 * (-1.0) ** np.arange(n) + rng.normal(0, 0.05, n)), index=range(1975, 1975 + n))


def test_harvest_estimate_uses_the_two_year_cycle_and_beats_the_average():
    y = harvests()
    out = ol.harvest_estimate(y)
    assert out["year"].iloc[-1] == 2025 and np.isnan(out["actual"].iloc[-1])
    assert out["estimate"].iloc[-1] == pytest.approx(100 * np.exp(0.4), rel=0.15)
    score = ol.harvest_score(out)
    assert score["error"] < score["simple_error"] and score["passes"] and score["years"] >= 20


def test_harvest_must_beat_the_better_of_the_two_simple_rules():
    d = pd.DataFrame({"year": [2020, 2021], "actual": 100.0, "estimate": 104.0, "average": 130.0, "last": 104.1})
    assert not ol.harvest_score(d)["passes"]
    assert ol.harvest_score(d.assign(last=110.0))["passes"]


def test_harvest_estimate_never_sees_its_own_year():
    y = harvests()
    a = ol.harvest_estimate(y).set_index("year")["estimate"]
    y.loc[2020:] = 1.0
    b = ol.harvest_estimate(y).set_index("year")["estimate"]
    pd.testing.assert_series_equal(a.loc[:2020], b.loc[:2020])


def test_harvest_estimate_with_weather_skips_the_next_year_without_its_weather():
    y = harvests()
    rain = pd.Series(np.linspace(-1, 1, 50), index=y.index, name="rain")
    assert ol.harvest_estimate(y, rain.to_frame())["year"].iloc[-1] == 2024
    rain.loc[2025] = 0.0
    assert ol.harvest_estimate(y, rain.to_frame())["year"].iloc[-1] == 2025


def test_the_price_band_is_blank_only_in_long_gaps():
    from hazelnut.site.outlook_pages import price_band
    n = 40
    change = [0.0] * 5 + [None] * 3 + [0.0] * 5 + [None] * 20 + [0.0] * 7
    moves = pd.DataFrame({"month": pd.period_range("2010-01", periods=n, freq="M").astype(str), "usd_kg": change,
                          "change": change, "low": -1.0, "high": 1.0})
    band = price_band(moves)
    assert band["low"].iloc[:13].notna().all() and band["low"].iloc[13:33].isna().all() and band["low"].iloc[33:].notna().all()


def test_the_test_text_says_up_to_which_month_it_was_better():
    from hazelnut.site.outlook_pages import test_text as words
    test = pd.DataFrame({"horizon": range(1, 13), "error": [0.10] * 9 + [0.21] * 3, "last_year_error": 0.20})
    assert words(test).startswith("Yes, up to 9 months ahead")
    assert words(test.assign(error=0.10)).startswith("Yes. ")
    assert words(test.assign(error=0.30)).startswith("Not clearly.")
