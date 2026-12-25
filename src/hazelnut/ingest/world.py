"""World prices, exchange rates, rain and production: everything that is not Turkish trade."""

import datetime as dt
import re
import time
from dataclasses import dataclass

import pandas as pd

from hazelnut.ingest import worldbank
from hazelnut.ingest.http import send_json

FPMA_URL = "https://fpma.fao.org/giews/v4/price_module/api/v1/FpmaSeriePrice/{}/"
# The old address on ec.europa.eu only forwards here since December 2026.
EC_URL = "https://api.tech.ec.europa.eu/agrifood/api/oliveOil/prices"
CEREAL_URL = "https://api.tech.ec.europa.eu/agrifood/api/cereal/prices"
IMF_URL = "https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.RES/PCPS/+/G001.{}.USD.M"
METEO_URL = "https://archive-api.open-meteo.com/v1/archive"
JAEN = "Jaén (ES616)"
EXTRA_VIRGIN = "Extra virgin olive oil (up to 0.8%)"
METEO_LAG = dt.timedelta(days=7)
CENTS_PER_LB = 45.359237  # `per_kg` of a price in US cents per pound

KEYS = ["date", "series"]
WEATHER_KEYS = ["date", "location"]
# Series quoted in lira; the rest of FPMA is in dollars.
UNITS = {"flour_retail_tr": ("TRY", "kg"), "oil_retail_tr": ("TRY", "litre"),
         "jaen_ev": ("EUR", "kg")}

FAO_ITEMS = ["Wheat", "Sunflower seed", "Olives", "Olive oil", "Sunflower-seed oil, crude"]
FAO_REGIONS_FROM = 5000  # codes from here on are regions, not countries
FAO_CHINA = 351          # mainland + Taiwan + Hong Kong + Macao, which are also listed one by one


@dataclass(frozen=True)
class WorldSeries:
    """One world price: where it comes from and what it is quoted in once stored."""
    source: str           # fpma, ec_olive, ec_cereal, imf or worldbank
    id: str               # FPMA uuid, IMF indicator, World Bank column title, "market|product" (ec_olive)
                          # or "country code|market|product|stage" (ec_cereal)
    currency: str = "USD"
    unit: str = "kg"
    per_kg: float = 1     # imf only: the published figure is divided by this (1000 for a price per tonne)


def _get_json(session, url: str, params: dict | None = None):
    return send_json(lambda: session.get(url, params=params, timeout=120), waits=(20, 40, 60))


def parse_fpma(payload: dict) -> pd.DataFrame:
    """Monthly prices per kg (or litre). FPMA marks prices per tonne with a factor of 0.001."""
    rows = [(p["date"][:7], p["price_value"] * (p["conversion_factor"] or 1))
            for p in payload["datapoints"] if p["price_value"] is not None]
    return pd.DataFrame(rows, columns=["date", "value"]).sort_values("date", ignore_index=True)


def parse_ec_olive(payload: list, market: str, product: str) -> pd.DataFrame:
    """Monthly mean of the weekly prices, EUR per kg. A week counts in the month it begins in."""
    return _ec_monthly([w for w in payload if w["market"] == market and w["product"] == product], per_kg=100)


def parse_ec_cereal(payload: list, market: str, product: str, stage: str) -> pd.DataFrame:
    """The same for grain, quoted per tonne. The week in which the marketing year changes is listed
    twice and counts once."""
    weeks = {w["beginDate"]: w for w in payload if w["marketName"] == market and w["productName"] == product
             and w["stageName"] == stage}
    return _ec_monthly(list(weeks.values()), per_kg=1000)


def _ec_monthly(weeks: list[dict], per_kg: float) -> pd.DataFrame:
    """The Commission writes €1,050.00 for olive oil, €217,15 for grain and €,00 where there is no price."""
    rows = []
    for w in weeks:
        price = float(re.sub(r",(?=\d\d$)", ".", w["price"].lstrip("€")).replace(",", ""))
        if price > 0:
            _, month, year = w["beginDate"].split("/")
            rows.append((f"{year}-{month}", price / per_kg))
    return pd.DataFrame(rows, columns=["date", "value"]).groupby("date", as_index=False)["value"].mean()


def parse_imf(payload: dict, per_kg: float = 1000) -> pd.DataFrame:
    """Monthly prices, USD per kg."""
    data = payload["data"]
    periods = data["structures"][0]["dimensions"]["observation"][0]["values"]
    (series,) = data["dataSets"][0]["series"].values()
    rows = [(periods[int(i)]["value"].replace("-M", "-"), float(obs[0]) / per_kg)
            for i, obs in series["observations"].items() if obs[0] is not None]
    return pd.DataFrame(rows, columns=["date", "value"]).sort_values("date", ignore_index=True)


