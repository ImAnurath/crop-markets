"""What the maize analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label, t

SAME_MONTHS = (5, 6, 7)  # months a quota has covered in full
JUMP = ("2023-08", "2023-12")
EARLY = (1, 2, 3)  # months in which no quota was open for half the month
DUTY = "maize.analyses.duty"


def _millions(tonnes: float) -> str:
    return i18n.fmt_number(tonnes / 1e6, 2)


def _list(items: list) -> str:
    said = [str(v) for v in items]
    return an.say(DUTY, "list_and").join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)


def _in(year) -> str:
    """A year as "in 2023" ends: Turkish says it with an ending (2023'te, 2026'da), English with none."""
    if i18n.LANG != "tr":
        return str(year)
    n = int(year)
    return f"{n}'" + {3: "te", 4: "te", 5: "te", 6: "da", 9: "da"}.get(n % 10, "da" if n in (2010, 2030) else "de")


def _with_years(duty: pd.DataFrame) -> pd.DataFrame:
    months = duty["month"].astype(str)
    d = duty.assign(year=months.str[:4].astype(int), mm=months.str[5:7].astype(int))
    return d[d["year"] >= 2024].dropna(subset=["imported_t", "rule"])


def may_to_july(duty: pd.DataFrame) -> tuple[list, list]:
    """Imports of May to July by year: the years under the full duty and those with a quota, 2024 on.
    2023 is left out: the duty began in that May. So is a year with a missing month or a mix of rules."""
    d = _with_years(duty)
    d = d[d["mm"].isin(SAME_MONTHS)]
    full, quota = [], []
    for year, g in d.groupby("year"):
        if len(g) == len(SAME_MONTHS) and g["rule"].nunique() == 1:
            (quota if g["rule"].iloc[0] == "quota" else full).append((int(year), float(g["imported_t"].sum())))
    return full, quota


def high_without_quota(duty: pd.DataFrame) -> int | None:
    """The newest year, if its January to March imports, with no quota open, were above those of the years before."""
    d = _with_years(duty)
    d = d[d["mm"].isin(EARLY) & (d["rule"] == "full")].groupby("year")["imported_t"].agg(["sum", "count"])
    totals = d.loc[d["count"] == len(EARLY), "sum"]
    return int(totals.index[-1]) if len(totals) > 1 and totals.iloc[-1] > totals.iloc[:-1].max() else None


def duty_found(duty: pd.DataFrame) -> str | None:
    full, quota = may_to_july(duty)
    if not full or not quota:
        return None
    more, early = min(v for _, v in quota) > max(v for _, v in full), high_without_quota(duty)
    answer = "found_mixed" if not more else "found_unclear" if early else "found_more"
    fields = {}
    for name, items in (("full", full), ("quota", quota)):
        years = [y for y, _ in items]
        fields |= {name: _list([_millions(v) for _, v in items]), f"{name}_years": _list([*years[:-1], _in(years[-1])])}
    text = f"{an.say(DUTY, answer)} {an.say(DUTY, 'found', **fields)}"
    return f"{text} {an.say(DUTY, 'early', year=early)}" if more and early else text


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

    def side(r: float) -> str:
        if i18n.LANG == "tr":  # "+%26", not "%26 üzerinde": the sentence speaks of the gap itself
            return i18n.fmt_pct(r - 1, signed=True)
        return t("core.above" if r >= 1 else "core.below", gap=ph.fmt_pct(abs(r - 1)))

    last = float(p["ratio"].iloc[-1])
    return an.say("maize.analyses.price_gap", "found_more" if last >= 1 else "found_less",
                  month=month_label(p["month"].iloc[-1]), gap=ph.fmt_pct(abs(last - 1)),
                  low=side(yearly.min()), low_year=_in(yearly.idxmin()),
                  high=side(yearly.max()), high_year=_in(yearly.idxmax()))
