import importlib.util
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from hazelnut.site.config import load_crops
from hazelnut.site.validate import validate_site_data

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build_site_data.py"


def published(tmp_path, slug, last, missing=(), mom=0.01):
    """A crop's site data with a price every month from 2005 except `missing`."""
    out = tmp_path / slug
    out.mkdir(parents=True)
    months = pd.period_range("2005-01", last, freq="M").astype(str)
    df = pd.DataFrame({"month": months, "try_kg": 10.0, "usd_kg": 1.0, "eur_kg": 0.9})
    df.loc[df["month"].isin(missing), ["try_kg", "usd_kg", "eur_kg"]] = float("nan")
    df.to_csv(out / "prices_monthly.csv", index=False)
    (out / "stats.json").write_text(json.dumps({"as_of": last, "usd_kg": 1.0, "usd_mom": mom, "try_mom": mom}))
    (out / "manifest.json").write_text(json.dumps(
        {"as_of": last, "outputs": {"prices_monthly": {}, "stats": {}}}))
    return out


def problems(tmp_path, slug, last="2020-12", today=date(2021, 1, 10), **kwargs):
    return validate_site_data(load_crops()[slug], published(tmp_path, slug, last, **kwargs), today)


@pytest.mark.parametrize("slug, month, allowed", [
    ("sunflower", "2020-06", True), ("sunflower", "2020-10", False), ("wheat", "2020-06", False)])
def test_missing_month_allowed_only_in_gap_months(tmp_path, slug, month, allowed):
    found = problems(tmp_path, slug, missing=[month])
    assert (found == []) if allowed else any(month in p for p in found)


@pytest.mark.parametrize("month, allowed", [("2014-06", True), ("2014-07", False)])
def test_olive_gap_before_2014_07_is_allowed(tmp_path, month, allowed):
    assert (problems(tmp_path, "olive-oil", missing=[month]) == []) == allowed


def test_a_negative_price_is_never_an_allowed_gap(tmp_path):
    out = published(tmp_path, "sunflower", "2020-12")
    df = pd.read_csv(out / "prices_monthly.csv")
    df.loc[df["month"] == "2020-06", "usd_kg"] = -1.0
    df.to_csv(out / "prices_monthly.csv", index=False)
    assert validate_site_data(load_crops()["sunflower"], out, date(2021, 1, 10))


def test_sunflower_in_july_with_last_price_in_march_passes(tmp_path):
    assert problems(tmp_path, "sunflower", last="2026-03", today=date(2026, 7, 6)) == []


def test_first_price_after_the_off_season_has_no_monthly_change(tmp_path):
    assert problems(tmp_path / "a", "sunflower", last="2020-08", today=date(2020, 9, 1), mom=None) == []
    assert problems(tmp_path / "b", "wheat", last="2020-08", today=date(2020, 9, 1), mom=None)


# --- the script: one crop's failure must not take the others down ---

