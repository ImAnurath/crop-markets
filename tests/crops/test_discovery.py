"""Crop folders are found by themselves, and a broken one is named."""

import re
import sys

import pandas as pd
import pytest

from hazelnut import crops
from hazelnut.site import i18n
from hazelnut.site.config import load_crops
from hazelnut.site.crops import crop_module
from hazelnut.site.page_helpers import events_for

LIVE = ["hazelnut", "wheat", "olive-oil", "sunflower"]
SHARED_FAMILIES = ("event.", "crop_data.product.", "crop_data.series.", "data_made.product.", "core.outlook.product.",
                   "core.effect.product.", "catalogue.role.")
SETTINGS = """slug: {slug}
name: Fig
order: {order}
country: Turkey
exchanges: []
sections: [overview]
analyses: []
range_currencies: []
local_currency: {{label: TL, column: try_kg}}
"""


@pytest.fixture
def add(tmp_path, monkeypatch):
    """Writes a crop folder beside the real ones: add("fig", {"en.yml": ...}) -> its path."""
    monkeypatch.setattr(crops, "__path__", [*crops.__path__, str(tmp_path)])
    i18n._load.cache_clear()

    def write(module, files=None, slug=None, order=10):
        folder = tmp_path / module
        folder.mkdir()
        slug = slug or module.replace("_", "-")
        defaults = {"crop.yml": SETTINGS.format(slug=slug, order=order), "en.yml": "", "tr.yml": ""}
        for name, text in (defaults | (files or {})).items():
            if text is not None:
                (folder / name).write_text(text, encoding="utf-8")
        return folder

    yield write
    i18n._load.cache_clear()
    for name in [m for m in sys.modules if m.startswith("hazelnut.crops.made_up")]:
        del sys.modules[name]


def test_the_live_crops_come_first_and_in_order():
    found = crops.folders()
    assert list(found)[:4] == LIVE and list(load_crops()) == list(found)
    assert all((folder / "crop.yml").is_file() for folder in found.values())


def test_a_new_folder_is_all_a_crop_needs(add):
    name = 'crop:\n  made-up:\n    name: "%s"\n'
    add("made_up", {"en.yml": name % "Fig", "tr.yml": name % "İncir",
                      "events.csv": "start,end,event_key,source_url\n2024-01-05,,b,https://x\n"
                                    "2023-01-05,2023-02-01,a,https://x\n2025-01-01,,no_source,\n",
                      "data.py": "SPEC = 'fig'\n"}, order=3)
    assert list(crops.folders())[:4] == ["hazelnut", "wheat", "made-up", "olive-oil"]  # order 3 twice: by slug
    assert load_crops()["made-up"].name == "Fig"
    assert i18n.strings("tr")["crop.made-up.name"] == "İncir"
    assert crop_module("made-up").SPEC == "fig"
    assert [(e.key, e.start, e.end) for e in events_for("made-up")] == [
        ("a", "2023-01-05", "2023-02-01"), ("b", "2024-01-05", None)]  # by date, and never without a source
    assert "made-up" in set(crops.table("events")["crop"])


def test_crop_code_runs_only_when_asked_for(add):
    add("made_up", {"data.py": "raise RuntimeError('broken')\n"})
    assert "made-up" in load_crops()
    with pytest.raises(RuntimeError, match="broken"):
        crop_module("made-up")
    assert crop_module("wheat").SPEC.headline == "bread"


def test_a_missing_import_inside_a_crop_is_not_an_unknown_crop(add):
    add("made_up", {"data.py": "import no_such_package\n"})
    with pytest.raises(ModuleNotFoundError, match="no_such_package"):
        crop_module("made-up")
    with pytest.raises(ValueError, match="unknown crop: 'pepper'"):
        crop_module("pepper")


@pytest.mark.parametrize("files, slug, words", [
    ({"crop.yml": None}, None, "missing"),
    ({}, "red-fig", "slug 'red-fig' does not match"),
    ({"crop.yml": "- a\n"}, None, "mapping"),
    ({"crop.yml": "slug: [\n"}, None, "YAML"),
    ({"crop.yml": "slug: made-up\n"}, None, "order"),
])
def test_a_broken_folder_is_an_error_that_names_the_file(add, files, slug, words):
    folder = add("made_up", files, slug=slug)
    with pytest.raises(ValueError, match=words) as error:
        crops.folders()
    assert str(folder / "crop.yml") in str(error.value)


