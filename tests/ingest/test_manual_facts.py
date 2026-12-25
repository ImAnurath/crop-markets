"""The hand-checked facts: every row has a source, readable dates, and one headline role per crop."""

import pandas as pd
import pytest

from hazelnut.crops import table as read
from hazelnut.site import i18n
from hazelnut.site.config import load_crops


@pytest.mark.parametrize("name", ["roles", "production", "events"])
def test_every_row_names_a_source(name):
    df = read(name)
    assert len(df) and df["source_url"].str.startswith("https://").all()


def test_event_dates_are_real_and_in_order():
    df = read("events")
    start, end = pd.to_datetime(df["start"], format="%Y-%m-%d"), pd.to_datetime(df["end"], format="%Y-%m-%d")
    assert start.notna().all() and (end.isna() | (end > start)).all()
    assert all(i18n.has(f"event.{key}") for key in df["event_key"])


def test_each_crop_has_one_headline_role():
    df = read("roles")
    assert all(i18n.has(f"catalogue.role.{role}") for role in df["role"]) and set(df["crop"]) == set(load_crops())
    assert df.groupby("crop")["headline"].sum().eq(1).all()
    assert df["rank"].ge(1).all() and df["share"].between(0, 1).all() and df["year"].ge(2020).all()


def test_recent_production_is_one_row_per_year():
    df = read("production")
    assert not df.duplicated(["crop", "year"]).any() and (df["production_t"] > 0).all()
    assert set(df["stage"]) <= {"final", "estimate"}
