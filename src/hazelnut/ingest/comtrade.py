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
GROUP = KEYS[:3]
TOTALS_ONLY = {"partner2Code": 0, "motCode": 0, "customsCode": "C00"}
CORRECTIONS = store.REPO_ROOT / "data" / "manual" / "trade_corrections.csv"
WORLD = 0  # the partner code of the total
OTHER_WEIGHED, OTHER_UNWEIGHED = 9001, 9002  # our codes: the countries not kept, with and without a weight
OTHER_NAMES = {OTHER_WEIGHED: "Other", OTHER_UNWEIGHED: "Other"}
KEPT = 25       # countries stored by month for each flow and code
KEPT_YEARLY = 10
REFETCH = 18    # the last months, asked for every time
COVERED = 0.99  # share of the value the countries must cover to stand for the world
FIT = 0.02  # how far from half a month the surplus may be, as a share of that month


def _get(session, url: str, params: dict | None = None) -> dict:
    payload = send_json(lambda: session.get(url, params=params, timeout=60), waits=(3, 6, 9, 30))
    time.sleep(1.2)
    return payload


def to_rows(records: list[dict]) -> pd.DataFrame:
    """Only the totals: every transport mode, customs procedure and second partner together.
    ``date`` is a month, or a year in a yearly reply."""
    def date(period: str) -> str:
        return f"{period[:4]}-{period[4:]}" if len(period) > 4 else period
    return pd.DataFrame([
        [date(str(r["period"])), r["flowCode"], r["cmdCode"], r["partnerCode"],
         r["netWgt"], r["primaryValue"]]
        for r in records
        if r["motCode"] == 0 and r["partner2Code"] == 0 and r["customsCode"] == "C00"
    ], columns=COLUMNS).astype({"net_kg": float, "usd": float})


def fetch_month(codes: tuple[str, ...], flows: str, period: str, session) -> pd.DataFrame:
    """One month (YYYY-MM) of trade by country, or one year (YYYY). A reply at the row cap is
    split and asked again."""
    params = {"reporterCode": TURKEY, "period": period.replace("-", ""), "cmdCode": ",".join(codes), "flowCode": flows}
    payload = _get(session, URL, params) if "-" in period else _get(session, YEARLY_URL, params | TOTALS_ONLY)
    records = payload.get("data") or []
    if max(payload.get("count") or 0, len(records)) < ROW_CAP:
        return to_rows(records)
    if len(codes) > 1:
        parts = [((code,), flows) for code in codes]
    elif "," in flows:
        parts = [(codes, flow) for flow in flows.split(",")]
    else:
        raise RuntimeError(f"{period} {codes[0]} {flows}: reply is at the {ROW_CAP}-row cap")
    return pd.concat([fetch_month(c, f, period, session) for c, f in parts], ignore_index=True)


def fetch_totals(codes: tuple[str, ...], month: str, session) -> pd.DataFrame:
    """The world rows of many codes in one request, both flows. Weights are as the UN sent them:
    use ``fill_world_weights`` before storing."""
    payload = _get(session, URL, {"reporterCode": TURKEY, "period": month.replace("-", ""), "cmdCode": ",".join(codes),
                                  "flowCode": "M,X", "partnerCode": WORLD, **TOTALS_ONLY})
    records = payload.get("data") or []
    if max(payload.get("count") or 0, len(records)) >= ROW_CAP:
        raise RuntimeError(f"{month} totals: reply is at the {ROW_CAP}-row cap")
    return to_rows(records)


def fill_world_weights(totals: pd.DataFrame, session) -> pd.DataFrame:
    """World rows without a weight get the countries' (one more request each) when those cover
    the value, else an empty weight: an unknown weight is never zero."""
    unknown = totals[_no_weight(totals)]
    countries = [_all_there(fetch_month((r.hs_code,), r.flow, r.date, session)) for r in unknown.itertuples()]
    filled = with_world_weights(pd.concat([totals, *[c[c["partner"] != WORLD] for c in countries]], ignore_index=True))
    return filled[filled["partner"] == WORLD].reset_index(drop=True)


