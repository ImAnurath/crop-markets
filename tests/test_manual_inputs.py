"""Checks on the hand-collected inputs under data/manual/ (sprint Wave 2)."""

import re
import subprocess

import pandas as pd

from hazelnut.forecast.dataset import MANUAL_DIR
from hazelnut.forecast.sprint import ROOT

ANNOUNCEMENTS = MANUAL_DIR / "crop_estimate_announcements.csv"
TMO = MANUAL_DIR / "tmo_purchase_price.csv"
PRECISIONS = {"day", "month", "unverified", "none"}
# Ministry first-published rows for selection years 2004-2014. The plan asked for 8; the scout
# found 2 (2011, 2014): the Ministry seems to have published its own estimate only from 2016, so
# the floor is what exists (ruling in the Wave 2 ledger). The other years use the exchange's
# record (national_crop_estimate.csv), known from visible_from + 1.
MIN_MINISTRY_ROWS = 2


def _lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").split("\n")


def _check_dates(df: pd.DataFrame) -> None:
    for _, row in df.iterrows():
        assert row["date_precision"] in PRECISIONS, row.to_dict()
        if row["date_precision"] == "day":
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["announced"]), row.to_dict()
            pd.Timestamp(row["announced"])
        elif row["date_precision"] == "month":
            assert re.fullmatch(r"\d{4}-\d{2}", row["announced"]), row.to_dict()
            pd.Period(row["announced"], "M")


def test_announcements_existing_rows_unchanged():
    old = subprocess.run(["git", "show", "d8750bc:data/manual/crop_estimate_announcements.csv"],
                         cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    old_lines = [line for line in _lines(old) if line]
    now = _lines(ANNOUNCEMENTS.read_bytes().decode("utf-8"))
    assert len(old_lines) == 19
    assert now[:19] == old_lines


def test_announcements_rows_are_sourced_and_dated():
    df = pd.read_csv(ANNOUNCEMENTS, dtype=str, keep_default_na=False)
    assert df["source_url"].str.startswith("http").all()
    _check_dates(df)


def test_ministry_rows_cover_most_selection_years():
    df = pd.read_csv(ANNOUNCEMENTS, dtype=str, keep_default_na=False)
    years = df["year"].astype(int)
    ministry = df[df["source"].str.contains("Ministry") & (df["scope"] == "national")
                  & years.between(2004, 2014)]
    assert len(ministry) >= MIN_MINISTRY_ROWS


def test_tmo_file_shape():
    df = pd.read_csv(TMO, dtype=str, keep_default_na=False)
    assert list(df.columns) == ["season", "announced", "date_precision", "price_try_per_kg",
                                "source_url", "note"]
    assert sorted(df["season"].astype(int)) == list(range(2004, 2027))
    assert df["source_url"].str.startswith("http").all()
    prices = pd.to_numeric(df["price_try_per_kg"].replace("", None))
    assert (prices.dropna() > 0).all()
    _check_dates(df)
