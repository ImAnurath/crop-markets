"""Print Turkey's world rank as a trader (UN Comtrade, by value) and producer (FAOSTAT, by weight).

The figures behind data/manual/turkey_roles.csv. Run by hand about once a year, then copy the
rows that changed. Countries that do not report to Comtrade are missing from its ranking:
Russia has not reported since 2022, which matters for sunflower oil and wheat exports.

Usage:
    python scripts/trade_ranks.py [YEAR ...]     # default: two years ago, when most countries have reported
"""

import datetime as dt
import sys
import time

import pandas as pd
import requests

from hazelnut.ingest.comtrade import ROW_CAP, TURKEY
from hazelnut.ingest.http import send_json
from hazelnut.ingest.store import REPO_ROOT

URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
TRADE_ROLES = [  # crop, role, flow, HS codes
    ("wheat", "flour_exporter", "X", ("1101",)),
    ("wheat", "wheat_importer", "M", ("1001",)),
    ("olive-oil", "olive_oil_exporter", "X", ("1509",)),
    ("sunflower", "oil_exporter", "X", ("151211", "151219")),
    ("sunflower", "oil_importer", "M", ("151211", "151219")),
]
FAO_TURKEY = 223
FAO_ITEMS = {"wheat": "Wheat", "olive-oil": "Olive oil", "sunflower": "Sunflower seed"}


def place(values: pd.Series, name) -> tuple[int, float]:
    """(rank, share of the total) of one entry; rank 1 is the largest."""
    return int((values > values[name]).sum()) + 1, float(values[name] / values.sum())


def is_total(row: dict) -> bool:
    return row["motCode"] == 0 and row["partner2Code"] == 0 and row["customsCode"] == "C00"


def by_reporter(rows: list[dict]) -> pd.Series:
    df = pd.DataFrame(rows, columns=["reporterCode", "primaryValue"])
    return df.groupby("reporterCode")["primaryValue"].sum()


def fetch(session, codes: tuple[str, ...], flow: str, year: int) -> list[dict]:
    rows = []
    for code in codes:  # one code per call keeps every reply under the row cap
        params = {"period": year, "cmdCode": code, "flowCode": flow, "partnerCode": 0, "partner2Code": 0,
                  "motCode": 0, "customsCode": "C00"}
        payload = send_json(lambda: session.get(URL, params=params, timeout=60), waits=(5, 10, 20, 40))
        data = payload.get("data") or []
        if len(data) >= ROW_CAP:
            raise RuntimeError(f"{year} {code} {flow}: reply is at the {ROW_CAP}-row cap")
        rows += [r for r in data if is_total(r)]
        time.sleep(1.5)
    return rows


def main(argv: list[str]) -> int:
    this_year = dt.date.today().year
    years = [int(a) for a in argv] or [this_year - 2]
    session = requests.Session()
    session.headers["User-Agent"] = "crop-market-data/0.1 (research project)"
    print("crop,role,year,rank,share,reporters")
    for crop, role, flow, codes in TRADE_ROLES:
        for year in years:
            values = by_reporter(fetch(session, codes, flow, year))
            if TURKEY in values:
                rank, share = place(values, TURKEY)
                print(f"{crop},{role},{year},{rank},{share:.4f},{len(values)}", flush=True)
    fao = pd.read_csv(REPO_ROOT / "data" / "interim" / "faostat_crops.csv")
    for crop, item in FAO_ITEMS.items():
        rows = fao[(fao["item"] == item) & (fao["element"] == "Production")].dropna(subset=["value"])
        year = rows.loc[rows["area_code"] == FAO_TURKEY, "year"].max()
        values = rows[rows["year"] == year].set_index("area_code")["value"]
        rank, share = place(values, FAO_TURKEY)
        print(f"{crop},producer,{year},{rank},{share:.4f},{len(values)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
