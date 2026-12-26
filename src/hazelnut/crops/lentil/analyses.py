"""What the lentil analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.outlook_pages import CLEAR

SEASONS = 5  # the latest whole seasons a sum is made of: a single one leans on stocks


def _least(harvest: float, exported: float) -> float:
    """The smallest share of the exports that this much home harvest cannot have filled."""
    return max(0.0, 1 - harvest / exported)


def foreign_share(flows: pd.DataFrame, seasons: int = SEASONS) -> dict | None:
    """The latest seasons added up, and how much of the exports must have been imported lentils: at least
    (``least``: every home-grown lentil was exported), at least with a whole harvest left over from before
    (``least_stock``), and if both kinds are used alike (``mixed``)."""
    f = flows.sort_values("year")
    if len(f) <= seasons:
        return None
    last, before = f.tail(seasons), f["harvest_t"].iloc[-seasons - 1]
    grown, bought, sold = last["harvest_t"].sum(), last["imported_t"].sum(), last["exported_t"].sum()
    return {"first": int(last["year"].iloc[0]), "last": int(last["year"].iloc[-1]), "grown": grown, "sold": sold,
            "least": _least(grown, sold), "least_stock": _least(grown + before, sold), "mixed": bought / (bought + grown)}


def _season(year: int) -> str:
    return f"{year}/{(year + 1) % 100:02d}"


def home_grown_found(flows: pd.DataFrame) -> str | None:
    s = foreign_share(flows)
    if s is None:
        return None
    say = lambda key, **values: an.say("lentil.analyses.home_grown", key, **values)  # noqa: E731
    known = {"n": SEASONS, "last": _season(s["last"]), "grown": ph.fmt_tonnes(s["grown"]), "sold": ph.fmt_tonnes(s["sold"])}
    mixed = say("mixed", mixed=ph.fmt_pct(s["mixed"]))
    if s["least"] <= 0:
        return f'{say("covered", **known)} {mixed}'
    return f'{say("found", **known, least=ph.fmt_pct(s["least"]))} {mixed}'


def home_grown_checks(flows: pd.DataFrame, balance: pd.DataFrame) -> str | None:
    """The same floor with a full harvest in store at the start, and from the ministry's own table of red lentils
    in its two latest seasons beside ours."""
    s = foreign_share(flows)
    if s is None:
        return None
    red = balance.sort_values("year").tail(2)
    ours = flows[flows["year"].isin(red["year"])]
    return an.say("lentil.analyses.home_grown", "checks", least_stock=ph.fmt_pct(s["least_stock"]),
                  first=_season(red["year"].iloc[0]), last=_season(red["year"].iloc[-1]),
                  red=ph.fmt_pct(_least(red["harvest_t"].sum(), red["exported_t"].sum())),
                  ours=ph.fmt_pct(_least(ours["harvest_t"].sum(), ours["exported_t"].sum())))


def imports_larger(flows: pd.DataFrame) -> str:
    n = int((flows["imported_t"] > flows["exported_t"]).sum())
    return an.say("lentil.analyses.home_grown", "trade_sub", n=n, seasons=len(flows))


def ban_found(effects: pd.DataFrame) -> str:
    """The year after the ban of 2022 against the expected line."""
    e = effects[effects["event_key"] == "lentil_red_ban"].iloc[0]
    way = "below" if e["gap"] < 0 else "above"
    key = f"ban_{way}_{'normal' if e['share_as_big'] > CLEAR else 'clear'}"
    return an.say("lentil.analyses.export_limits", key, gap=ph.fmt_pct(abs(e["gap"])), months=int(e["months"]))


def notice_found(after: pd.DataFrame) -> str | None:
    """The months after the notice of 2026 against the same months of every year before."""
    a = after.dropna(subset=["exported_t"]).set_index("year")["exported_t"]
    year = int(str(after["last_month"].iloc[0])[:4])
    if year not in a.index or year - 1 not in a.index:
        return None
    before = a[a.index < year]
    return an.say("lentil.analyses.export_limits", "notice", last=i18n.month_label(after["last_month"].iloc[0]),
                  sold=ph.fmt_tonnes(a[year]), year_before=year - 1, before=ph.fmt_tonnes(a[year - 1]),
                  n=int((before < a[year]).sum()), years=len(before))


def shares_by_year(shares: pd.DataFrame) -> pd.DataFrame:
    """One column per country, the latest year's largest first."""
    wide = shares.pivot(index="year", columns="partner", values="share")
    return wide[wide.iloc[-1].fillna(0).sort_values(ascending=False).index]


def suppliers_found(shares: pd.DataFrame) -> str | None:
    """Who sold most in the latest year, and since when; how high the earlier leader's share once was."""
    wide = shares_by_year(shares)
    if len(wide) < 2 or wide.shape[1] < 2:
        return None
    leaders = wide.idxmax(axis=1)
    year, top = int(wide.index[-1]), wide.columns[0]
    say = lambda key, **values: an.say("lentil.analyses.home_grown", f"sellers_{key}", **values)  # noqa: E731
    earlier = leaders[leaders != top]
    now = {"year": year, "top": i18n.country_name(top), "share": ph.fmt_pct(wide[top].iloc[-1])}
    if earlier.empty:
        return say("always", **now, first=int(wide.index[0]))
    other = earlier.mode().iloc[0]
    values = now | {"other": i18n.country_name(other), "other_share": ph.fmt_pct(wide[other].fillna(0).iloc[-1])}
    if (leaders == top).sum() == 1:
        return say("first_time", **values, first=int(wide.index[0]))
    return say("found", **values, n=int((leaders == other).sum()), years=len(wide), first=int(wide.index[0]))


def notice_sub(after: pd.DataFrame) -> str:
    return an.say("lentil.analyses.export_limits", "notice_sub", last=i18n.month_label(after["last_month"].iloc[0]))


def monthly_exports(trade: pd.DataFrame, first: str) -> pd.DataFrame:
    t = trade[(trade["flow"] == "export") & (trade["partner"] == "World") & (trade["month"] >= first)]
    return t.assign(exported_t=t["net_kg"] / 1000)[["month", "exported_t"]].sort_values("month")
