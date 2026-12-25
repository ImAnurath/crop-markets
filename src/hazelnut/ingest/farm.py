"""Monthly farm prices from TÜİK, read from a file someone downloaded in a browser.

TÜİK's data site refuses scripts, so nothing here fetches. Take the table "Bitkisel Ürün Fiyatları"
at https://biruni.tuik.gov.tr/medas/?kn=92&locale=tr (all months, Turkey, CSV) and run
scripts/import_farm_prices.py on it.
"""

import difflib
import re

import pandas as pd

KEYS = ["date", "product"]
TITLE = "Bitkisel Ürün Fiyatları (Tl)"
ITEM = re.compile(r"[\d.]+ \((?P<name>.*)\) - (?P<unit>.+)")  # 01.24.24.00.01. (Kiraz) - Kilogram


def parse(text: str) -> pd.DataFrame:
    """`date, name, try_kg` for every crop in the file; months without a price are absent."""
    if TITLE not in text:
        raise ValueError(f"not a TÜİK farm price download in lira: no {TITLE!r} in it")
    lines = [line.split("|") for line in text.lstrip("\ufeff").splitlines()]
    region = next(("".join(cells[1:]) for cells in lines if cells[0] == "Satırlar"), "")
    if region != "Türkiye-TR":
        raise ValueError(f"farm: expected prices for the whole of Turkey, the file is for {region or 'no named area'}")
    rows, name = [], None
    for cells in lines:
        if len(cells) < 15 or not cells[2].isdigit():
            continue
        if cells[1]:
            item = ITEM.fullmatch(cells[1].strip())
            if not item or item["unit"] != "Kilogram":
                raise ValueError(f"farm: expected a price per kilogram, got {cells[1]!r}")
            name = item["name"]
        if int(cells[2]) < 2005:
            raise ValueError("farm: the file has years before 2005 (old lira); download 2005 onwards")
        rows += [(f"{cells[2]}-{month:02d}", name, float(price))
                 for month, price in enumerate(cells[3:15], 1) if price]
    return pd.DataFrame(rows, columns=["date", "name", "try_kg"])


def pick(rows: pd.DataFrame, products: dict[str, str]) -> pd.DataFrame:
    """The rows of a crop's products, as stored. `products` maps our name to TÜİK's."""
    known = rows["name"].unique().tolist()
    for product, name in products.items():
        if name not in known:
            close = difflib.get_close_matches(name, known, n=3, cutoff=0.4)
            raise ValueError(f"farm: {product}: {name!r} is not in the file; closest: {', '.join(close) or 'none'}")
    frames = [rows[rows["name"] == name].assign(product=product) for product, name in products.items()]
    return pd.concat(frames)[["date", "product", "try_kg"]].sort_values(KEYS, ignore_index=True)
