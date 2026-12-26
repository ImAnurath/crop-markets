"""What the cotton analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.crops.cotton.data import LAG
from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import fmt_pct


def cotton_to_yarn_found(flows: pd.DataFrame) -> str | None:
    """The last year's cotton in and yarn out, and whether more yarn was sold than bought."""
    f = flows.dropna(subset=["cotton_in_t", "yarn_in_t", "yarn_out_t"]).sort_values("year")
    if f.empty:
        return None
    last = f.iloc[-1]
    text = an.say("cotton.analyses.cotton_to_yarn", "found", year=int(last["year"]),
                  cotton=ph.fmt_tonnes(last["cotton_in_t"]), yarn=ph.fmt_tonnes(last["yarn_out_t"]),
                  cotton_usd=ph.fmt_price(last["cotton_in_usd_kg"]), yarn_usd=ph.fmt_price(last["yarn_out_usd_kg"]))
    sold_more = f["yarn_out_t"] > f["yarn_in_t"]
    now = bool(sold_more.iloc[-1])
    return text + " " + an.say("cotton.analyses.cotton_to_yarn", "found_sold" if now else "found_bought",
                               bought=ph.fmt_tonnes(last["yarn_in_t"]), n=int((sold_more == now).sum()),
                               years=len(f), first=int(f["year"].iloc[0]))


def duty_found(monthly: pd.DataFrame) -> str | None:
    """Yarn imports in the twelve full months after the extra duty, against the twelve before it and the
    twelve that followed. The month it began in belongs to none. None if a month is missing or the
    figures no longer say "fell, then rose"."""
    m = monthly.set_index("month")["tonnes"]
    before, after, later = (m.reindex(pd.period_range(first, periods=12, freq="M").astype(str)).sum(skipna=False)
                     for first in ("2007-07", "2008-08", "2009-08"))
    if not (after < before and after < later):
        return None
    return an.say("cotton.analyses.cotton_to_yarn", "duty_found", before=ph.fmt_tonnes(before),
                  after=ph.fmt_tonnes(after), later=ph.fmt_tonnes(later), fall=ph.fmt_pct(1 - after / before))


CLOSE = 0.03  # lags whose correlation is this near the best one fit about as well


def import_price_found(fit: pd.DataFrame, prices: pd.DataFrame) -> str:
    """The delays that fit about as well as the best one, and the median gap to the world price of
    ``LAG`` months earlier, which the page's second chart shows."""
    r = fit.set_index("lag")["r"]
    best, near = int(r.idxmax()), r.index[r >= r.max() - CLOSE]
    low, high, gap = int(near.min()), int(near.max()), float(prices["gap"].median())
    key = "found_range" if low < high else "found" if best else "found_same"
    say = "cotton.analyses.import_price"
    return an.say(say, key, low=low, high=high, lag=best, r=an.r_text(r[best]), same=an.r_text(r[0])) + " " + an.say(
        say, "found_below" if gap < 0 else "found_above", gap=fmt_pct(abs(gap), 1))