@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("build_site_data", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return mod


def run(script, tmp_path, slug, today):
    empty = tmp_path / "empty"
    empty.mkdir(exist_ok=True)
    return script.main(["--crop", slug, "--interim", str(empty), "--manual", str(empty), "--store", str(empty),
                        "--out", str(tmp_path), "--today", today])


CROPS = ("hazelnut", "wheat", "olive-oil", "sunflower")


def held(tmp_path):
    return (tmp_path / "github_output").read_text(encoding="utf-8").splitlines()


@pytest.fixture
def github_output(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github_output"))


@pytest.mark.parametrize("last", ["2020-12", "2020-01"])  # recent, and past every crop's age limit
@pytest.mark.parametrize("slug", CROPS)
def test_a_failed_crop_keeps_its_files_and_does_not_stop_the_run(
        script, tmp_path, capsys, github_output, slug, last):
    out = published(tmp_path, slug, last)
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    assert run(script, tmp_path, slug, "2021-01-10") == 0
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before
    assert f"::warning::{slug}" in capsys.readouterr().out
    assert held(tmp_path) == [f"held={slug}"]


@pytest.mark.parametrize("bad", CROPS)
def test_the_other_crops_are_published_when_one_crashes(script, tmp_path, monkeypatch, github_output, bad):
    for slug in CROPS:
        published(tmp_path, slug, "2020-12")

    def build_crop(crop, args, out_dir):
        if crop.slug == bad:
            raise KeyError("a column the source renamed")
        (out_dir / "new.txt").write_text("new")
        return [], [], []

    monkeypatch.setattr(script, "build_crop", build_crop)
    assert script.main(["--out", str(tmp_path), "--today", "2021-01-10"]) == 0
    assert {s for s in CROPS if (tmp_path / s / "new.txt").exists()} == set(CROPS) - {bad}
    assert held(tmp_path) == [f"held={bad}"]


def test_no_crop_is_held_when_all_pass(script, tmp_path, monkeypatch, github_output):
    published(tmp_path, "wheat", "2020-12")
    monkeypatch.setattr(script, "build_crop", lambda crop, args, out_dir: ([], [], []))
    assert run(script, tmp_path, "wheat", "2021-01-10") == 0
    assert held(tmp_path) == ["held="]


def test_new_crop_that_was_never_published_exits_1(script, tmp_path):
    assert run(script, tmp_path, "wheat", "2021-01-10") == 1


# --- the catalogue of every crop is written after the crops ---

def catalogue_slugs(out):
    return [c["slug"] for c in json.loads((out / "catalogue.json").read_text(encoding="utf-8"))["crops"]]


def test_one_crop_build_writes_the_catalogue_of_every_published_crop(script, tmp_path):
    for slug in ("hazelnut", "wheat", "sunflower"):
        published(tmp_path, slug, "2020-12")
    assert run(script, tmp_path, "wheat", "2021-01-10") == 0
    assert catalogue_slugs(tmp_path) == ["hazelnut", "wheat", "sunflower"]
    prices = pd.read_csv(tmp_path / "catalogue_prices.csv")
    assert prices["crop"].unique().tolist() == ["hazelnut", "wheat", "sunflower"]


def test_the_catalogue_uses_the_exchange_rates_and_the_roles(script, tmp_path):
    out = published(tmp_path, "hazelnut", "2020-12")
    df = pd.read_csv(out / "prices_monthly.csv").drop(columns="eur_kg")
    df.to_csv(out / "prices_monthly.csv", index=False)
    published(tmp_path, "wheat", "2020-12")
    interim = tmp_path / "interim"
    interim.mkdir()
    pd.DataFrame({"date": ["2020-12-01", "2020-12-02"], "eur_try": 9.0, "eur_usd": [1.2, 1.3], "usd_try": 8.0}
                 ).to_csv(interim / "fx_daily.csv", index=False)
    script.main(["--crop", "wheat", "--interim", str(interim), "--store", str(interim), "--out", str(tmp_path),
                 "--today", "2021-01-10"])
    crops = json.loads((tmp_path / "catalogue.json").read_text(encoding="utf-8"))["crops"]
    assert crops[0]["price"]["eur"] == pytest.approx(1 / 1.25)
    assert crops[0]["role"]["key"] == "producer"


@pytest.mark.parametrize("factor", [1000.0, 0.001])
def test_a_price_far_from_the_last_one_is_a_problem(tmp_path, factor):
    # A month quoted per tonne that slipped through cleaning; the last price can be months old.
    out = published(tmp_path, "sunflower", "2020-08", missing=["2020-04", "2020-05", "2020-06", "2020-07"])
    df = pd.read_csv(out / "prices_monthly.csv")
    df.loc[df["month"] == "2020-08", ["try_kg", "usd_kg", "eur_kg"]] *= factor
    df.to_csv(out / "prices_monthly.csv", index=False)
    found = validate_site_data(load_crops()["sunflower"], out, date(2020, 9, 1))
    assert any("2020-08" in p and "times" in p for p in found)
