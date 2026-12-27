"""What the walnut analysis pages found."""

from __future__ import annotations

from html import escape

import pandas as pd

from hazelnut.site import analyses as an
from hazelnut.site import i18n
from hazelnut.site import page_helpers as ph

POOR = -0.05  # a harvest that fell by more than this counts as a poor one
FLOOR = 3.5  # dollars per kg: the lowest value the rate was charged on, USDA reports TU2021-0003 and October 2022


def _season(year: int) -> str:
    return f"{year}/{(year + 1) % 100:02d}"


def import_share(harvest: float, imported: float) -> float:
    return imported / (harvest + imported)


def home_found(supply: pd.DataFrame) -> str | None:
    """The imported share of the newest season by both harvest counts; by the official one alone where USDA's is missing."""
    s = supply.sort_values("year")
    if len(s) < 2:
        return None
    last, before = s.iloc[-1], s.iloc[-2]
    say = lambda key, **values: an.say("walnut.analyses.home_or_imported", key, **values)  # noqa: E731
    share = lambda row, count: ph.fmt_pct(import_share(row[count], row["imported_t"]))  # noqa: E731
    known = {"season": _season(int(last["year"])), "harvest": ph.fmt_tonnes(last["harvest_t"]), "official": share(last, "harvest_t")}
    if last[["usda_t"]].isna().any() or pd.isna(before["usda_t"]):
        return say("found_official", **known)
    return say("found", **known, usda=share(last, "usda_t"), usda_t=ph.fmt_tonnes(last["usda_t"]),
               official_before=share(before, "harvest_t"), usda_before=share(before, "usda_t"))


def counts_sub(supply: pd.DataFrame) -> str:
    ratio = (supply["harvest_t"] / supply["usda_t"]).dropna()
    return an.say("walnut.analyses.home_or_imported", "counts_sub", low=f"{ratio.min():.0f}", high=f"{ratio.max():.0f}")


def share_range(harvest: float, imported: float, exported: float) -> tuple[float, float]:
    """The imported share of what stays in the country: if all exports were imported walnuts, and if none were."""
    stays = harvest + imported - exported
    return max(imported - exported, 0.0) / stays, min(imported / stays, 1.0)


def exports_note(supply: pd.DataFrame) -> str:
    last = supply.sort_values("year").iloc[-1]
    bounds = lambda count: [ph.fmt_pct(v) for v in share_range(last[count], last["imported_t"], last["exported_t"])]  # noqa: E731
    known = {"season": _season(int(last["year"])), "exported": ph.fmt_tonnes(last["exported_t"])}
    known |= dict(zip(("low", "high"), bounds("harvest_t")))
    if pd.isna(last["usda_t"]):
        return an.say("walnut.analyses.home_or_imported", "exports_official", **known)
    return an.say("walnut.analyses.home_or_imported", "exports", **known, **dict(zip(("usda_low", "usda_high"), bounds("usda_t"))))


def poor_years(supply: pd.DataFrame) -> list[int]:
    return supply.loc[supply["harvest_change"] < POOR, "year"].astype(int).tolist()


def frost_found(supply: pd.DataFrame, year: int = 2025) -> str | None:
    """The season after the frost, then every earlier poor harvest and the largest rise of imports without one."""
    s = supply.sort_values("year").set_index("year")
    if year not in s.index or year - 1 not in s.index:
        return None
    say = lambda key, **values: an.say("walnut.analyses.frost_2025", key, **values)  # noqa: E731
    now, before = s.loc[year], s.loc[year - 1]
    extra = now["imported_t"] - before["imported_t"]
    known = {"fall": ph.fmt_pct(-now["harvest_change"]), "harvest": ph.fmt_tonnes(now["harvest_t"]), "season": _season(year),
             "change": ph.fmt_pct(abs(now["import_change"]))}
    if extra > 0:
        out = [say("found_up", **known, cover=ph.fmt_pct(extra / (before["harvest_t"] - now["harvest_t"])))]
    else:
        out = [say("found_down", **known)]
    signed = lambda v: i18n.fmt_pct(v, 0, signed=True)  # noqa: E731
    earlier = [y for y in poor_years(supply) if y < year]
    if earlier:
        out.append(say("earlier", list="; ".join(
            say("earlier_item", season=_season(y), harvest=signed(s.loc[y, "harvest_change"]), imports=signed(s.loc[y, "import_change"]))
            for y in earlier)))
    top = s["import_change"].idxmax()
    if top not in poor_years(supply):
        out.append(say("larger", imports=signed(s.loc[top, "import_change"]), season=_season(int(top))))
    return " ".join(out)


def charge(rate: float, levy: float, value: float, floor: float = 0.0) -> float:
    """The duty as a share of the value: rate + levy (dollars per tonne) / value (dollars per kg). With a ``floor`` the
    rate is charged on at least that many dollars per kg."""
    return (rate * max(value, floor) + levy / 1000) / value


def value_now(duty: pd.DataFrame) -> float:
    """The mean import value of the last 12 months, dollars per kg."""
    return float(duty.sort_values("month")["usd_kg"].dropna().tail(12).mean())


def duty_found(duty: pd.DataFrame, steps: pd.DataFrame) -> str:
    value, s = value_now(duty), steps.set_index("full_month").sort_index()
    now, old = s.iloc[-1], s.loc["2021-08"]
    say = lambda key, lowest, **more: an.say(  # noqa: E731
        "walnut.analyses.import_duty", key, now=ph.fmt_pct(charge(now["rate"], now["levy"], value, lowest)),
        old=ph.fmt_pct(charge(old["rate"], old["levy"], value, lowest)), **more)
    text = say("found", 0.0, value=ph.fmt_price(value), month=i18n.month_label(duty["month"].max()))
    return text if value >= FLOOR else f'{text} {say("found_floor", FLOOR, floor=i18n.fmt_number(FLOOR, 2))}'


def steps_html(duty: pd.DataFrame, steps: pd.DataFrame) -> str:
    """The rules as a table, the newest first. A levy in euros gets no share of the dollar value."""
    say = lambda key: escape(an.say("walnut.analyses.import_duty", key))  # noqa: E731
    value = value_now(duty)
    rows = []
    for r in steps.sort_values("start", ascending=False).itertuples():
        levy = i18n.fmt_usd(r.levy, 0) if r.levy else "–"
        levy = levy.replace("$", "€") if r.currency == "EUR" else levy
        share = ph.fmt_pct(charge(r.rate, r.levy, value)) if r.currency == "USD" else "–"
        rows.append(f'<tr><td><a href="{escape(r.source_url)}">{escape(an._date(r.start))}</a></td><td class="n">{ph.fmt_pct(r.rate)}</td>'
                    f'<td class="n">{levy}</td><td class="n">{share}</td></tr>')
    head = f'<tr><th scope="col">{say("col_start")}</th>' + "".join(
        f'<th class="n" scope="col">{say(c)}</th>' for c in ("col_rate", "col_levy", "col_share")) + "</tr>"
    return (f'<div class="table-wrap" data-scroll-hint="{escape(ph.scroll_hint())}">'
            '<table class="metric" data-quarto-disable-processing="true">'
            f'<caption class="visually-hidden">{say("steps_title")}</caption>'
            f"<thead>{head}</thead><tbody>{''.join(rows)}</tbody></table></div>")
