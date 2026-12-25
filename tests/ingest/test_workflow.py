"""The weekly job fetches, tests and commits what the crops need."""

from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def steps():
    job = yaml.safe_load((ROOT / ".github/workflows/refresh-site.yml").read_text(encoding="utf-8"))["jobs"]["build"]
    return {s["name"]: s.get("run", "") for s in job["steps"] if "name" in s}


def test_crop_data_is_fetched_and_a_failure_is_only_a_warning(steps):
    run = steps["Fetch crop data into the store"]
    assert "python scripts/fetch_crops.py" in run and "|| echo" in run and "::warning::" in run
    assert "exit 1" not in run


def test_store_is_fetched_before_the_tables_are_built(steps):
    names = list(steps)
    assert names.index("Fetch crop data into the store") < names.index("Build interim tables")


def test_trade_data_left_the_raw_folders(steps):
    assert "comtrade" not in steps["Fetch raw data"]


def test_refreshed_store_is_committed_with_the_site_data(steps):
    run = steps["Commit refreshed site data and live forecasts"]
    assert "git add -- site/data data/live data/store" in run
    assert "git diff --cached --quiet -- site/data data/live data/store" in run


def test_ingest_tests_run_in_the_job_and_every_named_test_file_exists(steps):
    run = steps["Site tests"]
    assert "tests/ingest" in run
    for word in run.split():
        if word.startswith("tests/") and "::" not in word:
            assert (ROOT / word).exists(), word


def test_tables_and_workbooks_are_built_for_every_crop(steps):
    assert "--crop" not in steps["Build site data (one gate per crop; writes the run summary)"]
    assert "--crop" not in steps["Build workbooks (English and Turkish)"]


def test_a_held_crop_is_reported_only_after_the_deploy():
    jobs = yaml.safe_load((ROOT / ".github/workflows/refresh-site.yml").read_text(encoding="utf-8"))["jobs"]
    build = next(s for s in jobs["build"]["steps"] if s.get("id") == "site-data")
    assert build["run"] == "python scripts/build_site_data.py"
    assert jobs["build"]["outputs"]["held"] == "${{ steps.site-data.outputs.held }}"
    assert jobs["deploy"]["needs"] == "build" and "held" not in str(jobs["deploy"])
    assert "deploy" in jobs["held-crops"]["needs"] and "exit 1" in jobs["held-crops"]["steps"][0]["run"]
