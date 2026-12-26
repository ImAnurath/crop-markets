"""Build the public site's data tables for every crop (the weekly refresh runs this).

Writes <out>/<slug>/ (tables, stats.json, manifest.json, results/), then validates it.
results/ is scored from the crop's own committed backtest folder (its module's BACKTEST_DIR,
or --backtest); a crop without one gets no results tables.

No crop can stop another. Each is built and checked in a staging copy first: if a core output
cannot be built, validation finds problems or its code crashes, its last good files stay however
old they are, a warning is printed and the other crops are published. The slugs of such crops go
to GITHUB_OUTPUT as `held`, so the workflow can report them after the deploy. The exit code is 1
only for a crop that has no published files at all, because its pages could not be rendered.

Last it writes <out>/catalogue.json and catalogue_prices.csv (home and compare pages) from the
published files of every crop, also when only one crop was built.

Usage:
    python scripts/build_site_data.py [--crop wheat [--may-shrink event_effects event_paths]] [--interim data/interim] [--out site/data]
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from hazelnut import crops
from hazelnut.forecast.dataset import MANUAL_DIR
from hazelnut.ingest.store import STORE
from hazelnut.ingest.world import fx_monthly
from hazelnut.site.catalogue import write_catalogue
from hazelnut.site.config import REPO_ROOT, SITE_DIR, live_crops, load_crops
from hazelnut.site.crops import crop_module
from hazelnut.site.results import build_results
from hazelnut.site.site_data import SiteDataError, load_interim_tables, write_site_data
from hazelnut.site.validate import validate_site_data


def status(entry: dict) -> str:
    if entry.get("stale"):
        return "missing" if not entry.get("rows") and entry.get("as_of") is None else "stale"
    return "fresh"


def _write_summary(slug: str, rows: list[tuple[str, str, str]], problems: list[str], notes: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [f"### {slug}", "", "| output | status | as of |", "| --- | --- | --- |"]
    lines += [f"| {name} | {st} | {as_of} |" for name, st, as_of in rows]
    if notes:
        lines += ["", "#### Not refreshed", ""] + [f"- {n}" for n in notes]
    lines += ["", "#### Problems", ""]
    lines += [f"- {p}" for p in problems] or ["none"]
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def build_crop(crop, args, out_dir: Path) -> tuple[list[tuple[str, str, str]], list[str], list[str]]:
    """Build and check one crop in ``out_dir``: (summary rows, problems, notes)."""
    mod = crop_module(crop.slug)
    tables = load_interim_tables(crop, args.interim, args.manual, args.store)
    notes: list[str] = []
    try:
        manifest = write_site_data(crop, tables, out_dir, datetime.now(timezone.utc), notes=notes,
                                   may_shrink=args.may_shrink or ())
    except SiteDataError as exc:
        return [], [str(exc)], notes
    problems: list[str] = []
    backtest = args.backtest or getattr(mod, "BACKTEST_DIR", None)
    if backtest is None or not hasattr(mod, "BACKTEST_DIR"):
        print(f"results: {crop.slug} has no backtest folder, no results tables")
    else:
        try:
            build_results(backtest, out_dir / "results", getattr(mod, "CROP_CHECK_METHODS", None))
        except Exception as exc:
            problems.append(f"results build failed: {type(exc).__name__}: {exc}")
    rows = [(n, status(e), str(e.get("as_of") or "")) for n, e in manifest["outputs"].items()]
    return rows, problems + validate_site_data(crop, out_dir, args.today), notes


def publish_if_good(crop, args, out_dir: Path) -> tuple[list[tuple[str, str, str]], list[str], list[str]]:
    """Build a crop in a staging copy and publish it only if it passes; otherwise the published
    copy stays. Returns (summary rows, problems, notes)."""
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".site-data-", dir=args.out) as tmp:
        staged = Path(tmp) / crop.slug
        if out_dir.exists():
            shutil.copytree(out_dir, staged)
        try:
            rows, problems, notes = build_crop(crop, args, staged)
        except Exception as exc:  # one crop's crash must not stop the others
            rows, problems, notes = [], [f"build crashed: {type(exc).__name__}: {exc}"], []
        if not problems:
            shutil.copytree(staged, out_dir, dirs_exist_ok=True)
            return rows, [], notes
    for problem in problems:
        print(f"::warning::{crop.slug} keeps its last good data: {problem}")
    return rows, problems, notes


def _write_held(held: list[str]) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"held={','.join(held)}\n")


def build_catalogue_files(args) -> None:
    """The catalogue of every published crop; without rates or a role those fields are empty."""
    read = lambda path: pd.read_csv(path) if path.is_file() else None  # noqa: E731
    fx = read(args.interim / "fx_daily.csv")
    write_catalogue(live_crops(), args.out, None if fx is None else fx_monthly(fx),
                    crops.table("roles"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--crop", default=None, help="build only this crop (default: all)")
    p.add_argument("--interim", type=Path, default=REPO_ROOT / "data" / "interim")
    p.add_argument("--manual", type=Path, default=MANUAL_DIR)
    p.add_argument("--store", type=Path, default=STORE)
    p.add_argument("--out", type=Path, default=SITE_DIR / "data")
    p.add_argument("--backtest", type=Path, default=None,
                   help="backtest results folder (default: the crop module's BACKTEST_DIR)")
    p.add_argument("--today", type=date.fromisoformat, default=datetime.now(timezone.utc).date(),
                   help="override today's date (tests)")
    p.add_argument("--may-shrink", nargs="+", metavar="TABLE", default=None,
                   help="with --crop: these tables lost rows on purpose, so publish them (otherwise a table "
                        "that lost over a tenth of its rows keeps its last copy)")
    args = p.parse_args(argv)
    if args.may_shrink and not args.crop:
        p.error("--may-shrink needs --crop")

    known = load_crops()
    if args.crop and args.crop not in known:
        print(f"unknown crop: {args.crop}")
        return 1
    held, failed = [], False
    for crop in [known[args.crop]] if args.crop else known.values():
        print(f"== {crop.slug}")
        rows, problems, notes = publish_if_good(crop, args, args.out / crop.slug)
        for name, st, as_of in rows:
            print(f"{name}: {st}" + (f" (as of {as_of})" if as_of else ""))
        for note in notes:
            print(f"NOTE: {note}")
        for problem in problems:
            print(f"PROBLEM: {problem}")
        _write_summary(crop.slug, rows, problems, notes)
        if problems:
            held.append(crop.slug)
            failed |= not (args.out / crop.slug / "manifest.json").is_file()
    _write_held(held)
    args.out.mkdir(parents=True, exist_ok=True)
    build_catalogue_files(args)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
