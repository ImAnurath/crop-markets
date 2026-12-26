"""What the maize analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n, outlook_pages as op
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label, t

SAME_MONTHS = (5, 6, 7)  # months a quota has covered in full; it is closed for the harvest
JUMP = ("2023-08", "2023-12")
DUTY = "maize.analyses.duty"


def _millions(tonnes: float) -> str:
    return i18n.fmt_number(tonnes / 1e6, 2)


def _years(items: list[tuple[int, float]]) -> str:
    said = [an.say(DUTY, "year_item", tonnes=_millions(v), year=y) for y, v in items]
    return an.say(DUTY, "year_and").join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)


def may_to_july(duty: pd.DataFrame) -> tuple[list, list]:
    """Imports of May to July by year: the years under the full duty and those with a quota, 2024 on.
    2023 is left out: the duty began in that May. So is a year with a missing month or a mix of rules."""
    d = duty.assign(year=duty["month"].astype(str).str[:4].astype(int), mm=duty["month"].astype(str).str[5:7].astype(int))
    d = d[(d["year"] >= 2024) & d["mm"].isin(SAME_MONTHS)].dropna(subset=["imported_t", "rule"])
    full, quota = [], []
    for year, g in d.groupby("year"):
        if len(g) == len(SAME_MONTHS) and g["rule"].nunique() == 1:
            (quota if g["rule"].iloc[0] == "quota" else full).append((int(year), float(g["imported_t"].sum())))
    return full, quota


def rise_found(effects: pd.DataFrame | None) -> str:
    """Whether imports fell in the 12 months after the duty rose; nothing if they were not compared."""
    if effects is None or effects.empty:
        return ""
    e = effects.iloc[0]
    if e["share_as_big"] > op.CLEAR or e["gap"] >= 0:
        return " " + an.say(DUTY, "rise_hidden")
    return " " + an.say(DUTY, "rise_seen", gap=ph.fmt_pct(-e["gap"]))


def duty_found(duty: pd.DataFrame, effects: pd.DataFrame | None = None) -> str | None:
    full, quota = may_to_july(duty)
    if not full or not quota:
        return None
    more = min(v for _, v in quota) > max(v for _, v in full)
    return an.say(DUTY, "found_more" if more else "found_mixed", full=_years(full),
                  quota=_years(quota)) + rise_found(effects)


def export_jump(duty: pd.DataFrame) -> str | None:
    """The exports of August to December 2023 beside those of the same months a year earlier."""
    s = duty.set_index("month")["exported_t"]
    year_before = [f"{int(m[:4]) - 1}{m[4:]}" for m in JUMP]
    now, before = (s.loc[a:b] for a, b in (JUMP, year_before))
    if len(now) < 5 or len(before) < 5 or now.isna().any() or before.isna().any():
        return None
    return an.say(DUTY, "export_note", now=_millions(now.sum()), before=_millions(before.sum()))


def price_gap_found(premium: pd.DataFrame) -> str | None:
    """The newest gap to the US price, and the lowest and highest year (median month, enough months)."""
    p = premium.dropna(subset=["ratio"]).sort_values("month")
    yearly = p.groupby(p["month"].astype(str).str[:4])["ratio"].agg(["median", "count"])
    yearly = yearly.loc[yearly["count"] >= an.FULL_YEAR, "median"]
    if yearly.empty:
        return None
    side = lambda r: t("core.above" if r >= 1 else "core.below", gap=ph.fmt_pct(abs(r - 1)))  # noqa: E731
    last = float(p["ratio"].iloc[-1])
    return an.say("maize.analyses.price_gap", "found_more" if last >= 1 else "found_less",
                  month=month_label(p["month"].iloc[-1]), gap=ph.fmt_pct(abs(last - 1)),
                  low=side(yearly.min()), low_year=yearly.idxmin(), high=side(yearly.max()), high_year=yearly.idxmax())
