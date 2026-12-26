"""Each crop's outlook tables: the right series, its own events, and never a reason to hold the crop."""

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from hazelnut.site import outlook_tables as ot
from hazelnut.site.config import load_crops
from hazelnut.site.core_pages import has_harvest
from hazelnut.site.crops import crop_module
from hazelnut.site.page_helpers import events_for
from hazelnut.site.site_data import _as_of, write_site_data

COMMON = {"price_moves", "export_normal", "export_outlook", "export_test", "harvest_estimate"}


@pytest.mark.parametrize("slug", load_crops())
def test_every_crop_has_the_outlook_tables_and_none_is_a_core_output(slug):
    mod = crop_module(slug)
    events = {"event_effects", "event_paths"} if getattr(mod, "EFFECTS", ()) else set()
    monthly = {"export_normal", "export_outlook", "export_test"}
    common = COMMON - monthly | {"season_exports"} if load_crops()[slug].season_months else COMMON
    # Without a harvest on its pages (pasta) a crop may go without the estimate; it stays empty for others.
    optional = set() if has_harvest(load_crops()[slug]) else {"harvest_estimate"}
    assert (common | events) - optional <= set(mod.OUTLOOK_BUILDERS) <= common | events
    assert not set(mod.OUTLOOK_BUILDERS) & (set(mod.BUILDERS) | set(mod.CORE_OUTPUTS))


@pytest.mark.parametrize("slug", load_crops())
def test_every_effect_starts_in_the_first_full_month_of_a_sourced_event(slug):
    starts = {e.key: e.start for e in events_for(slug)}
    for effect in getattr(crop_module(slug), "EFFECTS", ()):
        day = pd.Timestamp(starts[effect.event_key])
        first = day.to_period("M") if day.day == 1 else day.to_period("M") + 1
        assert effect.first_month == str(first), effect


def test_world_tonnes_uses_the_world_row_only():
    trade = pd.DataFrame({"month": ["2020-01"] * 3 + ["2020-02"], "flow": "export", "product": ["oil", "oil", "seed", "oil"],
                          "partner": ["World", "Iraq", "World", "World"], "net_kg": [5000.0, 4000.0, 9000.0, np.nan]})
    s = ot.world_tonnes(trade, "export", "oil")
    assert s.iloc[0] == 5.0 and np.isnan(s.iloc[1])


def test_a_zero_world_weight_beside_a_value_is_missing_or_the_sum_of_the_countries():
    # UN Comtrade, hazelnut, December 2021: 163 million dollars and a world weight of 0.
    row = lambda month, product, partner, kg, usd: dict(  # noqa: E731
        month=month, product=product, partner=partner, net_kg=kg, fob_usd=usd)
    trade = pd.DataFrame([
        row("2021-12", "shelled", "World", 0.0, 100.0), row("2021-12", "shelled", "Italy", 7000.0, 60.0),
        row("2021-12", "shelled", "Germany", 3000.0, 40.0), row("2021-12", "in_shell", "World", 500.0, 1.0),
        row("2022-01", "shelled", "World", 0.0, 100.0), row("2022-01", "shelled", "Italy", 7000.0, 60.0),
        row("2022-01", "in_shell", "World", 500.0, 1.0)])
    s = ot.world_tonnes(trade)
    assert s.iloc[0] == pytest.approx(10.5)  # the countries cover the whole value
    assert np.isnan(s.iloc[1])  # they cover 60% of it: missing, not half a month


def test_too_little_history_fails_only_its_own_table():
    prices = pd.DataFrame({"month": ["2020-01", "2020-02"], "usd_kg": [1.0, 1.1]})
    trade = pd.DataFrame({"month": ["2020-01", "2020-02"], "partner": "World", "net_kg": [1e6, 2e6]})
    empty = pd.DataFrame({"year": [], "actual": []})
    built = ot.builders(lambda t: prices, lambda t: trade, (), (), (None, None), (lambda t: empty, ()))
    for name in ("export_normal", "export_outlook", "export_test", "harvest_estimate"):
        with pytest.raises(Exception):
            built[name][0]({})


def test_a_table_that_never_had_enough_history_is_not_listed_as_out_of_date(tiny_tables, tmp_path):
    crop = load_crops()["hazelnut"]
    manifest = write_site_data(crop, tiny_tables, tmp_path / "hazelnut", datetime(2008, 1, 10, tzinfo=timezone.utc))
    assert "harvest_estimate" not in manifest["outputs"]
    assert not any(entry["stale"] for entry in manifest["outputs"].values())


def test_the_outlook_is_dated_by_its_last_real_month():
    df = pd.DataFrame({"month": ["2026-09", "2026-10"], "horizon": [1, 2]})
    assert _as_of("export_outlook", df, {}, {}) == "2026-08"
    df = pd.DataFrame({"year": [2024, 2025], "actual": [1.0, np.nan]})
    assert _as_of("harvest_estimate", df, {}, {}) == "2024"


