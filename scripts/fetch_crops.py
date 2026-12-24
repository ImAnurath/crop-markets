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

from hazelnut.ingest import store, tobb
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


SOURCES = {"tobb": fetch_tobb}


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
