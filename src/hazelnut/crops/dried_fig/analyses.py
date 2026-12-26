"""What the dried fig analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import outlook_pages as op
from hazelnut.site import page_helpers as ph

SPAN = 3  # years taken together, so that no single year decides
FRESH = ("08", "09")  # fresh figs pull the export value down
MIN_MONTHS = 5  # prices a year needs
CHECKS_FROM = 2019  # the first change
FELL, LEVEL = 0.10, 0.05  # a fall that is said, and a change that is not


# The endings of a Turkish year, by its last number word: 2025'te, 2021'e, 2026'dan.
_IN = {1: "de", 2: "de", 3: "te", 4: "te", 5: "te", 6: "da", 7: "de", 8: "de", 9: "da", 10: "da", 20: "de", 30: "da"}
_TO = {1: "e", 2: "ye", 3: "e", 4: "e", 5: "e", 6: "ya", 7: "ye", 8: "e", 9: "a", 10: "a", 20: "ye", 30: "a"}


def _year(text, case: str = "in") -> str:
    """A text that ends in a year, with the ending its Turkish sentence needs ("in", "to" or "from")."""
    if i18n.LANG != "tr":
        return str(text)
    last = int(str(text)[-1]) or int(str(text)[-2:])
    return f"{text}'" + (_TO[last] if case == "to" else _IN[last] + ("n" if case == "from" else ""))


def _span(index) -> str:
    return _year(f"{index[0]}–{index[-1]}" if i18n.LANG != "tr" else f"{index[0]}-{index[-1]}")


def _range(shares: pd.Series) -> str:
    low, high = ph.fmt_pct(shares.min()), ph.fmt_pct(shares.max())
    if low == high:
        return low
    return f"{low}-{high.removeprefix('%')}" if i18n.LANG == "tr" else f"{low} to {high}"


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
    text = an.say("dried-fig.analyses.exchange_and_export", "found", first=_span(first.index), last=_span(last.index),
                  first_share=_range(first), last_share=_range(last))
    if pd.isna(quiet["since"]) or 2 * quiet["days"] > quiet["days_before"]:
        return text
    days = int(quiet["days"])
    return text + " " + an.say("dried-fig.analyses.exchange_and_export", "quiet_one" if days == 1 else "quiet",
                               since=_year(i18n.month_label(quiet["since"]), "from"),
                               before=int(quiet["days_before"]), days=days)


def eu_checks_found(effects: pd.DataFrame, buyers: pd.DataFrame) -> str:
    """How many changes were followed by an unusual year of total exports; then what the four large EU buyers
    and all others bought in the last year, against the four's highest year since the first change."""
    clear = int((effects["share_as_big"] <= op.CLEAR).sum())
    text = an.say("dried-fig.analyses.eu_checks", "found_some" if clear else "found_none", n=clear, total=len(effects))
    b = buyers.dropna(subset=["eu4_t"]).set_index("year").loc[CHECKS_FROM:]
    if len(b) < 2:
        return text
    peak, last = b["eu4_t"].idxmax(), b.index[-1]
    fall, others = 1 - b.loc[last, "eu4_t"] / b.loc[peak, "eu4_t"], b.loc[last, "others_t"] / b.loc[peak, "others_t"] - 1
    if peak == last:
        key = "buyers_peak"
    elif fall < FELL:
        key = "buyers_held"
    else:
        key = "buyers_fell_others_" + ("same" if abs(others) < LEVEL else "more" if others > 0 else "less")
    return text + " " + an.say("dried-fig.analyses.eu_checks", key, last=_year(last), peak=_year(peak, "to"),
                               fall=ph.fmt_pct(fall), others=ph.fmt_pct(abs(others)))
