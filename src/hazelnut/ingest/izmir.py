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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from hazelnut.ingest.http import BrokenReply, send, send_json

DAY_URL = "https://openapi.izmir.bel.tr/api/ibb/halfiyatlari/sebzemeyve/{}"
FILES_URL = "https://acikveri.bizizmir.com/api/3/action/package_show?id=sebze-ve-meyve-hal-fiyatlari"
AT_ONCE = 2
PAUSE = 0.5         # seconds each of the two waits after a reply
WAITS = (10, 30, 60)
RECENT = dt.timedelta(days=21)  # the weekly run asks for these days again
MAX_BACK = dt.timedelta(days=120)  # and for no more than these, however long ago the last run was
YEAR = dt.timedelta(days=364)      # the same weekday a year earlier

KEYS = ["date", "product", "name", "unit"]
MARKET_COLUMNS = ["date", "name", "unit", "low", "high"]
FILE_COLUMNS = ["TARIH", "MAL_TURU", "MAL_ADI", "BIRIM", "ASGARI_UCRET", "AZAMI_UCRET"]
MIN_DAYS = 5
MAX_JUMP = 5        # a midpoint more than this many times off the market days around it is a typing error
AROUND = 5          # market days compared, the day itself in the middle
AROUND_SPAN = pd.Timedelta(days=60)  # further apart they say nothing about each other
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
    """One reply of the daily service; None (an empty reply) is a day without a market."""
    if payload is None:
        return _market([])
    if not payload.get("BultenTarihi"):
        raise BrokenReply("izmir: a reply without its date (BultenTarihi)")
    day = payload["BultenTarihi"][:10]
    return _market([(day, p["MalAdi"], p["Birim"], p["AsgariUcret"], p["AzamiUcret"])
                    for p in payload.get("HalFiyatListesi") or []])


def parse_year(content: bytes) -> pd.DataFrame:
    """One yearly file: a plain table, or (2025) a printed report with two prices side by side."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1254")
    lines = list(csv.reader(io.StringIO(text), delimiter=";"))
    if lines and lines[0][:6] == FILE_COLUMNS:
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
        raise BrokenReply("izmir: a yearly file has a layout this code does not know")
    return _market(rows)


def year_files(session) -> dict[int, str]:
    """Year to file address, from the open data site's own list."""
    reply = send_json(lambda: session.get(FILES_URL, timeout=60), WAITS)
    return {int(r["name"][:4]): r["url"] for r in reply["result"]["resources"]
            if r["format"] == "CSV" and r["name"][:4].isdigit()}


def _read_day(content: bytes) -> pd.DataFrame:
    try:
        return parse_day(json.loads(content) if content.strip() else None)
    except json.JSONDecodeError:
        raise BrokenReply("izmir: the daily service sent something else than prices") from None


def _saved(path: Path | None, url: str, session, read: Callable[[bytes], pd.DataFrame]) -> pd.DataFrame:
    """The prices in the raw copy at `path`, or at `url` if there is none. Only a reply that could be
    read is saved."""
    if path and path.exists():
        return read(path.read_bytes())
    content, rows = send(lambda: session.get(url, timeout=120), WAITS,
                         read=lambda reply: (reply.content, read(reply.content)))
    time.sleep(PAUSE)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(content)
        tmp.replace(path)
    return rows


def fetch_days(days: list[dt.date], session, raw: Path | None = None, today: dt.date | None = None) -> pd.DataFrame:
    """The market's prices on these days. With `raw`, days older than three weeks are saved there and
    not asked again, so an interrupted load goes on where it stopped."""
    recent = (today or dt.date.today()) - RECENT

    def one(day: dt.date) -> pd.DataFrame:
        return _saved(raw / f"{day}.json" if raw and day < recent else None, DAY_URL.format(day), session, _read_day)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        try:
            frames = [f for f in pool.map(one, days) if len(f)]
        except Exception:
            pool.shutdown(cancel_futures=True)  # a dead server is not asked for the other days
            raise
    return pd.concat(frames, ignore_index=True) if frames else _market([])


def fetch_year(year: int, files: dict[int, str], session, raw: Path, today: dt.date | None = None) -> pd.DataFrame:
    """A whole year: its file, or every day but Sundays (the halls are closed) where there is none.
    The running year is always asked day by day: its file, once there is one, may stop halfway."""
    today = today or dt.date.today()
    if year in files and year < today.year:
        return _saved(raw / f"{year}.csv", files[year], session, parse_year)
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
            if others and listed(name, start - RECENT) and listed(name, start - YEAR):
                unused = [n for n in others if n not in ours]
                out.append(f"{name} is no longer listed; renamed? Names not in use: {', '.join(unused) or 'none'}")
    return out


def weekly_start(stored: pd.DataFrame, today: dt.date) -> tuple[dt.date, bool]:
    """The first day a weekly run asks for, and whether days before it stay missing.

    Three weeks back, or the last stored day after a longer pause, but at most `MAX_BACK`. A pause
    counts only if the crop was on the market a year earlier: cherries end in summer every year."""
    recent, last = today - RECENT, dt.date.fromisoformat(stored["date"].max())
    first_seen = dt.date.fromisoformat(stored["date"].min())
    year_ago = stored["date"].between((last - YEAR).isoformat(), (recent - YEAR).isoformat(), inclusive="right")
    if last >= recent or not (year_ago.any() or first_seen > last - YEAR):
        return recent, False
    return max(last, today - MAX_BACK), last < today - MAX_BACK


def _typing_errors(kg: pd.DataFrame) -> pd.Series:
    """Days whose midpoint is far off the median of the market days around it, kind by kind. The first
    two and last two days of a kind, and days with long gaps around them, are not judged."""
    kg = kg.sort_values("date")
    kinds, day, side = [kg["product"], kg["name"]], pd.to_datetime(kg["date"]), AROUND // 2
    usual = kg["try_kg"].groupby(kinds).transform(lambda price: price.rolling(AROUND, center=True).median())
    span = day.groupby(kinds).shift(-side) - day.groupby(kinds).shift(side)
    ratio = (kg["try_kg"] / usual).where(span <= AROUND_SPAN)
    return ((ratio > MAX_JUMP) | (ratio < 1 / MAX_JUMP)).sort_index()


def monthly(rows: pd.DataFrame) -> pd.DataFrame:
    """Mean of the days' midpoints, TL per kg. Every day counts once, however many kinds were on sale.
    Pieces, bunches and boxes are left out, as are months with under five market days."""
    if rows.empty:
        return pd.DataFrame(columns=["month", "product", "try_kg", "days"])
    kg = rows[(rows["unit"] == "KG") & (rows["low"] > 0) & (rows["high"] >= rows["low"])].reset_index(drop=True)
    kg = kg.assign(month=kg["date"].str[:7], try_kg=(kg["low"] + kg["high"]) / 2)
    kg = kg[~_typing_errors(kg)]
    days = kg.groupby(["month", "product", "date"], as_index=False)["try_kg"].mean()
    out = days.groupby(["month", "product"], as_index=False).agg(try_kg=("try_kg", "mean"), days=("date", "size"))
    return out[out["days"] >= MIN_DAYS].round({"try_kg": 4}).reset_index(drop=True)
