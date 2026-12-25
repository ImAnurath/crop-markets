"""Wholesale fruit and vegetable prices of the İzmir market halls (İzmir Büyükşehir Belediyesi, CC BY 4.0).

Each market day lists a lowest and a highest price per kind and unit. 2006 to 2025 are published as
one file a year; other days come from the daily service, which has lira of today for every year.
"""

import csv
import datetime as dt
import difflib
import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from hazelnut.ingest.http import send, send_json

DAY_URL = "https://openapi.izmir.bel.tr/api/ibb/halfiyatlari/sebzemeyve/{}"
FILES_URL = "https://acikveri.bizizmir.com/api/3/action/package_show?id=sebze-ve-meyve-hal-fiyatlari"
AT_ONCE = 2
PAUSE = 0.5         # seconds each of the two waits after a reply
WAITS = (10, 30, 60)
RECENT = dt.timedelta(days=21)  # the weekly run asks for these days again

KEYS = ["date", "product", "name", "unit"]
MARKET_COLUMNS = ["date", "name", "unit", "low", "high"]
MIN_DAYS = 5
MAX_JUMP = 5        # a midpoint this many times off the month's usual one is a typing error
OLD_LIRA_FROM = 1000  # before 2005 nothing cost this much per kg in new lira, and nothing this little in old
ASCII = str.maketrans("ÇĞİÖŞÜçğıöşü", "CGIOSUcgiosu")


def market_name(name: str) -> str:
    """One spelling per kind: the files changed between BIBER and BİBER, and in their spaces."""
    text = " ".join(name.translate(ASCII).upper().split())
    return re.sub(r"\s*\(\s*(.*?)\s*\)", r" (\1)", text)


def _market(rows: list[tuple]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=MARKET_COLUMNS)
    df["name"], df["unit"] = df["name"].map(market_name), df["unit"].str.strip().str.upper()
    for column in ("low", "high"):
        df[column] = pd.to_numeric(df[column].astype(str).str.replace(",", "."), errors="coerce").astype(float)
    return df.dropna(subset=["low", "high"]).reset_index(drop=True)


def parse_day(payload: dict | None) -> pd.DataFrame:
    """One reply of the daily service; empty on a day without a market."""
    payload = payload or {}
    day = str(payload.get("BultenTarihi"))[:10]
    return _market([(day, p["MalAdi"], p["Birim"], p["AsgariUcret"], p["AzamiUcret"])
                    for p in payload.get("HalFiyatListesi") or []])


def parse_year(content: bytes) -> pd.DataFrame:
    """One yearly file: a plain table, or (2025) a printed report with two prices side by side."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1254")
    lines = list(csv.reader(io.StringIO(text), delimiter=";"))
    if lines and lines[0][:3] == ["TARIH", "MAL_TURU", "MAL_ADI"]:
        return _market([(c[0], *c[2:6]) for c in lines[1:] if len(c) >= 6])

    rows, day = [], None
    for line in lines:
        cells = [c.strip() for c in line if c.strip()]
        if cells and cells[0].startswith("Bülten Tarihi"):
            day = dt.datetime.strptime(cells[-1], "%d.%m.%Y").date().isoformat()
        elif day and len(cells) in (6, 12) and cells[0].isdigit():
            for number in range(0, len(cells), 6):  # number, name, unit, lowest, highest, average
                rows.append((day, *cells[number + 1:number + 5]))
    if not rows:
        raise ValueError("izmir: a yearly file has a layout this code does not know")
    return _market(rows)


def year_files(session) -> dict[int, str]:
    """Year to file address, from the open data site's own list."""
    reply = send_json(lambda: session.get(FILES_URL, timeout=60), WAITS)
    return {int(r["name"][:4]): r["url"] for r in reply["result"]["resources"]
            if r["format"] == "CSV" and r["name"][:4].isdigit()}


def _saved(path: Path | None, fetch) -> bytes:
    """The raw copy at `path`, fetched first if there is none."""
    if path and path.exists():
        return path.read_bytes()
    content = fetch()
    time.sleep(PAUSE)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(content)
        tmp.replace(path)
    return content


