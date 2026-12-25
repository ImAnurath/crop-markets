"""Build the downloadable Excel workbooks from the site data, in every language.

Usage:
    python scripts/build_workbook.py                          # every crop with pages, every language
    python scripts/build_workbook.py --crop wheat --lang tr   # one crop, one language
Writes site/downloads/<slug>-market-data.xlsx (English) and
site/downloads/<slug>-market-data-<lang>.xlsx (each other language) from site/data/<slug>/.
"""

import argparse
import sys
from pathlib import Path

from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR, live_crops, load_crops
from hazelnut.site.workbook import build_workbook, workbook_filename


def _build_here(crop, data: Path, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    return build_workbook(data / crop.slug, out / workbook_filename(crop.slug), crop)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--crop", default=None, help="only this crop (default: every crop with pages)")
    p.add_argument("--data", type=Path, default=SITE_DIR / "data", help="folder holding <slug>/")
    p.add_argument("--out", type=Path, default=SITE_DIR / "downloads")
    p.add_argument("--lang", action="append", choices=i18n.LANGS,
                   help="build only this language (repeatable); default: all")
    args = p.parse_args(argv)

    if args.crop and args.crop not in load_crops():
        print(f"unknown crop: {args.crop}")
        return 1
    crops = [load_crops()[args.crop]] if args.crop else list(live_crops().values())
    active = i18n.LANG
    try:
        for i18n.LANG in [code for code in i18n.LANGS if code in (args.lang or i18n.LANGS)]:
            for crop in crops:
                print(f"wrote {_build_here(crop, args.data, args.out)}", flush=True)
    finally:
        i18n.LANG = active
    return 0


if __name__ == "__main__":
    sys.exit(main())
