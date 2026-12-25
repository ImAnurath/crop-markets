"""Find the months that UN Comtrade's monthly figures count twice, and write the corrections.

Compares every stored year with the UN's own yearly total: one request per year, for the world
only. Replies are kept in --replies, so nothing is asked twice; delete a file to ask again. A year
without a yearly total gets no correction. Run by hand, for example after adding a crop.

Usage:
    python scripts/check_doubled_months.py --replies FOLDER [--write]
"""

import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd
import requests

from hazelnut.ingest import comtrade, store


def saved_reply(year: str, codes: list[str], folder: Path, session) -> list[dict]:
    """The year's records. A refusal raises, so a daily limit stops the run at once."""
    path = folder / f"{year}.json"
    if not path.exists():
        reply = session.get(comtrade.YEARLY_URL, timeout=60, params={
            "reporterCode": comtrade.TURKEY, "period": year, "cmdCode": ",".join(codes), "flowCode": "M,X",
            "partnerCode": comtrade.WORLD, "partner2Code": 0, "motCode": 0, "customsCode": "C00"})
        reply.raise_for_status()
        path.write_text(json.dumps(reply.json()), encoding="utf-8")
        time.sleep(6)  # faster than this was refused
    records = json.loads(path.read_text(encoding="utf-8")).get("data") or []
    if len(records) >= comtrade.ROW_CAP:
        raise RuntimeError(f"{year}: reply is at the {comtrade.ROW_CAP}-row cap")
    return records


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--replies", type=Path, required=True, help="folder for the UN's yearly replies")
    p.add_argument("--write", action="store_true", help=f"replace {comtrade.CORRECTIONS.name}")
    args = p.parse_args(argv)
    args.replies.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "crop-market-data/0.1 (research project)"

    stored = {folder.name: store.read("comtrade", folder.name)
              for folder in sorted((store.STORE / "comtrade").iterdir()) if folder.is_dir()}
    rows = pd.concat(stored.values())
    codes = sorted(set(rows["hs_code"]))
    yearly = pd.concat([comtrade.yearly_rows(saved_reply(year, codes, args.replies, session))
                        for year in sorted(set(rows["date"].str[:4]))])
    found = pd.concat([comtrade.find_doubled(df, yearly) for df in stored.values()])
    found = found.sort_values(["date", "flow", "hs_code"])
    print(found.to_string(index=False))
    if args.write:
        found.to_csv(comtrade.CORRECTIONS, index=False, lineterminator="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
