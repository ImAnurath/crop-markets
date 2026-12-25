"""Cut the stored monthly trade of a "countries" crop down to the kept countries (one-off).

Keeps the world and, for every flow and product code, the 25 countries with the largest total value
(corrected for doubled months), plus the ten largest by weight in the last 12 months, so that no page
loses a country it names. Crude and refined sunflower oil are shown as one product, so a country kept
for one of them is kept for both. The others are added up in the rows 9001 and 9002. The list goes to
data/store/comtrade/kept_partners.csv and stays fixed: a crop already on it keeps its countries.
The UN lets free tools republish at most 100,000 records.

Usage:
    python scripts/trim_trade.py [--root data/store]
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

from hazelnut.crops import fetch_specs
from hazelnut.ingest import comtrade, store
from hazelnut.site.crops import crop_module


def choose(rows: pd.DataFrame, products: dict[str, str]) -> pd.DataFrame:
    """The countries to keep, per flow and code, for a crop whose codes are shown as ``products``."""
    rows = rows[(rows["partner"] != comtrade.WORLD) & ~rows["partner"].isin(comtrade.OTHER_NAMES)]
    rows = rows.assign(product=rows["hs_code"].map(lambda code: products.get(code, code)))
    kept = comtrade.largest(rows, comtrade.KEPT)
    found = set()
    for (flow, _), months in rows.groupby(["flow", "product"]):
        codes = months["hs_code"].unique()
        recent = months[months["date"].isin(sorted(months["date"].unique())[-12:])]
        partners = set(recent.groupby("partner")["net_kg"].sum().nlargest(10).index)
        partners |= set(kept.loc[(kept["flow"] == flow) & kept["hs_code"].isin(codes), "partner"])
        found |= {(flow, code, partner) for code in codes for partner in partners}
    return pd.DataFrame(sorted(found), columns=["flow", "hs_code", "partner"])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--root", type=Path, default=store.STORE)
    root = p.parse_args(argv).root
    path = root / "comtrade" / "kept_partners.csv"
    kept = pd.read_csv(path, dtype=store.TEXT_COLUMNS) if path.exists() else pd.DataFrame(columns=["crop"])
    for slug in [s for s, spec in fetch_specs().items() if spec.detail == "countries"]:
        if slug not in set(kept["crop"]):
            history = comtrade.read_corrected(slug, root)
            products = getattr(getattr(crop_module(slug), "SPEC", None), "products", {})
            kept = pd.concat([kept, choose(history, products).assign(crop=slug)])[["crop", "flow", "hs_code", "partner"]]
            kept.to_csv(path, index=False, lineterminator="\n")
        rows = store.read("comtrade", slug, root)
        trimmed = comtrade.trim(rows, comtrade.kept_partners(slug, root))
        store.replace_all("comtrade", slug, trimmed, comtrade.KEYS, root)
        print(f"{slug}: {len(rows)} rows, now {len(trimmed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
