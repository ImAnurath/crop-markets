"""What the olive oil analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.crops.olive_oil.data import cycle_correlation
from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label


def spain_found(gap: pd.DataFrame) -> str | None:
    g = gap.dropna(subset=["gap_pct"]).sort_values("month")
    if g.empty:
        return None
    last, median = float(g["gap_pct"].iloc[-1]), float(g["gap_pct"].median())
    return an.say("olive-oil.analyses.spain", "found_dearer" if last >= 0 else "found_cheaper",
                  month=month_label(g["month"].iloc[-1]), gap=ph.fmt_pct(abs(last)), n=len(g),
                  share=ph.fmt_pct(float((g["gap_pct"] > 0).mean())), median=i18n.fmt_pct(median, 0, signed=True))


def cycle_table(bearing: pd.DataFrame) -> pd.DataFrame:
    """The harvest table with the season price's change on the year before."""
    d = bearing.sort_values("year")
    return d.assign(price_change=d["season_avg_usd"] / d["season_avg_usd"].shift(1) - 1)


def cycle_found(bearing: pd.DataFrame) -> str | None:
    r = cycle_correlation(bearing)
    if pd.isna(r):
        return None
    key = "olive-oil.analyses.two_year_cycle"
    first = an.say(key, "found_cycle" if r <= -0.5 else "found_no_cycle", r=an.r_text(r))
    d = cycle_table(bearing).dropna(subset=["change_pct", "price_change"])
    if len(d) < ph.MIN_SEASONS:
        return first
    p = float(d["change_pct"].corr(d["price_change"]))
    strength = "none" if p > -0.2 or pd.isna(p) else an.strength(p)
    return f"{first} {an.say(key, f'price_{strength}', n=len(d), r=an.r_text(p))}"


def export_limits_found(events: pd.DataFrame, start: str) -> str | None:
    """Exports and the gap to Spain in the 12 months before ``start`` and the 12 from it on."""
    d = events.assign(p=pd.PeriodIndex(events["month"].astype(str), freq="M")).set_index("p")
    first = pd.Period(start[:7], freq="M")
    before, after = d.loc[first - 12:first - 1], d.loc[first:first + 11]
    if any(len(part.dropna(subset=["export_t"])) < 12 for part in (before, after)):
        return None
    sold = [float(part["export_t"].sum()) for part in (before, after)]
    gaps = [i18n.fmt_pct(float(part["gap_pct"].mean()), 0, signed=True) for part in (before, after)]
    return an.say("olive-oil.analyses.export_limits", "found", month=month_label(str(first)),
                  before=ph.fmt_tonnes(sold[0]), after=ph.fmt_tonnes(sold[1]),
                  change=i18n.fmt_pct(sold[1] / sold[0] - 1, 0, signed=True), gap_before=gaps[0], gap_after=gaps[1])
