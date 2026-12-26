"""What the rice analysis pages found."""

from __future__ import annotations

from html import escape

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import fmt_pct, fmt_tonnes, fmt_usd, month_name

DUTY, KINDS, PADDY = (f"rice.analyses.{name}" for name in ("import_duty", "in_and_out", "paddy_price"))
LINK = 0.4  # below this, a correlation of 20 yearly changes could well be chance


def _rounded(tonnes: float) -> str:
    return fmt_tonnes(round(tonnes, -3))


def season(year: int) -> str:
    return f"{int(year)}/{(int(year) + 1) % 100:02d}"


# The import duty

def import_duty_found(cuts: pd.DataFrame) -> str:
    """Did imports rise during the cuts, and what happened in the month after each ended?"""
    more = (cuts["during_t"] > cuts[["before_t", "after_t"]].max(axis=1)).sum()
    n = len(cuts)
    text = an.say(DUTY, "found_all" if more == n else "found_some", n=n, more=more)
    gain = cuts["during_t"] / cuts["before_t"] - 1
    if gain.min() > 0:
        text += " " + an.say(DUTY, "found_gain", low=fmt_pct(gain.min()), high=fmt_pct(gain.max()))
    if (cuts["change"] < 0).all():
        low, high = sorted(-cuts["change"])[0], sorted(-cuts["change"])[-1]
        text += " " + an.say(DUTY, "found_end", low=fmt_pct(low), high=fmt_pct(high),
                             deep=int(cuts["as_deep"].max()), changes=int(cuts["changes"].iloc[0]))
    return text


def _span(first: str, last: str) -> str:
    """"Jan–Jun 2018": every cut's whole months lie in one calendar year."""
    return f"{month_name(int(first[5:]), short=True)}–{month_name(int(last[5:]), short=True)} {last[:4]}"


def cuts_table_html(cuts: pd.DataFrame) -> str:
    """The cuts as a table: imports in the same months a year before, during the cut and a year after."""
    heads = ("cut", "before", "during", "after")
    head = "".join(f'<th scope="col"{"" if k == "cut" else " class=\"n\""}>{escape(an.say(DUTY, f"col_{k}"))}</th>'
                   for k in heads)
    rows = "".join(
        f"<tr><td>{escape(_span(c.first, c.last))}</td>"
        + "".join(f'<td class="n">{_rounded(v)}</td>' for v in (c.before_t, c.during_t, c.after_t)) + "</tr>"
        for c in cuts.itertuples())
    return (f'<div class="table-wrap" data-scroll-hint="{escape(ph.scroll_hint())}">'
            '<table class="metric" data-quarto-disable-processing="true">'
            f'<caption class="visually-hidden">{escape(an.say(DUTY, "table_title"))}</caption>'
            f"<thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></div>")


# Paddy, rice and what goes out again

def in_and_out_found(kinds: pd.DataFrame) -> str:
    k = kinds.sort_values("year")
    last, share = k.iloc[-1], k["rice_out_t"] / k["rice_in_t"]
    return an.say(KINDS, "found", season=season(last["year"]), rice=_rounded(last["rice_in_t"]),
                  paddy=_rounded(last["paddy_in_t"]), out=_rounded(last["rice_out_t"]),
                  low=fmt_pct(share.min()), high=fmt_pct(share.max()), n=len(k))


def mix_found(kinds: pd.DataFrame) -> str:
    """How much the paddy in the mix moves the import value of all rice together."""
    k = kinds.assign(gap=kinds["all_usd_kg"] / kinds["rice_usd_kg"] - 1).sort_values("year")
    low, high, deep = (k.loc[i] for i in (k["paddy_share"].idxmin(), k["paddy_share"].idxmax(), k["gap"].abs().idxmax()))
    way = "mix_below" if deep["gap"] < 0 else "mix_above"
    return " ".join([
        an.say(KINDS, "mix", low=fmt_pct(low["paddy_share"]), low_season=season(low["year"]),
               high=fmt_pct(high["paddy_share"]), high_season=season(high["year"])),
        an.say(KINDS, way, gap=fmt_pct(abs(deep["gap"])), season=season(deep["year"]),
               last=fmt_pct(abs(k["gap"].iloc[-1])), last_season=season(k["year"].iloc[-1]))])


def shares_found(shares: pd.DataFrame) -> str:
    s = shares.sort_values("year").iloc[-1]
    return an.say(KINDS, "shares", year=int(s["year"]),
                  **{k: fmt_pct(s[k], 1 if s[k] < 0.01 else 0) for k in ("milled", "husked", "paddy", "broken")})


# The farm price of paddy and the Thai price

def link(changes: pd.DataFrame) -> dict:
    """The correlation of the yearly changes, how often both went the same way, and the year that carries the link
    most: the one without which the correlation is lowest."""
    c = changes.dropna(subset=["paddy_change", "thai_change"]).set_index("year")
    without = {year: c.drop(year)["paddy_change"].corr(c.drop(year)["thai_change"]) for year in c.index}
    year = min(without, key=without.get)
    same = (c["paddy_change"] * c["thai_change"] > 0).sum()
    return {"r": c["paddy_change"].corr(c["thai_change"]), "year": int(year), "r_without": without[year],
            "same": int(same), "years": len(c)}


def paddy_price_found(changes: pd.DataFrame) -> str:
    f = link(changes)
    one_year = f["r"] >= LINK > f["r_without"]
    key = "found_one_year" if one_year else "found_link" if f["r_without"] >= LINK else "found_none"
    return " ".join([an.say(PADDY, key, year=f["year"], r=an.r_text(f["r"]), r_without=an.r_text(f["r_without"])),
                     an.say(PADDY, "same_way", same=f["same"], years=f["years"], share=fmt_pct(f["same"] / f["years"]))])


def paddy_range(changes: pd.DataFrame) -> str:
    """The farm price of paddy: its lowest, highest and newest yearly mean."""
    s = changes.sort_values("year").set_index("year")["paddy_usd_kg"]
    years = {"low": s.idxmin(), "high": s.idxmax(), "last": s.index[-1]}
    return an.say(PADDY, "range", **{k: fmt_usd(s[y]) for k, y in years.items()},
                  **{f"{k}_year": int(y) for k, y in years.items()})
