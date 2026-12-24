"""World prices, exchange rates, rain and production: everything that is not Turkish trade."""

import datetime as dt
import time

import pandas as pd

FPMA_URL = "https://fpma.fao.org/giews/v4/price_module/api/v1/FpmaSeriePrice/{}/"
EC_URL = "https://ec.europa.eu/agrifood/api/oliveOil/prices"
IMF_URL = "https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.RES/PCPS/+/G001.POLVOIL.USD.M"
METEO_URL = "https://archive-api.open-meteo.com/v1/archive"
JAEN = "Jaén (ES616)"
EXTRA_VIRGIN = "Extra virgin olive oil (up to 0.8%)"
METEO_LAG = dt.timedelta(days=7)

KEYS = ["date", "series"]
WEATHER_KEYS = ["date", "location"]
# Series quoted in lira; the rest of FPMA is in dollars.
UNITS = {"flour_retail_tr": ("TRY", "kg"), "oil_retail_tr": ("TRY", "litre"),
         "jaen_ev": ("EUR", "kg")}

FAO_ITEMS = ["Wheat", "Sunflower seed", "Olives", "Olive oil", "Sunflower-seed oil, crude"]
FAO_REGIONS_FROM = 5000  # codes from here on are regions, not countries
FAO_CHINA = 351          # mainland + Taiwan + Hong Kong + Macao, which are also listed one by one


def _get_json(session, url: str, params: dict | None = None):
    for attempt in range(4):
        reply = session.get(url, params=params, timeout=120)
        if reply.status_code != 429 and reply.status_code < 500:
            break
        time.sleep(20 * (attempt + 1))
    reply.raise_for_status()
    return reply.json()


def parse_fpma(payload: dict) -> pd.DataFrame:
    """Monthly prices per kg (or litre). FPMA marks prices per tonne with a factor of 0.001."""
    rows = [(p["date"][:7], p["price_value"] * (p["conversion_factor"] or 1))
            for p in payload["datapoints"] if p["price_value"] is not None]
    return pd.DataFrame(rows, columns=["date", "value"]).sort_values("date", ignore_index=True)


def parse_ec_olive(payload: list, market: str, product: str) -> pd.DataFrame:
    """Monthly mean of the weekly prices, EUR per kg. A week counts in the month it begins in."""
    rows = []
    for w in payload:
        if w["market"] == market and w["product"] == product:
            _, month, year = w["beginDate"].split("/")
            rows.append((f"{year}-{month}", float(w["price"].lstrip("€").replace(",", "")) / 100))
    return pd.DataFrame(rows, columns=["date", "value"]).groupby("date", as_index=False)["value"].mean()


def parse_imf(payload: dict) -> pd.DataFrame:
    """Monthly olive oil price, USD per kg."""
    data = payload["data"]
    periods = data["structures"][0]["dimensions"]["observation"][0]["values"]
    (series,) = data["dataSets"][0]["series"].values()
    rows = [(periods[int(i)]["value"].replace("-M", "-"), float(obs[0]) / 1000)
            for i, obs in series["observations"].items() if obs[0] is not None]
    return pd.DataFrame(rows, columns=["date", "value"]).sort_values("date", ignore_index=True)


def fetch_world(crop: str, fpma: dict[str, str], session) -> pd.DataFrame:
    """Every world price series of a crop, whole history (the files are small)."""
    frames = {name: parse_fpma(_get_json(session, FPMA_URL.format(uuid), {"periodicity": "monthly"}))
              for name, uuid in fpma.items()}
    if crop == "olive-oil":
        ec = _get_json(session, EC_URL, {"memberStateCodes": "ES", "beginDate": "01/01/2000",
                                         "endDate": dt.date.today().strftime("%d/%m/%Y")})
        frames["jaen_ev"] = parse_ec_olive(ec, JAEN, EXTRA_VIRGIN)
        frames["imf_olive"] = parse_imf(_get_json(session, IMF_URL))
    out = []
    for name, df in frames.items():
        currency, unit = UNITS.get(name, ("USD", "kg"))
        out.append(df.assign(series=name, currency=currency, unit=unit))
    return pd.concat(out, ignore_index=True)[["date", "series", "currency", "value", "unit"]].round({"value": 6})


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
