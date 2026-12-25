"""Put a TÜİK farm price download into the store (data/store/farm).

Usage:
    python scripts/import_farm_prices.py <file.csv>                    # every crop with a TÜİK name
    python scripts/import_farm_prices.py <file.csv> --crop pistachio

The file is a CSV download made in a browser at https://biruni.tuik.gov.tr/medas/?kn=92&locale=tr
(monthly prices, Turkey, 2005 onwards). TÜİK refuses scripts, so the weekly job never runs this.
"""

import argparse
import sys
from pathlib import Path

from hazelnut.ingest import farm, store
from hazelnut.ingest.specs import SPECS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    parser.add_argument("--crop", choices=[slug for slug, crop in SPECS.items() if crop.farm])
    args = parser.parse_args(argv)
    rows = farm.parse(args.file.read_text(encoding="utf-8-sig"))
    for slug in [args.crop] if args.crop else [slug for slug, crop in SPECS.items() if crop.farm]:
        fresh = farm.pick(rows, SPECS[slug].farm)
        result = store.upsert("farm", slug, fresh, farm.KEYS, by=["product"])
        print(f"farm/{slug}: {len(result.added)} months added, {len(result.replaced)} replaced, "
              f"{fresh['date'].min()} to {fresh['date'].max()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