def fetch_yearly(codes: tuple[str, ...], flows: str, year: str, session) -> pd.DataFrame:
    """One year of trade: the world, the ten largest countries per flow and code, and the rest grouped."""
    rows = with_world_weights(_all_there(fetch_month(codes, flows, year, session)))
    return trim(rows, largest(rows, KEPT_YEARLY))


def _no_weight(rows: pd.DataFrame) -> pd.Series:
    """The UN writes 0 beside a value when no weight was reported."""
    return rows["net_kg"].isna() | ((rows["net_kg"] == 0) & (rows["usd"] > 0))


def with_world_weights(rows: pd.DataFrame) -> pd.DataFrame:
    """The trade rows with unreported weights empty. A missing world weight is the sum of the
    countries' when those with a weight cover the value."""
    c = rows.assign(net_kg=rows["net_kg"].mask(_no_weight(rows)))
    weighed = c[(c["partner"] != WORLD) & c["net_kg"].notna()].groupby(GROUP)[["net_kg", "usd"]].sum()
    lost = c.index[(c["partner"] == WORLD) & c["net_kg"].isna()]
    known = weighed.reindex(pd.MultiIndex.from_frame(c.loc[lost, GROUP]))
    enough = known["usd"].to_numpy() >= COVERED * c.loc[lost, "usd"].to_numpy()
    c.loc[lost, "net_kg"] = known["net_kg"].where(enough).to_numpy()
    return c


def largest(rows: pd.DataFrame, count: int) -> pd.DataFrame:
    """The ``count`` countries with the largest total value per flow and code (flow, hs_code, partner)."""
    keys = ["flow", "hs_code", "partner"]
    named = rows[(rows["partner"] != WORLD) & ~rows["partner"].isin(OTHER_NAMES)]
    value = named.groupby(keys, as_index=False)["usd"].sum()
    value = value.sort_values(["flow", "hs_code", "usd", "partner"], ascending=[True, True, False, True])
    return value.groupby(["flow", "hs_code"]).head(count)[keys].reset_index(drop=True)


def complete(rows: pd.DataFrame) -> pd.DataFrame:
    """Without the products whose countries do not add up to the world: a cut-off reply. In the
    UN's figures they always do, so this still shows after the small countries are grouped."""
    world = rows[rows["partner"] == WORLD].groupby(GROUP)["usd"].sum()
    parts = rows[rows["partner"] != WORLD].groupby(GROUP)["usd"].sum().reindex(world.index).fillna(0)
    whole = world.index[(parts >= COVERED * world) & (parts <= world / COVERED)]
    return rows[pd.MultiIndex.from_frame(rows[GROUP]).isin(whole)]


def _all_there(rows: pd.DataFrame) -> pd.DataFrame:
    if len(complete(rows)) < len(rows):
        raise RuntimeError(f"{rows['date'].iloc[0]}: the countries do not add up to the world")
    return rows


def trim(rows: pd.DataFrame, kept: pd.DataFrame) -> pd.DataFrame:
    """The world, the ``kept`` countries, and the others added up in two rows: those with a weight
    (9001) and those without (9002), so that the known weights stay known. Trimmed rows stay as they are."""
    keys = ["flow", "hs_code"]
    missing = set(rows[keys].itertuples(index=False, name=None)) - set(kept[keys].itertuples(index=False, name=None))
    if missing:
        raise ValueError(f"no kept countries for {sorted(missing)}")
    listed = pd.MultiIndex.from_frame(rows[[*keys, "partner"]]).isin(pd.MultiIndex.from_frame(kept[[*keys, "partner"]]))
    own = listed | (rows["partner"] == WORLD).to_numpy()
    rest = rows[~own]
    rest = rest.assign(partner=_no_weight(rest).map({False: OTHER_WEIGHED, True: OTHER_UNWEIGHED}).astype("int64"),
                       net_kg=rest["net_kg"].mask(_no_weight(rest)))
    grouped = rest.groupby(KEYS)[["net_kg", "usd"]].sum(min_count=1).reset_index()
    return pd.concat([rows[own], grouped])[COLUMNS].sort_values(KEYS).reset_index(drop=True)