def fetch_days(days: list[dt.date], session, raw: Path | None = None, today: dt.date | None = None) -> pd.DataFrame:
    """The market's prices on these days. With `raw`, days older than three weeks are saved there and
    not asked again, so an interrupted load goes on where it stopped."""
    recent = (today or dt.date.today()) - RECENT

    def one(day: dt.date) -> pd.DataFrame:
        content = _saved(raw / f"{day}.json" if raw and day < recent else None,
                         lambda: send(lambda: session.get(DAY_URL.format(day), timeout=60), WAITS).content)
        return parse_day(json.loads(content) if content.strip() else None)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        frames = [f for f in pool.map(one, days) if len(f)]
    return pd.concat(frames, ignore_index=True) if frames else _market([])


def fetch_year(year: int, files: dict[int, str], session, raw: Path, today: dt.date | None = None) -> pd.DataFrame:
    """A whole year: its file, or every day but Sundays (the halls are closed) where there is none.
    The running year is always asked day by day: its file, once there is one, may stop halfway."""
    today = today or dt.date.today()
    if year in files and year < today.year:
        return parse_year(_saved(raw / f"{year}.csv",
                                 lambda: send(lambda: session.get(files[year], timeout=120), WAITS).content))
    last = min(today, dt.date(year, 12, 31))
    days = [d.date() for d in pd.date_range(dt.date(year, 1, 1), last) if d.weekday() != 6]
    return fetch_days(days, session, raw, today)


def pick(market: pd.DataFrame, products: dict[str, list[str]]) -> pd.DataFrame:
    """The rows of a crop's products, as stored. A kind listed twice on a day is averaged."""
    product = {market_name(name): key for key, names in products.items() for name in names}
    rows = market[market["name"].isin(product)]
    rows = rows.assign(product=rows["name"].map(product))
    return rows.groupby(KEYS, as_index=False)[["low", "high"]].mean().round(4)


def check_names(products: dict[str, list[str]], seen) -> None:
    """Every name asked for has been on the market at least once."""
    seen = sorted(set(seen))
    for product, names in products.items():
        for name in names:
            if market_name(name) not in seen:
                close = difflib.get_close_matches(market_name(name), seen, n=3) or seen[:3]
                raise ValueError(f"izmir: {product}: no price was ever listed for {name!r}; "
                                 f"closest names: {', '.join(close) or 'none'}")


def gone_names(market: pd.DataFrame, stored: pd.DataFrame, products: dict[str, list[str]],
               start: dt.date) -> list[str]:
    """Names that may have been renamed: not on the market since `start`, but there in the three weeks
    before and in the same weeks a year earlier, while other names of the crop are still listed. A kind
    whose season ends as usual was not there a year earlier either."""
    now = set(market["name"])

    def listed(name: str, first: dt.date) -> bool:
        days = stored.loc[stored["name"] == name, "date"]
        return days.between(first.isoformat(), (first + RECENT).isoformat(), inclusive="left").any()

    out = []
    for names in products.values():
        ours = {market_name(name) for name in names}
        for name in sorted(ours - now):
            others = sorted(n for n in now if n.split()[0] == name.split()[0])
            if others and listed(name, start - RECENT) and listed(name, start - dt.timedelta(days=364)):
                unused = [n for n in others if n not in ours]
                out.append(f"{name} is no longer listed; renamed? Names not in use: {', '.join(unused) or 'none'}")
    return out


def monthly(rows: pd.DataFrame) -> pd.DataFrame:
    """Mean of the days' midpoints, TL per kg (new lira). Every day counts once, however many kinds
    were on sale. Pieces, bunches and boxes are left out, as are months with under five market days."""
    if rows.empty:
        return pd.DataFrame(columns=["month", "product", "try_kg", "days"])
    kg = rows[(rows["unit"] == "KG") & (rows["low"] > 0) & (rows["high"] >= rows["low"])]
    price = (kg["low"] + kg["high"]) / 2
    price = price.mask((kg["date"] < "2005") & (price >= OLD_LIRA_FROM), price / 1_000_000)
    kg = kg.assign(month=kg["date"].str[:7], try_kg=price)
    usual = kg.groupby(["product", "name", "month"])["try_kg"].transform("median")
    kg = kg[(kg["try_kg"] / usual).between(1 / MAX_JUMP, MAX_JUMP)]
    days = kg.groupby(["month", "product", "date"], as_index=False)["try_kg"].mean()
    out = days.groupby(["month", "product"], as_index=False).agg(try_kg=("try_kg", "mean"), days=("date", "size"))
    return out[out["days"] >= MIN_DAYS].round({"try_kg": 4}).reset_index(drop=True)
