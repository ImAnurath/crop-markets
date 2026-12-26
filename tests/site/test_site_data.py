import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from hazelnut.crops.hazelnut.data import BUILDERS, CORE_OUTPUTS, crop_by_year, prices_monthly
from hazelnut.crops.olive_oil import data as olive_oil_data
from hazelnut.site.config import CropConfig, LocalCurrency
from hazelnut.site.site_data import (
    SiteDataError,
    load_interim_tables,
    price_range,
    stat_strip,
    write_site_data,
    lost_rows,
)

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
CROP = CropConfig(
    "hazelnut", "Hazelnut", "Turkey", (), (), (), ("usd",), LocalCurrency("TL", "try_kg")
)
STRIP = {"local": CROP.local_currency, "crop_col": "giresun_estimate_t"}


def test_failed_source_keeps_last_good_and_marks_stale(tiny_tables, tmp_path):
    fresh = write_site_data(CROP, tiny_tables, tmp_path, NOW)
    fresh_as_of = fresh["outputs"]["exports_top"]["as_of"]
    assert fresh_as_of == "2007-12"
    assert fresh["outputs"]["price_range"]["as_of"] == "2007-12"
    before = (tmp_path / "exports_top.csv").read_bytes()
    partial = {k: v for k, v in tiny_tables.items() if k != "comtrade"}
    manifest = write_site_data(CROP, partial, tmp_path, NOW)
    assert (tmp_path / "exports_top.csv").read_bytes() == before
    assert manifest["outputs"]["exports_top"]["stale"] is True
    assert manifest["outputs"]["exports_top"]["as_of"] == fresh_as_of
    assert manifest["outputs"]["prices_monthly"]["stale"] is False
    assert json.loads((tmp_path / "manifest.json").read_text()) == manifest
    assert manifest["built_at"].startswith("2026-11-17T12:00:00")
    assert manifest["as_of"] == "2007-12"
    assert set(BUILDERS) | {"price_range", "stats", "price_moves"} == set(manifest["outputs"])


def test_no_previous_file_records_empty_stale_entry(tiny_tables, tmp_path):
    partial = {k: v for k, v in tiny_tables.items() if k != "comtrade"}
    manifest = write_site_data(CROP, partial, tmp_path, NOW)
    assert manifest["outputs"]["exports_top"] == {"as_of": None, "rows": 0, "stale": True}
    assert not (tmp_path / "exports_top.csv").exists()


def test_core_failure_raises_and_writes_nothing(tiny_tables, tmp_path):
    write_site_data(CROP, tiny_tables, tmp_path, NOW)
    snap = {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()}
    bad = {k: v for k, v in tiny_tables.items() if k != "giresun_price"}
    with pytest.raises(SiteDataError):
        write_site_data(CROP, bad, tmp_path, NOW)
    assert {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()} == snap


def test_core_failure_on_fresh_dir_creates_nothing(tmp_path):
    out = tmp_path / "x"
    with pytest.raises(SiteDataError):
        write_site_data(CROP, {}, out, NOW)
    assert not out.exists()
    assert CORE_OUTPUTS == ("prices_monthly", "price_range", "stats")


def test_stats_skip_incomplete_latest_month(tiny_tables):
    prices = prices_monthly(tiny_tables)
    prices.loc[prices.index[-1], "usd_kg"] = float("nan")  # TRY still present
    stats = stat_strip(prices, crop_by_year(tiny_tables), **STRIP)
    assert stats["as_of"] == "2007-11"
    assert all(v == v for v in stats.values() if isinstance(v, float))
    json.dumps(stats, allow_nan=False)


def test_stats_without_crop_have_null_crop_keys(tiny_tables):
    stats = stat_strip(prices_monthly(tiny_tables), None, **STRIP)
    assert stats["crop_estimate_t"] is None and stats["crop_yoy"] is None
    assert stats["crop_year"] is None and stats["usd_kg"] > 0


def test_stats_crop_values(tiny_tables):
    stats = stat_strip(prices_monthly(tiny_tables), crop_by_year(tiny_tables), **STRIP)
    assert stats["crop_year"] == 2006 and stats["crop_estimate_t"] == 520000
    assert stats["crop_yoy"] == pytest.approx(520000 / 450000 - 1)


def test_price_range_is_ordered_and_positive(tiny_tables):
    pr = price_range(prices_monthly(tiny_tables), "try_kg")
    assert list(pr["horizon"]) == [1, 3, 6]
    cols = ["q05", "q10", "q50", "q90", "q95"]
    assert (pr[cols] > 0).all().all()
    assert (pr[cols].diff(axis=1).iloc[:, 1:] >= 0).all().all()
    for _, r in pr.iterrows():
        assert pd.Period(r["target_month"]) == pd.Period(r["from_month"]) + int(r["horizon"])


def test_price_range_uses_last_month_with_both_prices(tiny_tables):
    prices = prices_monthly(tiny_tables)
    prices.loc[prices.index[-1], "usd_kg"] = float("nan")
    assert price_range(prices, "try_kg")["from_month"].iloc[0] == "2007-11"


def test_load_interim_tables_skips_missing(tmp_path):
    assert load_interim_tables(CROP, tmp_path, tmp_path) == {}


def test_load_interim_tables_reads_and_skips_unreadable(tmp_path):
    (tmp_path / "ordu_daily.csv").write_text("date,price\n2020-01-01,5\n")
    (tmp_path / "cpi_monthly.csv").write_bytes(b"")  # empty -> unreadable
    t = load_interim_tables(CROP, tmp_path, tmp_path)
    assert set(t) == {"ordu_daily"}


