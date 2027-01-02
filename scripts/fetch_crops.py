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
from collections.abc import Callable

import pandas as pd
import requests

from hazelnut.crops import CropSpec, fetch_specs
from hazelnut.ingest import comtrade, izmir, store, tobb, world, worldbank

SHOWN = 12  # kept months listed in one warning
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "hazelnut-market-data/0.1 (research project)"
IZMIR_RAW = store.REPO_ROOT / "data" / "raw" / "izmir"
DONE: dict[str, object] = {}  # what the crops of one run share: a result, or the error it ended in
IZMIR_DAYS: dict[dt.date, pd.DataFrame] = {}  # the market days this run has asked for


def once(key: str, get: Callable):
    """`get()` the first time in a run. A failure is raised again at once for the next crops: a dead
    server takes minutes to give up on."""
    if key not in DONE:
        try:
            DONE[key] = get()
        except Exception as exc:
            DONE[key] = exc
    if isinstance(DONE[key], Exception):
        raise DONE[key]
    return DONE[key]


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
    if crop.detail == "totals" or not crop.comtrade:
        return  # for totals see fetch_trade_totals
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
    today = dt.date.today()
    stored = {crop.slug: store.read("comtrade", crop.slug) for crop in crops}
    todo = {crop.slug: comtrade.months_to_fetch(stored[crop.slug], since.strftime("%Y-%m") if since else crop.trade_start,
                                                today, comtrade.empty_months(crop.slug, store.STORE))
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
        # not on the first load: one empty reply could be a slip, so it takes a second one
        if own.empty and len(stored[crop.slug]) and month < comtrade.first_refetched(today):
            comtrade.save_empty_months(crop.slug, {month}, store.STORE)
        got = store.upsert("comtrade", crop.slug, comtrade.fill_world_weights(own, SESSION), comtrade.KEYS,
                           by=["flow", "hs_code"], asked=(month, month))
        for name in ("added", "replaced", "kept"):
            getattr(results[crop.slug], name).extend(getattr(got, name))

    def save_years(crop: CropSpec) -> None:
        have = set(store.read("trade_yearly", crop.slug).get("date", []))
        first = since.year if since else int(crop.trade_start[:4])
        for year in map(str, range(first, today.year)):
            if year == str(today.year - 1) and not december_out:
                continue  # the UN has no full year yet
            if since or year not in have:
                store.upsert("trade_yearly", crop.slug, comtrade.fetch_yearly(crop.comtrade, crop.flows, year, SESSION),
                             comtrade.KEYS, by=["flow", "hs_code"], asked=(year, year))

    for month in sorted(set().union(*todo.values()), reverse=True):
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
    december_out = any((store.read("comtrade", crop.slug).get("date", pd.Series(dtype=str)) >= f"{today.year - 1}-12").any()
                       for crop in crops)
    for crop in crops:
        report("comtrade", crop.slug, results[crop.slug])
        if f"comtrade/{crop.slug}" not in failed:
            attempt(crop, lambda: save_years(crop))
    return list(failed)


def fetch_world(crop: CropSpec, since: dt.date | None) -> None:
    """Each source on its own, so one that is down does not stop the crop's other series."""
    if not crop.world:
        return
    frames, failed = [], []
    for source in dict.fromkeys(series.source for series in crop.world.values()):
        try:
            frames.append(world.fetch_series({n: s for n, s in crop.world.items() if s.source == source}, SESSION,
                                             lambda: once("worldbank", lambda: worldbank.download(SESSION))))
        except Exception as exc:
            failed.append(f"{source}: {type(exc).__name__}: {exc}")
    if frames:
        report("world", crop.slug, store.upsert(
            "world", crop.slug, pd.concat(frames, ignore_index=True), world.KEYS, by=["series"],
            asked=(f"{dt.date.today().year - 1}-01", _this_month())))
    if failed:
        raise RuntimeError("; ".join(failed))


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


def _izmir_market(get: Callable[[], pd.DataFrame]) -> pd.DataFrame:
    """`get()`, unless the market's site already failed in this run."""
    if "izmir" in DONE:
        raise DONE["izmir"]
    try:
        return get()
    except Exception as exc:
        DONE["izmir"] = exc
        raise


def _izmir_since(start: dt.date, today: dt.date) -> pd.DataFrame:
    """The whole market from `start`; only days no crop of this run has asked for are fetched."""
    days = [d.date() for d in pd.date_range(start, today)]
    if missing := [d for d in days if d not in IZMIR_DAYS]:
        fresh = _izmir_market(lambda: izmir.fetch_days(missing, SESSION))
        IZMIR_DAYS.update({d: fresh[fresh["date"] == d.isoformat()] for d in missing})
    return pd.concat([IZMIR_DAYS[d] for d in days], ignore_index=True)


def fetch_izmir(crop: CropSpec, since: dt.date | None) -> None:
    """The last three weeks (more after a pause), or with `since` the whole history, saved after every year."""
    if not crop.izmir:
        return
    today = dt.date.today()
    stored = store.read("izmir", crop.slug)
    seen = set(stored["name"]) if len(stored) else set()
    if since:
        files, total = _izmir_market(lambda: izmir.year_files(SESSION)), store.UpsertResult()
        try:
            for year in range(since.year, today.year + 1):
                market = _izmir_market(lambda year=year: izmir.fetch_year(year, files, SESSION, IZMIR_RAW))
                seen |= set(market["name"])
                got = _izmir_upsert(crop, market, max(since, dt.date(year, 1, 1)), min(today, dt.date(year, 12, 31)))
                total.added += got.added
                total.replaced += got.replaced
                total.kept += got.kept
        finally:
            report("izmir", crop.slug, total)
    elif stored.empty:
        raise RuntimeError("nothing stored yet; load the history first with --since 2005-01-01")
    else:
        start, cut = izmir.weekly_start(stored, today)
        if cut:
            print(f"warning: izmir/{crop.slug}: stored prices end on {stored['date'].max()}, this run starts on "
                  f"{start}; fill the gap with --since")
        market = _izmir_since(start, today)
        if market.empty:
            raise RuntimeError("no rows came back")
        for line in izmir.gone_names(market, stored, crop.izmir, start):
            print(f"warning: izmir/{crop.slug}: {line}")
        report("izmir", crop.slug, _izmir_upsert(crop, market, start, today))
        seen |= set(market["name"])
    izmir.check_names(crop.izmir, seen)


# TÜİK farm prices are not here: its site refuses scripts. See scripts/import_farm_prices.py.
SOURCES = {"tobb": fetch_tobb, "comtrade": fetch_comtrade, "world": fetch_world, "weather": fetch_weather,
           "izmir": fetch_izmir}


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
        totals = [specs[slug] for slug in ([args.crop] if args.crop else specs) if specs[slug].detail == "totals" and specs[slug].comtrade]
        if source == "comtrade" and totals:
            failed += fetch_trade_totals(totals, args.since)
    if failed:
        print("failed sources:", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
