"""The hand-checked facts: every row has a source, readable dates, and one headline role per crop."""

import pandas as pd
import pytest

from hazelnut.ingest.store import REPO_ROOT
from hazelnut.site import i18n
from hazelnut.site.config import load_crops

MANUAL = REPO_ROOT / "data" / "manual"
ROLES = {"producer", "flour_exporter", "oil_exporter", "oil_importer", "wheat_importer", "olive_oil_exporter"}


def read(name):
    return pd.read_csv(MANUAL / f"{name}.csv")


@pytest.mark.parametrize("name", ["turkey_roles", "recent_production", "policy_events"])
def test_every_row_names_a_known_crop_and_a_source(name):
    df = read(name)
    assert len(df) and df["source_url"].str.startswith("https://").all()
    assert set(df["crop"]) <= set(load_crops())


def test_event_dates_are_real_and_in_order():
    df = read("policy_events")
    start, end = pd.to_datetime(df["start"], format="%Y-%m-%d"), pd.to_datetime(df["end"], format="%Y-%m-%d")
    assert start.notna().all() and (end.isna() | (end > start)).all()
    assert all(i18n.has(f"event.{key}") for key in df["event_key"])


def test_each_crop_has_one_headline_role():
    df = read("turkey_roles")
    assert set(df["role"]) <= ROLES and set(df["crop"]) == set(load_crops())
    assert df.groupby("crop")["headline"].sum().eq(1).all()
    assert df["rank"].ge(1).all() and df["share"].between(0, 1).all() and df["year"].ge(2020).all()


def test_recent_production_is_one_row_per_year():
    df = read("recent_production")
    assert not df.duplicated(["crop", "year"]).any() and (df["production_t"] > 0).all()
    assert set(df["stage"]) <= {"final", "estimate"}
