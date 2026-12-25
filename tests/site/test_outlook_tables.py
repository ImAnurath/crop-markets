"""Each crop's outlook tables: the right series, its own events, and never a reason to hold the crop."""

import numpy as np
import pandas as pd
import pytest

from hazelnut.site import outlook_tables as ot
from hazelnut.site.crops import crop_module
from hazelnut.site.page_helpers import events_for
from hazelnut.site.site_data import _as_of

COMMON = {"price_moves", "export_normal", "export_outlook", "export_test", "harvest_estimate"}


@pytest.mark.parametrize("slug", ["hazelnut", "wheat", "olive-oil", "sunflower"])
def test_every_crop_has_the_outlook_tables_and_none_is_a_core_output(slug):
    mod = crop_module(slug)
    events = set() if slug == "hazelnut" else {"event_effects", "event_paths"}
    assert set(mod.OUTLOOK_BUILDERS) == COMMON | events
    assert not set(mod.OUTLOOK_BUILDERS) & (set(mod.BUILDERS) | set(mod.CORE_OUTPUTS))


@pytest.mark.parametrize("slug", ["wheat", "olive-oil", "sunflower"])
def test_every_effect_starts_in_the_first_full_month_of_a_sourced_event(slug):
    starts = {e.key: e.start for e in events_for(slug)}
    for effect in crop_module(slug).EFFECTS:
        day = pd.Timestamp(starts[effect.event_key])
        first = day.to_period("M") if day.day == 1 else day.to_period("M") + 1
        assert effect.first_month == str(first), effect


def test_world_tonnes_uses_the_world_row_only():
    trade = pd.DataFrame({"month": ["2020-01"] * 3 + ["2020-02"], "flow": "export", "product": ["oil", "oil", "seed", "oil"],
                          "partner": ["World", "Iraq", "World", "World"], "net_kg": [5000.0, 4000.0, 9000.0, np.nan]})
    s = ot.world_tonnes(trade, "export", "oil")
    assert s.iloc[0] == 5.0 and np.isnan(s.iloc[1])


def test_the_outlook_is_dated_by_its_last_real_month():
    df = pd.DataFrame({"month": ["2026-09", "2026-10"], "horizon": [1, 2]})
    assert _as_of("export_outlook", df, {}, {}) == "2026-08"
    df = pd.DataFrame({"year": [2024, 2025], "actual": [1.0, np.nan]})
    assert _as_of("harvest_estimate", df, {}, {}) == "2024"