def _drop_months(tables, key, months):
    t = dict(tables)
    df = t[key]
    if "year" not in df.columns:
        t[key] = df[~df["month"].isin(months)]
    else:
        stamp = df["year"].astype(str) + "-" + df["month"].map("{:02d}".format)
        t[key] = df[~stamp.isin(months)]
    return t


def test_noncore_row_drop_keeps_last_good_and_marks_stale(tiny_tables, tmp_path):
    first = write_site_data(CROP, tiny_tables, tmp_path, NOW)
    before = (tmp_path / "exports_monthly.csv").read_bytes()
    gone = [f"2006-{m:02d}" for m in range(1, 7)]  # 6 of 40 months: a 15% drop
    notes: list[str] = []
    manifest = write_site_data(CROP, _drop_months(tiny_tables, "comtrade", gone), tmp_path, NOW, notes=notes)
    assert (tmp_path / "exports_monthly.csv").read_bytes() == before
    entry = manifest["outputs"]["exports_monthly"]
    assert entry == {**first["outputs"]["exports_monthly"], "stale": True}
    assert manifest["outputs"]["prices_monthly"]["stale"] is False
    assert any(n.startswith("exports_monthly:") and "row count" in n for n in notes)


def test_a_named_table_may_shrink(tiny_tables, tmp_path):
    write_site_data(CROP, tiny_tables, tmp_path, NOW)
    gone = [f"2006-{m:02d}" for m in range(1, 7)]
    manifest = write_site_data(CROP, _drop_months(tiny_tables, "comtrade", gone), tmp_path, NOW,
                               may_shrink=["exports_monthly"])
    entry = manifest["outputs"]["exports_monthly"]
    assert entry["stale"] is False and entry["rows"] == len(pd.read_csv(tmp_path / "exports_monthly.csv"))


def test_small_row_drop_is_still_fresh(tiny_tables, tmp_path):
    write_site_data(CROP, tiny_tables, tmp_path, NOW)
    manifest = write_site_data(CROP, _drop_months(tiny_tables, "comtrade", ["2006-01"]), tmp_path, NOW)
    assert manifest["outputs"]["exports_monthly"]["stale"] is False


def test_core_row_drop_fails_and_writes_nothing(tiny_tables, tmp_path):
    write_site_data(CROP, tiny_tables, tmp_path, NOW)
    snap = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    gone = [f"2007-{m:02d}" for m in range(1, 13)]  # the last 12 of 40 months
    with pytest.raises(SiteDataError, match="row count"):
        write_site_data(CROP, _drop_months(tiny_tables, "giresun_price", gone), tmp_path, NOW)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == snap


def test_notes_name_missing_sources(tiny_tables, tmp_path):
    notes: list[str] = []
    write_site_data(CROP, {k: v for k, v in tiny_tables.items() if k != "weather"}, tmp_path, NOW,
                    notes=notes)
    assert notes == ["frost_by_year: KeyError: \"missing tables: ['weather']\""]


def test_crop_figures_come_from_the_kept_table_when_its_source_fails(tiny_tables, tmp_path):
    out = tmp_path / "hazelnut"
    write_site_data(CROP, tiny_tables, out, NOW)
    keys = ("crop_year", "crop_estimate_t", "crop_yoy")
    before = json.loads((out / "stats.json").read_text(encoding="utf-8"))
    lost = [k for k in BUILDERS["crop_by_year"][1] if k not in BUILDERS["prices_monthly"][1]]
    assert lost and before["crop_year"]
    write_site_data(CROP, {k: v for k, v in tiny_tables.items() if k not in lost}, out, NOW)
    after = json.loads((out / "stats.json").read_text(encoding="utf-8"))
    assert [after[k] for k in keys] == [before[k] for k in keys]


@pytest.mark.parametrize("rank_2024, change", [(4.0, None), (None, -0.2)])
def test_no_yearly_change_across_a_change_of_source(rank_2024, change):
    made = pd.DataFrame({"year": [2023, 2024, 2025], "production_t": [300.0, 400.0, 320.0],
                         "rank": [3.0, rank_2024, None]})
    stats = {"crop_year": 2025, "crop_yoy": -0.2}
    assert olive_oil_data.adjust_stats(stats, made)["crop_yoy"] == change


def _trade(months, countries):
    return pd.DataFrame([(m, p, 1.0) for m in months for p in ["World", *countries]], columns=["month", "partner", "net_kg"])


def test_fewer_countries_are_not_lost_data_but_fewer_months_are(tmp_path):
    months = pd.period_range("2020-01", periods=40, freq="M").astype(str)
    old = _trade(months, [f"P{i}" for i in range(50)])
    old.to_csv(tmp_path / "trade_monthly.csv", index=False)
    entry = {"rows": len(old)}
    assert lost_rows(tmp_path, "trade_monthly", entry, _trade(months, ["P1", "Other"])) is None
    assert "from 40 to 30" in lost_rows(tmp_path, "trade_monthly", entry, _trade(months[:30], ["P1", "Other"]))
    # Without the old file the plain row count decides; other tables always use it.
    assert lost_rows(tmp_path, "exports_monthly", entry, _trade(months, ["P1"])) is not None
    assert lost_rows(tmp_path, "prices", {"rows": 100}, pd.DataFrame({"month": range(80)})) is not None
