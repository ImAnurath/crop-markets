"""Fetch recent data for the crops and merge it into the history store (data/store).

Usage:
    python scripts/fetch_crops.py                            # every source, every crop
    python scripts/fetch_crops.py tobb --crop wheat          # one source, one crop
    python scripts/fetch_crops.py --since 2005-01-01         # first load
"""

import argparse
import datetime as dt
import sys

import requests

from hazelnut.ingest import comtrade, store, tobb, world
from hazelnut.ingest.specs import SPECS, CropSpec

SESSION = requests.Session()
SESSION.headers["User-Agent"] = "hazelnut-market-data/0.1 (research project)"


def report(source: str, crop: str, result: store.UpsertResult) -> None:
    print(f"{source}/{crop}: {len(result.added)} months added, {len(result.replaced)} replaced")
    if result.kept:
        print(f"warning: {source}/{crop}: fewer rows than stored, kept the old copy of "
              + ", ".join(result.kept))


def fetch_tobb(crop: CropSpec, since: dt.date | None) -> None:
    if not crop.tobb:
        return
    start = since or dt.date(dt.date.today().year - 1, 1, 1)
    fresh = tobb.fetch(crop, start, SESSION)
    if fresh.empty:
        raise RuntimeError("no rows came back")
    report("tobb", crop.slug, store.upsert("tobb", crop.slug, fresh, tobb.KEYS))


def fetch_comtrade(crop: CropSpec, since: dt.date | None) -> None:
    """Saved after every month, so an interrupted first load resumes where it stopped."""
    start = since.strftime("%Y-%m") if since else crop.trade_start
    stored = store.read("comtrade", crop.slug)
    total = store.UpsertResult()
    for month in comtrade.months_to_fetch(stored, start, dt.date.today()):
        fresh = comtrade.fetch_month(crop.comtrade, crop.flows, month, SESSION)
        got = store.upsert("comtrade", crop.slug, fresh, comtrade.KEYS)
        total.added += got.added
        total.replaced += got.replaced
        total.kept += got.kept
    names = comtrade.fetch_partners(SESSION)
    names.to_csv(store.STORE / "comtrade" / "partners.csv", index=False, lineterminator="\n")
    report("comtrade", crop.slug, total)


def fetch_world(crop: CropSpec, since: dt.date | None) -> None:
    if crop.slug == "hazelnut":
        return
    fresh = world.fetch_world(crop.slug, crop.fpma, SESSION)
    report("world", crop.slug, store.upsert("world", crop.slug, fresh, world.KEYS))


def fetch_weather(crop: CropSpec, since: dt.date | None) -> None:
    if not crop.weather:
        return
    # Rain counts from October, so the first harvest year needs the autumn before it.
    year = since.year if since else dt.date.today().year - 1
    fresh = world.fetch_weather(crop.weather, year, SESSION)
    report("weather", crop.slug, store.upsert("weather", crop.slug, fresh, world.WEATHER_KEYS))


SOURCES = {"tobb": fetch_tobb, "comtrade": fetch_comtrade, "world": fetch_world, "weather": fetch_weather}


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
