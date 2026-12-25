"""Fetch recent data for the crops and merge it into the history store (data/store).

Usage:
    python scripts/fetch_crops.py                            # every source, every crop
    python scripts/fetch_crops.py tobb --crop wheat          # one source, one crop
    python scripts/fetch_crops.py --since 2005-01-01         # first load
    python scripts/fetch_crops.py izmir --crop tomato --since 2005-01-01

An İzmir first load keeps its raw replies in data/raw/izmir: run it again to go on after a stop, and
the next crop needs no new downloads.
"""

import argparse
import datetime as dt
import sys

import pandas as pd
import requests

from hazelnut.ingest import comtrade, izmir, store, tobb, world
from hazelnut.ingest.specs import SPECS, CropSpec

SHOWN = 12  # kept months listed in one warning
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "hazelnut-market-data/0.1 (research project)"
IZMIR_RAW = store.REPO_ROOT / "data" / "raw" / "izmir"
IZMIR_RECENT: dict[dt.date, pd.DataFrame] = {}  # first day -> the whole market since, shared by the crops of one run


def report(source: str, crop: str, result: store.UpsertResult) -> None:
    print(f"{source}/{crop}: {len(result.added)} months added, {len(result.replaced)} replaced")
    if result.kept:
        more = f" and {len(result.kept) - SHOWN} more" if len(result.kept) > SHOWN else ""
        print(f"warning: {source}/{crop}: fewer rows than stored, kept the old copy of "
              + ", ".join(result.kept[:SHOWN]) + more)


def _this_month() -> str:
    return dt.date.today().strftime("%Y-%m")


def fetch_tobb(crop: CropSpec, since: dt.date | None) -> None:
    if not crop.tobb:
        return
    start = since or dt.date(dt.date.today().year - 1, 1, 1)
    fresh = tobb.fetch(crop, start, SESSION)
    if fresh.empty:
        raise RuntimeError("no rows came back")
    report("tobb", crop.slug, store.upsert(
        "tobb", crop.slug, fresh, tobb.KEYS, by=["product", "code"],
        asked=(start.strftime("%Y-%m"), _this_month())))


def fetch_comtrade(crop: CropSpec, since: dt.date | None) -> None:
    """Saved after every month, so an interrupted first load resumes where it stopped."""
    if not crop.comtrade:
        return
    start = since.strftime("%Y-%m") if since else crop.trade_start
    stored = store.read("comtrade", crop.slug)
    total = store.UpsertResult()
    try:
        for month in comtrade.months_to_fetch(stored, start, dt.date.today()):
            fresh = comtrade.fetch_month(crop.comtrade, crop.flows, month, SESSION)
            got = store.upsert("comtrade", crop.slug, fresh, comtrade.KEYS, by=["flow", "hs_code"],
                               asked=(month, month))
            total.added += got.added
            total.replaced += got.replaced
            total.kept += got.kept
    finally:  # what was kept is worth knowing even when a later month fails
        report("comtrade", crop.slug, total)
    if not comtrade.save_partners(comtrade.fetch_partners(SESSION), store.STORE / "comtrade" / "partners.csv"):
        print("warning: comtrade: the partner list came back incomplete, kept the stored one")


def fetch_world(crop: CropSpec, since: dt.date | None) -> None:
    if not (crop.fpma or crop.world or crop.slug == "olive-oil"):
        return
    fresh = world.fetch_world(crop.slug, crop.fpma, SESSION, crop.world)
    report("world", crop.slug, store.upsert(
        "world", crop.slug, fresh, world.KEYS, by=["series"],
        asked=(f"{dt.date.today().year - 1}-01", _this_month())))


def fetch_weather(crop: CropSpec, since: dt.date | None) -> None:
    if not crop.weather:
        return
    # Rain counts from October, so the first harvest year needs the autumn before it.
    year = since.year if since else dt.date.today().year - 1
    fresh = world.fetch_weather(crop.weather, year, SESSION)
    report("weather", crop.slug, store.upsert(
        "weather", crop.slug, fresh, world.WEATHER_KEYS, by=["location"], asked=(f"{year}-01", _this_month())))


def _izmir_upsert(crop: CropSpec, market: pd.DataFrame, start: dt.date, end: dt.date) -> store.UpsertResult:
    """Store the market days from `start` to `end`. The store replaces whole months, so stored days
    of the first month from before `start` are put back in."""
    fresh = izmir.pick(market[market["date"] >= start.isoformat()], crop.izmir)
    stored = store.read("izmir", crop.slug)
    if len(stored):
        earlier = stored["date"].between(f"{start:%Y-%m}", start.isoformat(), inclusive="left")
        fresh = pd.concat([stored[earlier], fresh], ignore_index=True)
    return store.upsert("izmir", crop.slug, fresh, izmir.KEYS, by=["product"],
                        asked=(f"{start:%Y-%m}", f"{end:%Y-%m}"))


def fetch_izmir(crop: CropSpec, since: dt.date | None) -> None:
    """The last three weeks, or with `since` the whole history, saved after every year."""
    if not crop.izmir:
        return
    today = dt.date.today()
    seen = set()
    if since:
        files, total = izmir.year_files(SESSION), store.UpsertResult()
        try:
            for year in range(since.year, today.year + 1):
                market = izmir.fetch_year(year, files, SESSION, IZMIR_RAW)
                seen |= set(market["name"])
                got = _izmir_upsert(crop, market, max(since, dt.date(year, 1, 1)), min(today, dt.date(year, 12, 31)))
                total.added += got.added
                total.replaced += got.replaced
                total.kept += got.kept
        finally:
            report("izmir", crop.slug, total)
    else:
        start = today - izmir.RECENT
        if start not in IZMIR_RECENT:
            days = [d.date() for d in pd.date_range(start, today)]
            IZMIR_RECENT[start] = izmir.fetch_days(days, SESSION)
        market = IZMIR_RECENT[start]
        if market.empty:
            raise RuntimeError("no rows came back")
        stored = store.read("izmir", crop.slug)
        for line in izmir.gone_names(market, stored, crop.izmir, start) if len(stored) else []:
            print(f"warning: izmir/{crop.slug}: {line}")
        report("izmir", crop.slug, _izmir_upsert(crop, market, start, today))
        seen = set(market["name"])
    stored = store.read("izmir", crop.slug)
    izmir.check_names(crop.izmir, seen | (set(stored["name"]) if len(stored) else set()))


# TÜİK farm prices are not here: its site refuses scripts. See scripts/import_farm_prices.py.
SOURCES = {"tobb": fetch_tobb, "comtrade": fetch_comtrade, "world": fetch_world, "weather": fetch_weather,
           "izmir": fetch_izmir}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", nargs="*", help=f"any of: {', '.join(SOURCES)} (default: all)")
    parser.add_argument("--crop", choices=list(SPECS))
    parser.add_argument("--since", type=dt.date.fromisoformat, metavar="YYYY-MM-DD")
    args = parser.parse_args(argv)
    unknown = [s for s in args.sources if s not in SOURCES]
    if unknown:
        parser.error(f"unknown source(s): {', '.join(unknown)}")

    failed = []
    for source in args.sources or list(SOURCES):
        for slug in [args.crop] if args.crop else list(SPECS):
            try:
                SOURCES[source](SPECS[slug], args.since)
            except Exception as exc:  # one broken source must not block the others
                print(f"{source}/{slug}: FAILED: {type(exc).__name__}: {exc}")
                failed.append(f"{source}/{slug}")
    if failed:
        print("failed sources:", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
