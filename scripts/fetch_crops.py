"""Fetch recent data for the crops and merge it into the history store (data/store).

Usage:
    python scripts/fetch_crops.py                            # every source, every crop
    python scripts/fetch_crops.py tobb --crop wheat          # one source, one crop
    python scripts/fetch_crops.py --since 2005-01-01         # first load
"""

import argparse
import datetime as dt
import sys

import pandas as pd
import requests

from hazelnut.crops import CropSpec, fetch_specs
from hazelnut.ingest import comtrade, store, tobb, world

SHOWN = 12  # kept months listed in one warning
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "hazelnut-market-data/0.1 (research project)"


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
    """Saved after every month, so an interrupted first load resumes where it stopped.
    Only the kept countries are stored; a reply whose countries do not add up is left out."""
    if crop.detail == "totals":
        return  # see fetch_trade_totals
    start = since.strftime("%Y-%m") if since else crop.trade_start
    stored = store.read("comtrade", crop.slug)
    total = store.UpsertResult()
    try:
        for month in comtrade.months_to_fetch(stored, start, dt.date.today()):
            fresh = comtrade.fetch_month(crop.comtrade, crop.flows, month, SESSION)
            whole = comtrade.complete(fresh)
            if len(whole) < len(fresh):
                print(f"warning: comtrade/{crop.slug}: {month}: a product's countries do not add up to the world, left out")
            fresh = comtrade.trim(whole, comtrade.kept_partners(crop.slug, store.STORE))
            got = store.upsert("comtrade", crop.slug, fresh, comtrade.KEYS, by=["flow", "hs_code"],
                               asked=(month, month))
            total.added += got.added
            total.replaced += got.replaced
            total.kept += got.kept
    finally:  # what was kept is worth knowing even when a later month fails
        report("comtrade", crop.slug, total)
    if not comtrade.save_partners(comtrade.fetch_partners(SESSION), store.STORE / "comtrade" / "partners.csv"):
        print("warning: comtrade: the partner list came back incomplete, kept the stored one")


def fetch_trade_totals(crops: list[CropSpec], since: dt.date | None) -> list[str]:
    """The world's months of every "totals" crop, all codes in one request a month, and each
    crop's years by country not stored yet. Returns what failed, as "comtrade/<crop>"."""
    todo = {crop.slug: comtrade.months_to_fetch(store.read("comtrade", crop.slug),
                                                since.strftime("%Y-%m") if since else crop.trade_start, dt.date.today())
            for crop in crops}
    results = {crop.slug: store.UpsertResult() for crop in crops}
    failed: dict[str, None] = {}

    def attempt(crop: CropSpec, step) -> None:
        try:
            step()
        except Exception as exc:  # the other crops go on
            print(f"comtrade/{crop.slug}: FAILED: {type(exc).__name__}: {exc}")
            failed[f"comtrade/{crop.slug}"] = None

    def save_month(crop: CropSpec, month: str, reply: pd.DataFrame) -> None:
        own = reply[reply["hs_code"].isin(crop.comtrade) & reply["flow"].isin(crop.flows.split(","))]
        got = store.upsert("comtrade", crop.slug, comtrade.fill_world_weights(own, SESSION), comtrade.KEYS,
                           by=["flow", "hs_code"], asked=(month, month))
        for name in ("added", "replaced", "kept"):
            getattr(results[crop.slug], name).extend(getattr(got, name))

    def save_years(crop: CropSpec) -> None:
        have = set(store.read("trade_yearly", crop.slug).get("date", []))
        first = since.year if since else int(crop.trade_start[:4])
        for year in map(str, range(first, dt.date.today().year)):
            if since or year not in have:
                store.upsert("trade_yearly", crop.slug, comtrade.fetch_yearly(crop.comtrade, crop.flows, year, SESSION),
                             comtrade.KEYS, by=["flow", "hs_code"], asked=(year, year))

    for month in sorted(set().union(*todo.values())):
        due = [crop for crop in crops if month in todo[crop.slug]]
        codes = tuple(sorted({code for crop in due for code in crop.comtrade}))
        try:
            reply = comtrade.fetch_totals(codes, month, SESSION)
        except Exception as exc:  # the UN refuses or is down: asking for more months would not help
            print(f"comtrade totals: FAILED at {month}: {type(exc).__name__}: {exc}")
            failed |= {f"comtrade/{crop.slug}": None for crop in due}
            break
        for crop in due:
            attempt(crop, lambda: save_month(crop, month, reply))
    for crop in crops:
        report("comtrade", crop.slug, results[crop.slug])
        if f"comtrade/{crop.slug}" not in failed:
            attempt(crop, lambda: save_years(crop))
    return list(failed)


def fetch_world(crop: CropSpec, since: dt.date | None) -> None:
    if not crop.world:
        return
    fresh = world.fetch_world(crop.slug, crop.fpma, SESSION)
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


SOURCES = {"tobb": fetch_tobb, "comtrade": fetch_comtrade, "world": fetch_world, "weather": fetch_weather}


def main(argv: list[str] | None = None) -> int:
    specs = fetch_specs()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sources", nargs="*", help=f"any of: {', '.join(SOURCES)} (default: all)")
    parser.add_argument("--crop", choices=list(specs))
    parser.add_argument("--since", type=dt.date.fromisoformat, metavar="YYYY-MM-DD")
    args = parser.parse_args(argv)
    unknown = [s for s in args.sources if s not in SOURCES]
    if unknown:
        parser.error(f"unknown source(s): {', '.join(unknown)}")

    failed = []
    for source in args.sources or list(SOURCES):
        for slug in [args.crop] if args.crop else list(specs):
            try:
                SOURCES[source](specs[slug], args.since)
            except Exception as exc:  # one broken source must not block the others
                print(f"{source}/{slug}: FAILED: {type(exc).__name__}: {exc}")
                failed.append(f"{source}/{slug}")
        totals = [specs[slug] for slug in ([args.crop] if args.crop else specs) if specs[slug].detail == "totals"]
        if source == "comtrade" and totals:
            failed += fetch_trade_totals(totals, args.since)
    if failed:
        print("failed sources:", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