def test_a_folder_left_behind_by_git_is_not_a_crop(add, tmp_path):
    (tmp_path / "gone" / "__pycache__").mkdir(parents=True)
    assert list(crops.folders()) == list(load_crops()) and "gone" not in crops.folders()


def test_a_text_defined_twice_names_both_files(add):
    folder = add("made_up", {"en.yml": 'event:\n  processing_import_suspension: "Again"\n'})
    with pytest.raises(ValueError, match="event.processing_import_suspension") as error:
        i18n.strings("en")
    assert str(folder / "en.yml") in str(error.value) and str(crops.folders()["wheat"] / "en.yml") in str(error.value)


def test_a_table_without_a_column_names_the_file(add):
    folder = add("made_up", {"roles.csv": "role,rank\nproducer,1\n"})
    with pytest.raises(ValueError, match="year, share") as error:
        crops.table("roles")
    assert str(folder / "roles.csv") in str(error.value)


def test_a_crop_without_a_table_has_an_empty_one():
    assert crops.table("events", "hazelnut").empty and events_for("hazelnut") == []
    assert set(crops.table("roles")["crop"]) == set(crops.folders())
    assert set(crops.table("production", "wheat")["crop"]) == {"wheat"}


def test_trade_codes_stay_text(add):
    assert crops.fetch_specs()["hazelnut"].comtrade == ("080221", "080222")
    folder = add("made_up", {"crop.yml": SETTINGS.format(slug="made-up", order=10)
                               + "fetch:\n  trade: {codes: [0804, 1509]}\n"})
    with pytest.raises(ValueError, match="quote") as error:
        crops.fetch_specs()
    assert str(folder / "crop.yml") in str(error.value)


def test_every_crop_says_what_to_fetch():
    for slug, spec in crops.fetch_specs().items():
        assert spec.slug == slug and spec.comtrade and all(re.fullmatch(r"\d{4,6}", c) for c in spec.comtrade)
        assert re.fullmatch(r"\d{4}-\d{2}", spec.trade_start) and set(spec.flows.split(",")) <= {"M", "X"}
        assert all(series.source and series.id for series in spec.world.values())
    assert {i for spec in crops.fetch_specs().values() for i in spec.faostat} >= {
        "Wheat", "Sunflower seed", "Olives", "Olive oil", "Sunflower-seed oil, crude"}


@pytest.mark.parametrize("lang", i18n.LANGS)
def test_a_crop_s_texts_are_its_own(lang):
    for slug, folder in crops.folders().items():
        out = {}
        i18n._flatten(i18n.yaml.safe_load((folder / f"{lang}.yml").read_text(encoding="utf-8")), "", out, slug)
        assert [k for k in out if slug not in k.split(".") and not k.startswith(SHARED_FAMILIES)] == []


def test_facts_have_plain_types():
    roles = crops.table("roles")
    assert pd.api.types.is_integer_dtype(roles["rank"]) and pd.api.types.is_integer_dtype(roles["headline"])


def test_price_sources_in_a_crops_settings(add):
    add("made_up", {"crop.yml": SETTINGS.format(slug="made-up", order=10) + """fetch:
  izmir: {fig: [INCIR, INCIR SIYAH]}
  farm: {fig: İncir (Yaş)}
  world:
    port: {source: ec_cereal, id: "FR|Rouen|Feed barley|Rendu Port - Delivered", currency: EUR}
    imf: {source: imf, id: PCOTTIND, per_kg: 45.359237}
"""})
    spec = crops.fetch_specs()["made-up"]
    assert spec.izmir == {"fig": ["INCIR", "INCIR SIYAH"]} and spec.farm == {"fig": "İncir (Yaş)"}
    assert spec.world["port"] == crops.WorldSeries("ec_cereal", "FR|Rouen|Feed barley|Rendu Port - Delivered", "EUR")
    assert (spec.world["imf"].currency, spec.world["imf"].unit, spec.world["imf"].per_kg) == ("USD", "kg", 45.359237)


def test_a_mistyped_world_series_names_the_file(add):
    folder = add("made_up", {"crop.yml": SETTINGS.format(slug="made-up", order=10)
                             + "fetch:\n  world: {port: {source: fpma, uuid: x}}\n"})
    with pytest.raises(ValueError, match="port") as error:
        crops.fetch_specs()
    assert str(folder / "crop.yml") in str(error.value)