def kept_partners(slug: str, root: Path = store.STORE) -> pd.DataFrame:
    """The countries stored by month for one crop: a fixed list, so every refetch keeps the same ones."""
    path = root / "comtrade" / "kept_partners.csv"
    kept = pd.read_csv(path, dtype=store.TEXT_COLUMNS)
    return kept[kept["crop"] == slug]


def first_refetched(today: dt.date) -> str:
    """The oldest month (YYYY-MM) that is asked for every time."""
    return str(pd.Period(today, "M") - (REFETCH - 1))


def months_to_fetch(stored: pd.DataFrame, start: str, today: dt.date, empty: set[str] = frozenset()) -> list[str]:
    """The last months, because figures get revised, plus any older month neither stored nor known
    to be ``empty``. Newest first: the UN's quota can run out on the way."""
    months = pd.period_range(start, today.strftime("%Y-%m"), freq="M").astype(str)[::-1]
    done = (set(stored["date"]) if len(stored) else set()) | set(empty)
    recent = first_refetched(today)
    return [m for m in months if m >= recent or m not in done]


def empty_months(slug: str, root: Path = store.STORE) -> set[str]:
    """The months in which one crop had no trade at all, so there is nothing to ask for again."""
    path = root / "comtrade" / "empty_months.csv"
    if not path.exists():
        return set()
    known = pd.read_csv(path, dtype=str)
    return set(known.loc[known["crop"] == slug, "date"])


def save_empty_months(slug: str, months: set[str], root: Path = store.STORE) -> None:
    path = root / "comtrade" / "empty_months.csv"
    known = pd.read_csv(path, dtype=str) if path.exists() else pd.DataFrame(columns=["crop", "date"])
    fresh = pd.DataFrame({"crop": slug, "date": sorted(months)})
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.concat([known, fresh]).drop_duplicates().sort_values(["crop", "date"]).to_csv(path, index=False, lineterminator="\n")


def import_raw(folder: Path) -> pd.DataFrame:
    """A folder of saved replies (YYYYMM.json) in the store's layout."""
    records = [r for path in sorted(folder.glob("[0-9]*.json"))
               for r in json.loads(path.read_text(encoding="utf-8")).get("data", [])]
    return to_rows(records)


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


def find_doubled(monthly: pd.DataFrame, yearly: pd.DataFrame) -> pd.DataFrame:
    """The months of one crop that the UN's monthly figures count twice.

    A month is doubled when the year's months add up to more than the UN's own yearly total and the
    surplus is half of that month. Two months that fit equally well prove nothing. A month without
    trade has no row, so a year is complete when it has all 12 months or the crop has later ones.
    The kg columns show whether the weights were doubled too."""
    world = monthly[monthly["partner"] == WORLD].assign(year=lambda df: df["date"].str[:4])
    fetched = monthly["date"].drop_duplicates().str[:4].value_counts()
    totals = yearly[yearly["partner"] == WORLD].set_index(["date", "flow", "hs_code"])[["usd", "net_kg"]]
    found = []
    for key, months in world.groupby(["year", "flow", "hs_code"]):
        if (fetched[key[0]] < 12 and key[0] == fetched.index.max()) or key not in totals.index:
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
    names = names | OTHER_NAMES
    return pd.DataFrame({
        "month": df["date"], "hs_code": df["hs_code"],
        "product": df["hs_code"].replace({"080221": "in_shell", "080222": "shelled"}),
        "partner": [names.get(p, str(p)) for p in df["partner"]],
        "net_kg": df["net_kg"], "fob_usd": df["usd"],
    }).sort_values(["month", "hs_code", "partner"])
