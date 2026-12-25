"""TOBB (Turkish exchanges) daily prices: ask the public form, parse the HTML table."""

import datetime as dt
import re
import time
from pathlib import Path

import certifi
import pandas as pd
import requests

from hazelnut.ingest.http import send
from hazelnut.ingest.specs import CropSpec
from hazelnut.ingest.store import REPO_ROOT

URL = "https://borsa.tobb.org.tr/fiyat_sorgu2.php"
ALL_EXCHANGES = "0"
COLUMNS = ["date", "exchange", "price_min", "price_max", "price_avg", "quantity_kg", "trades", "value_try"]
KEYS = ["date", "product", "code", "exchange", "n"]
TO_ASCII = str.maketrans("ÇĞİÖŞÜ", "CGIOSU")


def tobb_ca_bundle() -> str:
    """CA bundle that also trusts the intermediate certificate TOBB's server forgets to send.

    Browsers fetch the missing intermediate on their own; Python does not, so plain
    requests fail with "unable to verify the first certificate". certs/sectigo_dv_r36.pem
    is that public intermediate, downloaded from Sectigo. Verification stays fully on.
    """
    bundle = REPO_ROOT / "data" / "raw" / ".tobb_ca_bundle.pem"
    bundle.parent.mkdir(parents=True, exist_ok=True)
    bundle.write_text(
        Path(certifi.where()).read_text(encoding="utf-8")
        + (REPO_ROOT / "certs" / "sectigo_dv_r36.pem").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    return str(bundle)


def tr_number(text: str) -> float | None:
    """'.' groups thousands and ',' marks decimals: '1.234,56' -> 1234.56"""
    text = text.strip().rstrip("*").strip()
    if not re.search(r"\d", text):
        return None
    return float(text.replace(".", "").replace(",", "."))


def exchange_name(title: str) -> str:
    """'BABAESKİ TİCARET BORSASI' -> 'BABAESKI'. TOBB mixes İ and I, so both become I."""
    return re.sub(r"\s+TICARET BORSASI.*$", "", title.strip().translate(TO_ASCII))


def parse_rows(html: str) -> pd.DataFrame:
    """One row per exchange and trading day."""
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)]
        if len(cells) < 8 or not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", cells[1]):
            continue
        day, month, year = cells[1].split(".")
        rows.append([f"{year}-{month}-{day}", exchange_name(cells[0]), *map(tr_number, cells[2:8])])
    return pd.DataFrame(rows, columns=COLUMNS)


def _spans(start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date]]:
    """The range cut at year ends, so no single reply gets huge."""
    return [(max(start, dt.date(y, 1, 1)), min(end, dt.date(y, 12, 31)))
            for y in range(start.year, end.year + 1)]


def fetch(spec: CropSpec, start: dt.date, session: requests.Session,
          today: dt.date | None = None) -> pd.DataFrame:
    """Every product of a crop from `start` until today, all exchanges."""
    ca, frames = tobb_ca_bundle(), []
    for product, (group, codes) in spec.tobb.items():
        for code in codes:
            for first, last in _spans(start, today or dt.date.today()):
                form = {
                    "gun1": f"{first.day:02d}", "ay1": f"{first.month:02d}", "yil1": str(first.year),
                    "gun2": f"{last.day:02d}", "ay2": f"{last.month:02d}", "yil2": str(last.year),
                    "borsa": ALL_EXCHANGES, "siralama1": "tarih", "siralama2": "borsa_adi",
                    "gonder": "Sorgula",
                }
                url = f"{URL}?ana_kod={group}&alt_kod={code}"
                reply = send(lambda: session.post(url, data=form, verify=ca, timeout=120),
                             waits=(5, 15, 45))
                frames.append(parse_rows(reply.text).assign(product=product, code=str(code)))
                time.sleep(0.5)
    df = pd.concat([f for f in frames if not f.empty] or frames[:1], ignore_index=True)
    df["n"] = df.groupby(["date", "product", "code", "exchange"]).cumcount() + 1
    return df