def _ec_weeks(session, url: str, country: str) -> list:
    return _get_json(session, url, {"memberStateCodes": country, "beginDate": "01/01/2000",
                                    "endDate": dt.date.today().strftime("%d/%m/%Y")})


def fetch_series(world: dict[str, WorldSeries], session) -> pd.DataFrame:
    """Every world price series of a crop, whole history (the files are small)."""
    bank_ids = [s.id for s in world.values() if s.source == "worldbank"]
    bank = worldbank.fetch(bank_ids, session) if bank_ids else {}
    out = []
    for name, s in world.items():
        if s.source == "fpma":
            df = parse_fpma(_get_json(session, FPMA_URL.format(s.id), {"periodicity": "monthly"}))
        elif s.source == "ec_olive":
            df = parse_ec_olive(_ec_weeks(session, EC_URL, "ES"), *s.id.split("|"))
        elif s.source == "ec_cereal":
            country, market, product, stage = s.id.split("|")
            df = parse_ec_cereal(_ec_weeks(session, CEREAL_URL, country), market, product, stage)
        elif s.source == "imf":
            df = parse_imf(_get_json(session, IMF_URL.format(s.id)), s.per_kg)
        elif s.source == "worldbank":
            df = bank[s.id]
        else:
            raise ValueError(f"world series {name!r}: unknown source {s.source!r}")
        if df.empty and s.source == "ec_cereal":  # a mistyped market or stage looks like no prices
            raise ValueError(f"world series {name!r}: {s.source} has no prices for {s.id!r}")
        out.append(df.assign(series=name, currency=s.currency, unit=s.unit))
    return pd.concat(out, ignore_index=True)[["date", "series", "currency", "value", "unit"]].round({"value": 6})


def fetch_world(crop: str, fpma: dict[str, str], session, world: dict[str, WorldSeries] | None = None) -> pd.DataFrame:
    """The live crops' series (FPMA ids, and olive oil's own two), then any in `world`."""
    series = {name: WorldSeries("fpma", uuid, *UNITS.get(name, ())) for name, uuid in fpma.items()}
    if crop == "olive-oil":
        series["jaen_ev"] = WorldSeries("ec_olive", f"{JAEN}|{EXTRA_VIRGIN}", *UNITS["jaen_ev"])
        series["imf_olive"] = WorldSeries("imf", "POLVOIL", per_kg=1000)
    return fetch_series(series | (world or {}), session)


def fetch_weather(places: dict[str, tuple[float, float]], since: int, session,
                  today: dt.date | None = None) -> pd.DataFrame:
    """Daily rain for every place, one call per year."""
    last_day = (today or dt.date.today()) - METEO_LAG
    frames = []
    for year in range(since, last_day.year + 1):
        payload = _get_json(session, METEO_URL, {
            "latitude": ",".join(str(lat) for lat, _ in places.values()),
            "longitude": ",".join(str(lon) for _, lon in places.values()),
            "start_date": f"{year}-01-01", "end_date": min(last_day, dt.date(year, 12, 31)).isoformat(),
            "daily": "precipitation_sum", "timezone": "Europe/Istanbul"})
        for place, reply in zip(places, payload, strict=True):
            daily = reply["daily"]
            frames.append(pd.DataFrame({"date": daily["time"], "location": place,
                                        "precipitation_sum": daily["precipitation_sum"]}))
        time.sleep(2)
    return pd.concat(frames).dropna(subset=["precipitation_sum"]).reset_index(drop=True)


def fx_monthly(fx_daily: pd.DataFrame) -> pd.DataFrame:
    """Monthly means of the ECB daily rates."""
    rates = fx_daily[["usd_try", "eur_try", "eur_usd"]]
    return rates.groupby(fx_daily["date"].str[:7].rename("month")).mean().reset_index()


def crop_production(rows: pd.DataFrame) -> pd.DataFrame:
    """FAOSTAT rows of the catalogue's crops, countries only."""
    code = rows["Area Code"]
    keep = rows["Item"].isin(FAO_ITEMS) & (code < FAO_REGIONS_FROM) & (code != FAO_CHINA)
    out = rows.loc[keep, ["Area Code", "Area", "Item", "Element", "Year", "Unit", "Value"]]
    return out.rename(columns=lambda c: c.lower().replace(" ", "_")).reset_index(drop=True)
