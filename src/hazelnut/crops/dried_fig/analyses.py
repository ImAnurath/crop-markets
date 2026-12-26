"""What the dried fig analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import outlook_pages as op
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label

SPAN = 3  # years taken together, so that no single year decides
FRESH = ("08", "09")  # fresh figs pull the export value down
MIN_MONTHS = 5  # prices a year needs
BEFORE = 2018  # the last full year before the first change


def _years(index) -> str:
    return f"{index[0]}–{index[-1]}"


def yearly_share(prices: pd.DataFrame) -> pd.Series:
    """Aydın's price as a share of the export value: each year's middle month without the months of fresh
    figs, for years with enough prices."""
    p = prices.dropna(subset=["of_export"])
    p = p[~p["month"].str[5:].isin(FRESH)]
    years = p.groupby(p["month"].str[:4].astype(int).rename("year"))["of_export"]
    return years.median()[years.size() >= MIN_MONTHS]


def exchange_and_export_found(prices: pd.DataFrame, quiet: pd.Series) -> str | None:
    """The range of that share in the first and in the last three years; then whether Aydın has gone quiet."""
    full = yearly_share(prices)
    if len(full) < 2 * SPAN:
        return None
    first, last = full.iloc[:SPAN], full.iloc[-SPAN:]
    text = an.say("dried-fig.analyses.exchange_and_export", "found", first=_years(first.index), last=_years(last.index),
                  first_low=ph.fmt_pct(first.min()), first_high=ph.fmt_pct(first.max()),
                  last_low=ph.fmt_pct(last.min()), last_high=ph.fmt_pct(last.max()))
    if pd.isna(quiet["since"]) or 2 * quiet["days"] > quiet["days_before"]:
        return text
    return text + " " + an.say("dried-fig.analyses.exchange_and_export", "quiet", since=month_label(quiet["since"]),
                               before=int(quiet["days_before"]), days=int(quiet["days"]))


def nazilli_times(prices: pd.DataFrame) -> tuple[float, int]:
    """Nazilli's price over Aydın's in the middle month, and the number of months that have both."""
    ratio = (prices["nazilli_usd"] / prices["aydin_usd"]).dropna()
    return float(ratio.median()), len(ratio)


def eu_checks_found(effects: pd.DataFrame, buyers: pd.DataFrame) -> str:
    """How many changes were followed by an unusual year; then the four EU buyers' share at the start,
    just before the first change and now."""
    clear = int((effects["share_as_big"] <= op.CLEAR).sum())
    text = an.say("dried-fig.analyses.eu_checks", "found_some" if clear else "found_none", n=clear, total=len(effects))
    b = buyers.dropna(subset=["eu4_share"]).set_index("year")
    spans = [b.iloc[:SPAN], b.loc[:BEFORE].iloc[-SPAN:], b.iloc[-SPAN:]]
    if len(b) < 3 * SPAN:
        return text
    early, before, now = (float(s["eu4_t"].sum() / s["total_t"].sum()) for s in spans)
    words = dict(zip(("early_years", "before_years", "now_years"), (_years(s.index) for s in spans)))
    text += " " + an.say("dried-fig.analyses.eu_checks", "found_share", early=ph.fmt_pct(early),
                         before=ph.fmt_pct(before), now=ph.fmt_pct(now), **words)
    falling = early > before > now
    return text + (" " + an.say("dried-fig.analyses.eu_checks", "found_before") if falling else "")
