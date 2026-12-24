"""The catalogue files are built only from each crop's published site data."""

import json

import numpy as np
import pandas as pd
import pytest

from hazelnut.site import catalogue as cat
from hazelnut.site.config import SITE_DIR, load_crops

CROPS = load_crops()
PUBLISHED = SITE_DIR / "data"
MONTHS = pd.period_range("2005-01", "2026-11", freq="M").astype(str)
FX = pd.DataFrame({"month": MONTHS, "usd_try": 40.0, "eur_try": 50.0, "eur_usd": 1.25})
ROLES = pd.DataFrame([
    ("wheat", "producer", 10, 2024, 0.02, "https://example.org/a", 0),
    ("wheat", "flour_exporter", 1, 2024, 0.2, "https://example.org/b", 1),
], columns=["crop", "role", "rank", "year", "share", "source_url", "headline"])


def prices(first="2019-01", last="2026-10", unpriced=()):
    """TL prices 10, 11, 12, ... with nothing in the ``unpriced`` months."""
    months = pd.period_range(first, last, freq="M").astype(str)
    df = pd.DataFrame({"month": months, "try_kg": 10.0 + np.arange(len(months))})
    df.loc[df["month"].isin(unpriced), "try_kg"] = np.nan
    return df.assign(usd_kg=df["try_kg"] / 40, eur_kg=df["try_kg"] / 50)


def publish(data_dir, slug="wheat", **tables):
    (data_dir / slug).mkdir(parents=True, exist_ok=True)
    for name, df in tables.items():
        df.to_csv(data_dir / slug / f"{name}.csv", index=False)


def build(data_dir, fx=FX, roles=ROLES):
    """{slug: entry} of a build, which must always be valid JSON."""
    out = cat.build_catalogue(CROPS, data_dir, fx, roles)
    json.dumps(out, allow_nan=False)
    return {c["slug"]: c for c in out["crops"]}


def test_hazelnut_price_matches_its_stats_file():
    stats = json.loads((PUBLISHED / "hazelnut" / "stats.json").read_text(encoding="utf-8"))
    crop = build(PUBLISHED)["hazelnut"]
    assert crop["as_of"] == stats["as_of"]
    assert crop["price"]["usd"] == stats["usd_kg"] and crop["price"]["try"] == stats["try_kg"]
    assert crop["price"]["eur"] == pytest.approx(stats["usd_kg"] / 1.25)
    assert crop["group"] == "nuts" and crop["role"] is None


def test_hazelnut_production_is_the_national_estimate(tmp_path):
    publish(tmp_path, "hazelnut", prices_monthly=prices().drop(columns="eur_kg"),
            crop_by_year=pd.DataFrame({"year": [2024, 2025, 2026], "giresun_estimate_t": [1.0, 2.0, 3.0],
                                       "national_estimate_t": [700.0, 450.0, np.nan]}))
    assert build(tmp_path)["hazelnut"]["production"] == {"t": 450.0, "year": 2025, "estimate": True}


def test_a_new_crop_has_every_field(tmp_path):
    publish(tmp_path, prices_monthly=prices(),
            exports_top=pd.DataFrame({"partner": ["Other", "Iraq", "Syria"], "share": [0.5, 0.3, 0.2]}),
            production_by_year=pd.DataFrame({"year": [2024, 2025], "production_t": [20.0, 18.0], "estimate": [False, True]}))
    crop = build(tmp_path)["wheat"]
    assert set(crop) == {"slug", "group", "as_of", "price", "change_1y", "spark", "role", "top_buyer", "production"}
    assert crop["as_of"] == "2026-10"
    assert crop["price"] == {"try": 103.0, "usd": 103 / 40, "eur": 103 / 50}
    assert crop["change_1y"] == pytest.approx(dict.fromkeys(("try", "usd", "eur"), 103 / 91 - 1))
    assert crop["role"] == {"key": "flour_exporter", "rank": 1, "year": 2024}
    assert crop["top_buyer"] == {"partner": "Iraq", "share": 0.3}
    assert crop["production"] == {"t": 18.0, "year": 2025, "estimate": True}


@pytest.mark.parametrize("estimate, expected", [([True, False], False), ([False, True], True)])
def test_production_estimate_is_the_newest_known_years(tmp_path, estimate, expected):
    publish(tmp_path, prices_monthly=prices(), production_by_year=pd.DataFrame(
        {"year": [2024, 2025, 2026], "production_t": [20.0, 18.0, np.nan], "estimate": [*estimate, True]}))
    assert build(tmp_path)["wheat"]["production"] == {"t": 18.0, "year": 2025, "estimate": expected}


def test_price_is_the_last_month_with_both_currencies(tmp_path):
    df = prices()
    df.loc[df["month"] == "2026-10", "usd_kg"] = np.nan
    publish(tmp_path, prices_monthly=df)
    crop = build(tmp_path)["wheat"]
    assert crop["as_of"] == "2026-09" and crop["price"]["try"] == 102.0


