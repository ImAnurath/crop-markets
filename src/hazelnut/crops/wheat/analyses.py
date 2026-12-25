"""What the wheat and flour analysis pages found."""

from __future__ import annotations

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import page_helpers as ph
from hazelnut.site.i18n import month_label, t


def price_gap_found(premium: pd.DataFrame) -> str | None:
    p = premium.dropna(subset=["ratio"]).sort_values("month")
    yearly = p.groupby(p["month"].astype(str).str[:4])["ratio"].agg(["mean", "count"])
    yearly = yearly.loc[yearly["count"] >= an.FULL_YEAR, "mean"]
    if yearly.empty:
        return None
    side = lambda ratio: t("core.above" if ratio >= 1 else "core.below", gap=ph.fmt_pct(abs(ratio - 1)))  # noqa: E731
    last = float(p["ratio"].iloc[-1])
    return an.say("wheat.analyses.price_gap", "found_more" if last >= 1 else "found_less",
                  month=month_label(p["month"].iloc[-1]), gap=ph.fmt_pct(abs(last - 1)),
                  low=side(yearly.min()), low_year=yearly.idxmin(), high=side(yearly.max()), high_year=yearly.idxmax())


def grain_to_flour_found(milling: pd.DataFrame) -> str | None:
    d = milling.dropna(subset=["wheat_import_t", "flour_wheat_equiv_t"])
    if d.empty:
        return None
    row = d.sort_values("year").iloc[-1]
    return an.say("wheat.analyses.grain_to_flour", "found", year=int(row["year"]),
                  imported=ph.fmt_tonnes(row["wheat_import_t"]), equivalent=ph.fmt_tonnes(row["flour_wheat_equiv_t"]),
                  share=ph.fmt_pct(row["flour_wheat_equiv_t"] / row["wheat_import_t"]))


def rain_found(d: pd.DataFrame) -> str | None:
    d = d.dropna(subset=["rain_mm", "yield_vs_trend"])
    if len(d) < 5:
        return None
    r = float(d["rain_mm"].corr(d["yield_vs_trend"]))
    return an.say("wheat.analyses.rain", "found" if r > 0 else "found_not", part=ph.fmt_pct(r * r), n=len(d),
                  r=an.r_text(r))
