"""UN Comtrade monthly trade of Turkey, from the free preview API."""

import datetime as dt
import json
import time
from pathlib import Path

import pandas as pd

from hazelnut.ingest.http import send_json

URL = "https://comtradeapi.un.org/public/v1/preview/C/M/HS"
PARTNERS_URL = "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
TURKEY = 792
ROW_CAP = 500  # the preview API silently cuts replies here
COLUMNS = ["date", "flow", "hs_code", "partner", "net_kg", "usd"]
KEYS = ["date", "flow", "hs_code", "partner"]


def _get(session, url: str, params: dict | None = None) -> dict:
    payload = send_json(lambda: session.get(url, params=params, timeout=60), waits=(3, 6, 9, 30))
    time.sleep(1.2)
    return payload


def _rows(records: list[dict]) -> pd.DataFrame:
    """Only the totals: every transport mode, customs procedure and second partner together."""
    return pd.DataFrame([
        [f"{r['period'][:4]}-{r['period'][4:]}", r["flowCode"], r["cmdCode"], r["partnerCode"],
         r["netWgt"], r["primaryValue"]]
        for r in records
        if r["motCode"] == 0 and r["partner2Code"] == 0 and r["customsCode"] == "C00"
    ], columns=COLUMNS).astype({"net_kg": float, "usd": float})


def fetch_month(codes: tuple[str, ...], flows: str, period: str, session) -> pd.DataFrame:
    """One month (YYYY-MM) of trade. A reply at the row cap is split and asked again."""
    payload = _get(session, URL, {"reporterCode": TURKEY, "period": period.replace("-", ""),
                                  "cmdCode": ",".join(codes), "flowCode": flows})
    records = payload.get("data") or []
    if max(payload.get("count") or 0, len(records)) < ROW_CAP:
        return _rows(records)
    if len(codes) > 1:
        parts = [((code,), flows) for code in codes]
    elif "," in flows:
        parts = [(codes, flow) for flow in flows.split(",")]
    else:
        raise RuntimeError(f"{period} {codes[0]} {flows}: reply is at the {ROW_CAP}-row cap")
    return pd.concat([fetch_month(c, f, period, session) for c, f in parts], ignore_index=True)


def months_to_fetch(stored: pd.DataFrame, start: str, today: dt.date, refetch: int = 18) -> list[str]:
    """The last `refetch` months, because figures get revised, plus any month never stored."""
    months = list(pd.period_range(start, today.strftime("%Y-%m"), freq="M").astype(str))
    have = set(stored["date"]) if len(stored) else set()
    return [m for i, m in enumerate(months) if m not in have or i >= len(months) - refetch]


def import_raw(folder: Path) -> pd.DataFrame:
    """A folder of saved replies (YYYYMM.json) in the store's layout."""
    records = [r for path in sorted(folder.glob("[0-9]*.json"))
               for r in json.loads(path.read_text(encoding="utf-8")).get("data", [])]
    return _rows(records)


def fetch_partners(session) -> pd.DataFrame:
    """Partner code to name."""
    results = _get(session, PARTNERS_URL)["results"]
    return pd.DataFrame([(p["PartnerCode"], p["PartnerDesc"]) for p in results],
                        columns=["partner", "name"]).sort_values("partner")


def save_partners(names: pd.DataFrame, path: Path) -> bool:
    """Write the partner list, unless it is clearly incomplete: without code 0 (World) or a
    tenth shorter than the stored one, partners would be published as bare numbers."""
    stored = len(partner_names(path)) if path.exists() else 1
    if not (names["partner"].astype(str) == "0").any() or len(names) < 0.9 * stored:
        return False
    names.to_csv(path, index=False, lineterminator="\n")
    return True


def partner_names(path: Path) -> dict[int, str]:
    return dict(pd.read_csv(path, keep_default_na=False).itertuples(index=False))


def hazelnut_monthly(stored: pd.DataFrame, names: dict[int, str]) -> pd.DataFrame:
    """The hazelnut interim table, exactly as it was built from the raw replies."""
    df = stored[stored["flow"] == "X"]
    return pd.DataFrame({
        "month": df["date"], "hs_code": df["hs_code"],
        "product": df["hs_code"].replace({"080221": "in_shell", "080222": "shelled"}),
        "partner": [names.get(p, str(p)) for p in df["partner"]],
        "net_kg": df["net_kg"], "fob_usd": df["usd"],
    }).sort_values(["month", "hs_code", "partner"])