def test_change_is_null_without_a_price_a_year_ago(tmp_path):
    publish(tmp_path, prices_monthly=prices(unpriced=["2025-10"]))
    publish(tmp_path, "sunflower", prices_monthly=prices(first="2026-01"))
    crops = build(tmp_path)
    assert crops["wheat"]["change_1y"] == {"try": None, "usd": None, "eur": None}
    assert crops["sunflower"]["change_1y"] == {"try": None, "usd": None, "eur": None}


def test_spark_is_sixty_calendar_months_with_gaps(tmp_path):
    df = prices(unpriced=["2026-05"])
    publish(tmp_path, prices_monthly=df[df["month"] != "2026-04"])  # an empty month and a missing row
    spark = build(tmp_path)["wheat"]["spark"]
    assert spark["months"] == list(pd.period_range("2021-11", "2026-10", freq="M").astype(str))
    for cur in ("try", "usd", "eur"):
        assert len(spark[cur]) == 60
        assert [m for m, v in zip(spark["months"], spark[cur]) if v is None] == ["2026-04", "2026-05"]


def test_json_has_no_nan(tmp_path):
    # Only prices, no rate for the last months, no share, no production figure.
    publish(tmp_path, "hazelnut", prices_monthly=prices().drop(columns="eur_kg"),
            exports_top=pd.DataFrame({"partner": ["Italy"], "share": [np.nan]}),
            crop_by_year=pd.DataFrame({"year": [2026], "national_estimate_t": [np.nan]}))
    publish(tmp_path, prices_monthly=prices())
    crops = build(tmp_path, fx=FX[FX["month"] < "2026-10"], roles=ROLES.iloc[:0])  # build() dumps strictly
    assert crops["hazelnut"]["price"]["eur"] is None and crops["hazelnut"]["change_1y"]["eur"] is None
    assert crops["hazelnut"]["top_buyer"] == {"partner": "Italy", "share": None}
    assert crops["hazelnut"]["production"] is None
    for key in ("role", "top_buyer", "production"):
        assert crops["wheat"][key] is None


def test_no_roles_or_rates_at_all_is_no_crash(tmp_path):
    publish(tmp_path, "hazelnut", prices_monthly=prices().drop(columns="eur_kg"))
    crop = build(tmp_path, fx=None, roles=None)["hazelnut"]
    assert crop["price"]["eur"] is None and crop["price"]["usd"] == 103 / 40 and crop["role"] is None


def test_a_role_without_a_rank_is_null(tmp_path):
    publish(tmp_path, prices_monthly=prices())
    assert build(tmp_path, roles=ROLES.assign(rank=np.nan))["wheat"]["role"] is None


def test_crops_without_prices_are_left_out(tmp_path):
    publish(tmp_path, prices_monthly=prices())
    publish(tmp_path, "sunflower", prices_monthly=prices().assign(try_kg=np.nan))
    (tmp_path / "olive-oil").mkdir()
    (tmp_path / "olive-oil" / "prices_monthly.csv").write_text("")
    assert list(build(tmp_path)) == ["wheat"]
    assert set(cat.catalogue_prices(CROPS, tmp_path, FX)["crop"]) == {"wheat"}


def test_prices_table_keeps_gaps_and_derives_hazelnut_euros(tmp_path):
    publish(tmp_path, "hazelnut", prices_monthly=prices("2026-08").drop(columns="eur_kg"))
    publish(tmp_path, prices_monthly=prices("2026-08", unpriced=["2026-09"]))
    out = cat.catalogue_prices(CROPS, tmp_path, FX)
    assert list(out.columns) == ["month", "crop", "try_kg", "usd_kg", "eur_kg"]
    assert out["crop"].tolist() == ["hazelnut"] * 3 + ["wheat"] * 3
    assert out["eur_kg"].iloc[:3].tolist() == pytest.approx([10 / 50, 11 / 50, 12 / 50])
    assert out.iloc[4][["try_kg", "usd_kg", "eur_kg"]].isna().all()


def test_prices_table_is_empty_when_nothing_is_published(tmp_path):
    out = cat.catalogue_prices(CROPS, tmp_path, FX)
    assert out.empty and list(out.columns) == ["month", "crop", "try_kg", "usd_kg", "eur_kg"]
    assert build(tmp_path) == {}


def test_write_catalogue_uses_unix_line_endings(tmp_path):
    publish(tmp_path, prices_monthly=prices("2026-08", unpriced=["2026-09"]))
    cat.write_catalogue(CROPS, tmp_path, FX, ROLES)
    text = (tmp_path / "catalogue_prices.csv").read_bytes()
    assert b"\r" not in text and b"\n2026-09,wheat,,,\n" in text
    raw = (tmp_path / "catalogue.json").read_bytes()
    assert b"\r" not in raw
    assert json.loads(raw) == cat.build_catalogue(CROPS, tmp_path, FX, ROLES)
