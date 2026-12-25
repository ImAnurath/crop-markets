import pytest

from hazelnut.site.config import CropConfig, LocalCurrency, _crop, load_crops

ENTRY = {"slug": "fig", "name": "Fig", "order": 10, "country": "Turkey", "exchanges": [], "sections": [],
         "analyses": [], "range_currencies": [], "local_currency": {"label": "TL", "column": "try_kg"}}


def test_load_crops_reads_hazelnut():
    crop = load_crops()["hazelnut"]
    assert crop.country == "Turkey"
    assert crop.range_currencies == ("usd",)
    assert crop.local_currency == LocalCurrency(label="TL", column="try_kg")
    assert crop.order == 1 and crop.outlook.export == "hazelnut"


def test_optional_settings_have_defaults():
    crop = _crop("fig", ENTRY)
    assert isinstance(crop, CropConfig) and (crop.max_lag_months, crop.gap_months) == (3, ())
    assert crop.photo is None and crop.outlook is None


@pytest.mark.parametrize("key", ["country", "name", "exchanges", "local_currency"])
def test_a_missing_setting_names_the_crop_and_the_key(key):
    with pytest.raises(ValueError, match=f"crop 'fig'.*{key}"):
        _crop("fig", {k: v for k, v in ENTRY.items() if k != key})


@pytest.mark.parametrize("value", ["TL", {"label": "TL"}, {"column": "try_kg"}, {"label": "TL", "column": 3},
                                   {"label": "", "column": "try_kg"}])
def test_a_malformed_local_currency_is_an_error(value):
    with pytest.raises(ValueError, match="local_currency"):
        _crop("fig", ENTRY | {"local_currency": value})


@pytest.mark.parametrize("change", [{"photo": {"author": "A"}}, {"outlook": {"export": "fig", "clue": "x", "y": "z"}},
                                    {"outlook": {"export": "fig", "clue": 3}}, {"group": "stones"},
                                    {"season_start": 13}])
def test_a_malformed_setting_is_an_error(change):
    with pytest.raises(ValueError, match=f"crop 'fig'.*{next(iter(change))}"):
        _crop("fig", ENTRY | change)


def test_local_currency_mom_key_follows_the_column():
    assert LocalCurrency("TL", "try_kg").mom_key == "try_mom"
    assert LocalCurrency("Rs", "inr_kg").mom_key == "inr_mom"


def test_crops_without_an_overview_page_are_not_listed_yet():
    from hazelnut.site.config import live_crops
    assert all("overview" in c.sections for c in live_crops().values())
    assert "hazelnut" in live_crops()
