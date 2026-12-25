"""UN Comtrade monthly trade of Turkey, from the free preview API."""

import datetime as dt
import json
import time
from pathlib import Path

import pandas as pd

from hazelnut.ingest import store
from hazelnut.ingest.http import send_json

URL = "https://comtradeapi.un.org/public/v1/preview/C/M/HS"
YEARLY_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
PARTNERS_URL = "https://comtradeapi.un.org/files/v1/app/reference/partnerAreas.json"
TURKEY = 792
ROW_CAP = 500  # the preview API silently cuts replies here
COLUMNS = ["date", "flow", "hs_code", "partner", "net_kg", "usd"]
KEYS = ["date", "flow", "hs_code", "partner"]
CORRECTIONS = store.REPO_ROOT / "data" / "manual" / "trade_corrections.csv"
WORLD = 0  # the partner code of the total
FIT = 0.02  # how far from half a month the surplus may be, as a share of that month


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


def yearly_rows(records: list[dict]) -> pd.DataFrame:
    """A yearly reply in the store's layout; ``date`` is the year."""
    return _rows([r | {"period": str(r["period"]) + "00"} for r in records]).assign(
        date=lambda df: df["date"].str[:4])


def find_doubled(monthly: pd.DataFrame, yearly: pd.DataFrame) -> pd.DataFrame:
    """The months of one crop that the UN's monthly figures count twice.

    A month is doubled when the year's months add up to more than the UN's own yearly total and the
    surplus is half of that month. Two months that fit equally well prove nothing. A month without
    trade has no row, so a year is complete when the crop has any row in each of its 12 months.
    The kg columns show whether the weights were doubled too."""
    world = monthly[monthly["partner"] == WORLD].assign(year=lambda df: df["date"].str[:4])
    fetched = monthly["date"].drop_duplicates().str[:4].value_counts()
    totals = yearly[yearly["partner"] == WORLD].set_index(["date", "flow", "hs_code"])[["usd", "net_kg"]]
    found = []
    for key, months in world.groupby(["year", "flow", "hs_code"]):
        if fetched[key[0]] < 12 or key not in totals.index:
            continue
        year_usd, year_kg = totals.loc[key]
        surplus = months["usd"].sum() - year_usd
        miss = (surplus - months["usd"] / 2).abs() / months["usd"]
        if surplus <= 0 or not miss.min() <= FIT or (miss == miss.min()).sum() > 1:
            continue
        month = months.loc[miss.idxmin()]
        found.append([month["date"], *key[1:], 0.5, month["usd"], months["usd"].sum(), year_usd,
                      month["net_kg"], months["net_kg"].sum(), year_kg])
    return pd.DataFrame(found, columns=["date", "flow", "hs_code", "factor", "month_usd", "monthly_sum", "yearly_total",
                                        "month_kg", "monthly_sum_kg", "yearly_total_kg"])


def corrected(stored: pd.DataFrame, corrections: pd.DataFrame) -> pd.DataFrame:
    """The stored rows with value and weight of every partner corrected in the listed months."""
    if stored.empty:
        return stored
    keys = ["date", "flow", "hs_code"]
    factors = corrections.set_index(keys)["factor"]
    factor = factors.reindex(pd.MultiIndex.from_frame(stored[keys])).fillna(1.0).to_numpy()
    return stored.assign(net_kg=stored["net_kg"] * factor, usd=stored["usd"] * factor)


def corrections(path: Path = CORRECTIONS) -> pd.DataFrame:
    return pd.read_csv(path, dtype=store.TEXT_COLUMNS)


def read_corrected(slug: str, root: Path = store.STORE, fixes: pd.DataFrame | None = None) -> pd.DataFrame:
    """A crop's stored trade, corrected. Read trade with this one; the store itself keeps what the UN sent."""
    return corrected(store.read("comtrade", slug, root), corrections() if fixes is None else fixes)


def hazelnut_monthly(stored: pd.DataFrame, names: dict[int, str]) -> pd.DataFrame:
    """The hazelnut interim table, exactly as it was built from the raw replies."""
    df = stored[stored["flow"] == "X"]
    return pd.DataFrame({
        "month": df["date"], "hs_code": df["hs_code"],
        "product": df["hs_code"].replace({"080221": "in_shell", "080222": "shelled"}),
        "partner": [names.get(p, str(p)) for p in df["partner"]],
        "net_kg": df["net_kg"], "fob_usd": df["usd"],
    }).sort_values(["month", "hs_code", "partner"])
