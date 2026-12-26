"""What the barley analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.crops.barley.data import monthly_tonnes
from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph

DUTY = pd.Period("2023-05", "M")       # the 130% duty began on 1 May 2023
ZERO = (pd.Period("2021-09", "M"), pd.Period("2023-04", "M"))  # the duty was 0% until the day before
TIE = 0.3  # a rank correlation nearer to zero is called no clear link


def duty_found(trade: pd.DataFrame, premium: pd.DataFrame) -> str | None:
    """The imports of the year before the 130% duty, of its first month and of the year after that,
    then the Turkish price against Rouen's: the median month since the duty and of the 0% duty before."""
    bought = monthly_tonnes(trade, "import")
    ratio = pd.Series(premium["ratio"].to_numpy(dtype=float), index=pd.PeriodIndex(premium["month"], freq="M")).dropna()
    before, after = bought.loc[DUTY - 12:DUTY - 1], bought.loc[DUTY + 1:DUTY + 12]
    zero, since = ratio.loc[ZERO[0]:ZERO[1]], ratio.loc[DUTY:]
    if len(before) < 12 or len(after) < 12 or bought.loc[DUTY - 12:DUTY + 12].isna().any() or zero.empty or since.empty:
        return None
    say = lambda key, **values: an.say("barley.analyses.import_duty", key, **values)  # noqa: E731
    return (say("found", before=ph.fmt_tonnes(before.sum()), may=ph.fmt_tonnes(bought[DUTY]), after=ph.fmt_tonnes(after.sum()))
            + " " + say("found_price", since=ph.fmt_pct(since.median()), zero=ph.fmt_pct(zero.median())))


def swing_text(effects: pd.DataFrame) -> str:
    """How far the first 12 months of the duty fell from the expected line, and how common such a gap is."""
    e = effects.iloc[0]
    return an.say("barley.analyses.import_duty", "swing_below" if e["gap"] < 0 else "swing_above",
                  gap=ph.fmt_pct(abs(e["gap"])), share=ph.fmt_pct(e["share_as_big"]))


def harvest_found(d: pd.DataFrame) -> str | None:
    """The smallest harvest and what was bought after it, and how closely the two move together."""
    d = d.dropna(subset=["harvest_t", "imported_t"]).sort_values("year")
    if len(d) < 8:
        return None
    small = d.loc[d["harvest_t"].idxmin()]
    r = float(d["harvest_t"].corr(d["imported_t"], method="spearman"))
    say = lambda key, **values: an.say("barley.analyses.harvest_and_trade", key, **values)  # noqa: E731
    most = "most" if small["imported_t"] >= d["imported_t"].max() else "not_most"
    link = "link" if r <= -TIE else "link_other_way" if r >= TIE else "no_link"
    return (say(most, year=int(small["year"]), harvest=ph.fmt_tonnes(small["harvest_t"]),
                bought=ph.fmt_tonnes(small["imported_t"]), first=int(d["year"].iloc[0]))
            + " " + say(link, n=len(d), r=an.r_text(r)))


def marked_harvests(d: pd.DataFrame) -> list[int]:
    """The harvests named in the scatter: the smallest, and the two followed by the most imports."""
    d = d.dropna(subset=["harvest_t", "imported_t"])
    return sorted({int(d.loc[d["harvest_t"].idxmin(), "year"]), *d.nlargest(2, "imported_t")["year"].astype(int)})


def exports_peak(d: pd.DataFrame) -> str:
    d = d.dropna(subset=["exported_t"])
    top = d.loc[d["exported_t"].idxmax()]
    return an.say("barley.analyses.harvest_and_trade", "export_sub", sold=ph.fmt_tonnes(top["exported_t"]),
                  year=int(top["year"]))
