import pandas as pd
import pytest

from hazelnut.ingest.store import read, upsert


def rows(month, n, price=1.0):
    return pd.DataFrame({"date": [f"{month}-{d:02d}" for d in range(1, n + 1)], "ex": "A", "p": price})


def test_new_months_are_added_and_old_years_untouched(tmp_path):
    upsert("tobb", "wheat", rows("2024-05", 3), ["date", "ex"], tmp_path)
    before = (tmp_path / "tobb/wheat/2024.csv").read_bytes()
    r = upsert("tobb", "wheat", rows("2025-01", 2), ["date", "ex"], tmp_path)
    assert r.added == ["2025-01"] and r.kept == []
    assert (tmp_path / "tobb/wheat/2024.csv").read_bytes() == before
    assert len(read("tobb", "wheat", tmp_path)) == 5


def test_revised_month_replaces_the_stored_one(tmp_path):
    upsert("tobb", "wheat", rows("2025-01", 10, 1.0), ["date", "ex"], tmp_path)
    r = upsert("tobb", "wheat", rows("2025-01", 10, 2.0), ["date", "ex"], tmp_path)
    assert r.replaced == ["2025-01"] and set(read("tobb", "wheat", tmp_path)["p"]) == {2.0}


def test_month_with_over_10pct_fewer_rows_keeps_the_stored_copy(tmp_path):
    upsert("tobb", "wheat", rows("2025-01", 10, 1.0), ["date", "ex"], tmp_path)
    r = upsert("tobb", "wheat", rows("2025-01", 8, 2.0), ["date", "ex"], tmp_path)
    assert r.kept == ["2025-01"] and set(read("tobb", "wheat", tmp_path)["p"]) == {1.0}


def test_empty_reply_changes_nothing(tmp_path):
    upsert("tobb", "wheat", rows("2025-01", 10), ["date", "ex"], tmp_path)
    r = upsert("tobb", "wheat", rows("2025-01", 0), ["date", "ex"], tmp_path)
    assert (r.added, r.replaced, r.kept) == ([], [], []) and len(read("tobb", "wheat", tmp_path)) == 10


def test_files_are_sorted_with_unix_newlines(tmp_path):
    upsert("tobb", "wheat", rows("2025-01", 5).iloc[::-1], ["date", "ex"], tmp_path)
    raw = (tmp_path / "tobb/wheat/2025.csv").read_bytes()
    assert b"\r\n" not in raw and raw.index(b"2025-01-01") < raw.index(b"2025-01-05")


def test_duplicate_keys_in_the_reply_are_refused(tmp_path):
    twice = pd.concat([rows("2025-01", 2), rows("2025-01", 1)])
    with pytest.raises(ValueError, match="duplicate"):
        upsert("tobb", "wheat", twice, ["date", "ex"], tmp_path)
