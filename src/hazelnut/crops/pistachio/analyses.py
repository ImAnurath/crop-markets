"""What the pistachio analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label

YEARS, NUTS = "pistachio.analyses.good_and_bad_years", "pistachio.analyses.imported_nuts"
MIN_MONTHS = 6  # a comparison of the months after an event needs this many
JUMP = 0.1  # smaller changes are not called a jump


def _link(years: pd.DataFrame, column: str, sign: int) -> tuple[str, float, int]:
    """(strength, correlation, seasons) of a yearly change with the harvest's. A link against the
    expected ``sign`` is none."""
    d = years.dropna(subset=["harvest_change", column])
    r = float(d["harvest_change"].corr(d[column]))
    return ("none" if pd.isna(r) or r * sign <= 0 else an.strength(r)), r, len(d)


def years_found(years: pd.DataFrame) -> str | None:
    """Whether good and bad harvests take turns, then what the exports and the farm price did."""
    turns = float(years["harvest_change"].autocorr(lag=1))
    if pd.isna(turns):
        return None
    parts = [an.say(YEARS, "found_cycle" if turns <= -0.5 else "found_no_cycle", r=an.r_text(turns))]
    for name, sign in (("export", 1), ("farm", -1)):
        how, r, n = _link(years, f"{name}_change", sign)
        if n >= ph.MIN_SEASONS:
            parts.append(an.say(YEARS, f"{name}_{how}", r=an.r_text(r), n=n))
    return " ".join(parts)


def nuts_found(balance: pd.DataFrame) -> str | None:
    """The latest year's ceiling on imported nuts in the exports."""
    if balance.empty:
        return None
    row = balance.sort_values("year").iloc[-1]
    return an.say(NUTS, "found_all" if row["ceiling"] >= 0.995 else "found", year=int(row["year"]),
                  ceiling=ph.fmt_pct(row["ceiling"]), imported=ph.fmt_tonnes(row["imported_t"]),
                  exported=ph.fmt_tonnes(row["exported_t"]))


def kernels_text(kernels: pd.DataFrame) -> str | None:
    """The latest month with both a Turkish price and an export value."""
    d = kernels.dropna(subset=["exchange_usd", "export_usd"]).sort_values("month")
    if d.empty:
        return None
    row = d.iloc[-1]
    return an.say(NUTS, "price_sub", month=month_label(row["month"]), exchange=ph.fmt_price(row["exchange_usd"]),
                  export=ph.fmt_price(row["export_usd"]))


def imports_after(imports: pd.DataFrame, day: str) -> tuple[int, float] | None:
    """(months, change) of the imports in the full months after ``day``, at most 12, against the same
    months a year before."""
    s = pd.Series(imports["import_t"].to_numpy(dtype=float), index=pd.PeriodIndex(imports["month"].astype(str), freq="M"))
    after = s.loc[pd.Period(day[:7], freq="M") + 1:].iloc[:12]
    before = s.reindex(after.index - 12)
    if len(after) < MIN_MONTHS or after.isna().any() or before.isna().any() or before.sum() <= 0:
        return None
    return len(after), float(after.sum() / before.sum() - 1)


def imports_text(imports: pd.DataFrame, day: str) -> str | None:
    found = imports_after(imports, day)
    if found is None:
        return None
    months, change = found
    return an.say(NUTS, "imports_up" if change >= JUMP else "imports_flat", n=months,
                  change=i18n.fmt_pct(change, 0, signed=True))
