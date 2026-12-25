"""World Bank monthly commodity prices (the "Pink Sheet", CC BY 4.0).

The file moves to a new address with each release, so the address is read from the page that lists it.
"""

import io
import re

import pandas as pd

from hazelnut.ingest.http import send

PAGE_URL = "https://www.worldbank.org/en/research/commodity-markets"
FILE_NAME = "CMO-Historical-Data-Monthly.xlsx"
SHEET = "Monthly Prices"
KG = {"($/kg)": 1, "($/mt)": 1000}
WAITS = (20, 40, 60)


def file_url(page: str) -> str:
    match = re.search(rf'https://[^"\s]+/{re.escape(FILE_NAME)}', page)
    if not match:
        raise RuntimeError(f"worldbank: {PAGE_URL} no longer links to {FILE_NAME}; look for its new place by hand")
    return match[0]


def parse(book: bytes, ids: list[str]) -> dict[str, pd.DataFrame]:
    """USD per kg by month for each column title in `ids`, e.g. "Cotton, A Index"."""
    sheet = pd.read_excel(io.BytesIO(book), sheet_name=SHEET, header=None)
    is_month = sheet[0].astype(str).str.fullmatch(r"\d{4}M\d{2}")
    top = sheet.loc[:is_month.idxmax() - 1]
    units = top.index[top.isin(list(KG)).any(axis=1)][-1]  # the titles are in the row above
    columns = {str(title).strip(): c for c, title in top.loc[units - 1].items() if pd.notna(title)}
    months, out = sheet.loc[is_month, 0].str.replace("M", "-"), {}
    for name in ids:
        if name not in columns:
            raise ValueError(f"worldbank: no series {name!r}; the file has {'; '.join(columns)}")
        unit = str(top.loc[units, columns[name]]).strip()
        if unit not in KG:
            raise ValueError(f"worldbank: {name!r} is quoted in {unit}, not per kg or tonne")
        value = pd.to_numeric(sheet.loc[is_month, columns[name]], errors="coerce") / KG[unit]
        out[name] = pd.DataFrame({"date": months, "value": value}).dropna().reset_index(drop=True)
    return out


def fetch(ids: list[str], session) -> dict[str, pd.DataFrame]:
    page = send(lambda: session.get(PAGE_URL, timeout=60), WAITS).text
    url = file_url(page)
    return parse(send(lambda: session.get(url, timeout=120), WAITS).content, ids)
