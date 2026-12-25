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


KEYS = ["date", "ex"]
BY = ["code"]


def coded(month, **counts):
    return pd.concat([rows(month, n).assign(code=c) for c, n in counts.items()], ignore_index=True)


def test_a_code_that_vanishes_from_a_month_keeps_its_stored_rows(tmp_path):
    # TOBB is asked per code, so one empty reply hides behind the other codes' rows.
    upsert("tobb", "wheat", coded("2025-01", bread=28, durum=2), KEYS + BY, tmp_path, by=BY)
    fresh = coded("2025-01", bread=28).assign(p=2.0)
    r = upsert("tobb", "wheat", fresh, KEYS + BY, tmp_path, by=BY)
    stored = read("tobb", "wheat", tmp_path)
    assert r.kept == ["2025-01 durum"] and r.replaced == ["2025-01"]
    assert stored.groupby("code")["p"].agg(["size", "max"]).to_dict("index") == {
        "bread": {"size": 28, "max": 2.0}, "durum": {"size": 2, "max": 1.0}}


def test_one_corrected_row_less_in_a_small_code_is_accepted(tmp_path):
    upsert("tobb", "wheat", coded("2025-01", durum=4), KEYS + BY, tmp_path, by=BY)
    r = upsert("tobb", "wheat", coded("2025-01", durum=3), KEYS + BY, tmp_path, by=BY)
    assert r.kept == [] and len(read("tobb", "wheat", tmp_path)) == 3


@pytest.mark.parametrize("fresh", [rows("2025-02", 0), rows("2025-03", 5)])
def test_a_stored_month_that_was_asked_for_and_is_missing_is_reported(tmp_path, fresh):
    for month in ("2024-12", "2025-02"):
        upsert("tobb", "wheat", rows(month, 5), KEYS, tmp_path)
    r = upsert("tobb", "wheat", fresh, KEYS, tmp_path, asked=("2025-01", "2025-04"))
    assert r.kept == ["2025-02"]
    assert {"2024-12", "2025-02"} <= set(read("tobb", "wheat", tmp_path)["date"].str[:7])
