"""What the sunflower analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label
from hazelnut.site.labels import OTHER_PARTNER


def monthly_changes(premium: pd.DataFrame) -> pd.DataFrame:
    """Both prices' change on the month before; a change across a missing month is not one."""
    months = pd.PeriodIndex(premium["month"].astype(str), freq="M")
    d = premium.set_index(months)[["local_usd", "world_usd"]].astype(float)
    d = d.reindex(pd.period_range(d.index.min(), d.index.max(), freq="M"))
    return (d / d.shift(1) - 1).dropna()


def change_correlation(premium: pd.DataFrame) -> float:
    c = monthly_changes(premium)
    return float(c["local_usd"].corr(c["world_usd"]))


def europe_found(premium: pd.DataFrame) -> str | None:
    r = change_correlation(premium)
    if pd.isna(r):
        return None
    return an.say("sunflower.analyses.europe", f"found_{an.strength(r) if r > 0 else 'none'}", r=an.r_text(r),
                  n=len(monthly_changes(premium)), median=i18n.fmt_number(float(premium["ratio"].median())))


def oil_found(flows: pd.DataFrame, partners: pd.DataFrame) -> str | None:
    f = flows.dropna(subset=["export_import_ratio"]).sort_values("year")
    named = partners[partners["partner"] != OTHER_PARTNER]
    if f.empty or named.empty:
        return None
    row = f.iloc[-1]

    def top(flow: str) -> str:
        return i18n.country_name(str(named[named["flow"] == flow].sort_values("share")["partner"].iloc[-1]))

    return an.say("sunflower.analyses.oil_in_oil_out", "found", year=int(row["year"]),
                  ratio=ph.fmt_pct(row["export_import_ratio"]), exported=ph.fmt_tonnes(row["exported_t"]),
                  imported=ph.fmt_tonnes(row["imported_t"]), supplier=top("import"), buyer=top("export"))


def war_found(prices: pd.DataFrame, start: str) -> str | None:
    """The price from the month before ``start`` to its peak within a year, and when it was back
    (two priced months in a row at or below where it started)."""
    s = pd.Series(prices["usd_kg"].to_numpy(dtype=float), index=pd.PeriodIndex(prices["month"].astype(str), freq="M"))
    event = pd.Period(start[:7], freq="M")
    base, after = s.get(event - 1), s.loc[event:].dropna()
    if base is None or pd.isna(base) or after.empty:
        return None
    peak = after.loc[:event + 11].idxmax()
    later = after.loc[peak:]
    # One low month can be a single sale: "back" means the next priced month is low too.
    back = later[(later <= base) & (later.shift(-1) <= base)]
    key = "sunflower.analyses.war_shock"
    values = dict(base_month=month_label(str(event - 1)), base=ph.fmt_price(base), peak=ph.fmt_price(after[peak]),
                  peak_month=month_label(str(peak)), rise=i18n.fmt_pct(after[peak] / base - 1, 0))
    if back.empty:
        return an.say(key, "found_not_back", **values)
    return an.say(key, "found", back_month=month_label(str(back.index[0])), **values)


def quarter_shares(shares: pd.DataFrame, product: str) -> pd.DataFrame:
    """One column per supplier, the largest first, without the "Other" bucket."""
    s = shares[(shares["product"] == product) & (shares["partner"] != OTHER_PARTNER)]
    wide = s.pivot(index="quarter", columns="partner", values="share").fillna(0.0)
    return wide[wide.sum().sort_values(ascending=False).index]
