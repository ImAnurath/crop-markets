"""Crop configuration for the portfolio site (read from every ``hazelnut/crops/<crop>/crop.yml``)."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from hazelnut import crops as crop_folders
from hazelnut.site.seasons import check_export_season

REPO_ROOT = Path(__file__).resolve().parents[3]
SITE_DIR = REPO_ROOT / "site"
SITE_URL = "https://imanurath.github.io/crop-markets/"

_STR_KEYS = ("slug", "name", "country")
GROUPS = ("nuts", "cereals", "oils", "fruit", "vegetables", "pulses", "fibre", "spices")
MAX_LAG_MONTHS = 3  # default for max_lag_months
_LIST_KEYS = ("exchanges", "sections", "analyses", "range_currencies")


@dataclass(frozen=True)
class LocalCurrency:
    """The crop country's own currency: button label and its price column in the site data."""

    label: str
    column: str

    @property
    def mom_key(self) -> str:
        """The stats.json key of its month-on-month change: ``"try_kg"`` -> ``"try_mom"``."""
        return self.column.rsplit("_", 1)[0] + "_mom"


@dataclass(frozen=True)
class Photo:
    """The overview's photo (``site/assets/<slug>.jpg``) and its credit."""

    author: str
    licence: str
    licence_url: str
    page: str
    change: str = "photo_cropped"  # core.overview.<change>: what was done to it


@dataclass(frozen=True)
class OutlookWords:
    """Text keys of the outlook pages: the main export (``core.outlook.product.<export>``) and what the
    harvest estimate uses (``<slug>.outlook.<clue>`` if the crop has it, else ``core.outlook.<clue>``)."""

    export: str
    clue: str


@dataclass(frozen=True)
class CropConfig:
    slug: str
    name: str
    country: str
    exchanges: tuple[str, ...]
    sections: tuple[str, ...]
    analyses: tuple[str, ...]
    range_currencies: tuple[str, ...]
    local_currency: LocalCurrency
    group: str = "nuts"
    season_start: int = 9
    # Months that may have no price: every year (off-season), and any before gaps_before.
    gap_months: tuple[int, ...] = ()
    gaps_before: str | None = None
    max_lag_months: int = MAX_LAG_MONTHS
    order: int = 0  # place on the site
    photo: Photo | None = None
    outlook: OutlookWords | None = None
    # "season": exported only in season_months, so its pages compare seasons and forecast no months.
    export_view: str = "month"
    season_months: tuple[int, ...] = ()
    # Trade partners are kept by year, not by month (``fetch.trade.detail: totals``, the default).
    yearly_partners: bool = False
    # Standard analysis pages this crop goes without: {"seasonality": "why"}.
    left_out: Mapping[str, str] = field(default_factory=dict)

    def may_be_unpriced(self, month: pd.Period) -> bool:
        return month.month in self.gap_months or (
            self.gaps_before is not None and month < pd.Period(self.gaps_before, "M"))


def live_crops() -> dict[str, CropConfig]:
    """The crops that have pages: those with an overview section."""
    return {slug: crop for slug, crop in load_crops().items() if "overview" in crop.sections}


def load_crops() -> dict[str, CropConfig]:
    """Every crop's configuration by slug, in the order of the site."""
    return {slug: _crop(slug, entry) for slug, entry in crop_folders.all_settings().items()}


def _words(cls, slug: str, name: str, entry: dict):
    """An optional block of text settings (``photo``, ``outlook``) as its class."""
    if name not in entry:
        return None
    try:
        made = cls(**entry[name])
    except TypeError as exc:
        raise ValueError(f"crop '{slug}' (crop.yml): '{name}': {exc}") from None
    if not all(isinstance(v, str) and v for v in vars(made).values()):
        raise ValueError(f"crop '{slug}' (crop.yml): every '{name}' value must be text")
    return made


def _left_out(key: str, entry: dict) -> dict[str, str]:
    """``left_out``: a standard page may only be missing for a written reason."""
    pages = entry.get("left_out") or {}
    if not isinstance(pages, dict) or not all(isinstance(why, str) and why.strip() for why in pages.values()):
        raise ValueError(f"crop '{key}' (crop.yml): 'left_out' must give a reason for every page")
    if not set(pages) <= {"seasonality", "unusual-months", "outlook"}:
        raise ValueError(f"crop '{key}' (crop.yml): 'left_out' can only name seasonality, unusual-months or outlook")
    if both := set(pages) & set(entry["analyses"]):
        raise ValueError(f"crop '{key}' (crop.yml): {', '.join(sorted(both))} is in 'analyses' and in 'left_out'")
    return pages


def _export_season(key: str, entry: dict) -> dict:
    """``export_view`` and ``season_months``, which come together or not at all."""
    view, months = entry.get("export_view", "month"), entry.get("season_months")
    if view not in ("month", "season"):
        raise ValueError(f"crop '{key}' (crop.yml): 'export_view' must be month or season")
    if view == "month":
        if months is not None:
            raise ValueError(f"crop '{key}' (crop.yml): 'season_months' needs export_view: season")
        return {}
    try:
        check_export_season(months)
    except ValueError as exc:
        raise ValueError(f"crop '{key}' (crop.yml): {exc}") from None
    return {"export_view": view, "season_months": tuple(months)}


def _crop(key: str, entry: dict) -> CropConfig:
    for k in _STR_KEYS + _LIST_KEYS + ("local_currency",):
        if k not in entry:
            raise ValueError(f"crop '{key}' (crop.yml): missing key '{k}'")
    for k in _STR_KEYS:
        if not isinstance(entry[k], str):
            raise ValueError(f"crop '{key}' (crop.yml): '{k}' must be a string")
    for k in _LIST_KEYS:
        if not isinstance(entry[k], list):
            raise ValueError(f"crop '{key}' (crop.yml): '{k}' must be a list")
    local = entry["local_currency"]
    if not (
        isinstance(local, dict)
        and set(local) == {"label", "column"}
        and all(isinstance(v, str) and v for v in local.values())
    ):
        raise ValueError(
            f"crop '{key}' (crop.yml): 'local_currency' must be a mapping with non-empty "
            "string 'label' and 'column'"
        )
    if entry.get("group", "nuts") not in GROUPS:
        raise ValueError(f"crop '{key}' (crop.yml): 'group' must be one of {', '.join(GROUPS)}")
    if entry.get("season_start", 9) not in range(1, 13):
        raise ValueError(f"crop '{key}' (crop.yml): 'season_start' must be a month number")
    trade = (entry.get("fetch") or {}).get("trade")
    return CropConfig(
        slug=entry["slug"],
        name=entry["name"],
        country=entry["country"],
        **{k: tuple(str(v) for v in entry[k]) for k in _LIST_KEYS},
        local_currency=LocalCurrency(label=local["label"], column=local["column"]),
        group=entry.get("group", "nuts"),
        season_start=entry.get("season_start", 9),
        gap_months=tuple(entry.get("gap_months", ())),
        gaps_before=entry.get("gaps_before"),
        max_lag_months=entry.get("max_lag_months", MAX_LAG_MONTHS),
        order=entry["order"],
        photo=_words(Photo, key, "photo", entry),
        outlook=_words(OutlookWords, key, "outlook", entry),
        left_out=_left_out(key, entry),
        **_export_season(key, entry),
        yearly_partners=trade is not None and trade.get("detail", "totals") == "totals",
    )
