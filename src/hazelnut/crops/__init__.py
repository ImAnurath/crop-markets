"""One folder per crop: its settings, texts, data code, own analyses and hand-checked facts.

Shared code finds the folders by itself, so a new crop is a new folder and no edit elsewhere.
A folder is named after the crop's slug with ``_`` for ``-`` and may hold:

    crop.yml              settings, and what the weekly job fetches
    en.yml, tr.yml        texts, under the same full keys as ``site/i18n``
    data.py               the site tables (found by ``hazelnut.site.crops.crop_module``)
    analyses.py           what the crop's own analysis pages say
    events.csv, production.csv, roles.csv    facts copied by hand, each with a source

Nothing here imports a crop's code, so a broken ``data.py`` stops only its own crop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import yaml

SETTINGS = "crop.yml"
TABLES = {  # columns of the hand-copied tables; ``table`` adds the crop
    "events": ("start", "end", "event_key", "source_url"),
    "production": ("year", "production_t", "stage", "source_url"),
    "roles": ("role", "rank", "year", "share", "headline", "source_url"),
}


def _read_settings(folder: Path) -> dict:
    path = folder / SETTINGS
    if not path.is_file():
        raise ValueError(f"{path} is missing")
    try:
        entry = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: not readable as YAML: {exc}") from None
    if not isinstance(entry, dict):
        raise ValueError(f"{path}: expected a mapping of settings")
    slug = entry.get("slug")
    if not isinstance(slug, str) or slug.replace("-", "_") != folder.name:
        raise ValueError(f"{path}: slug {slug!r} does not match its folder '{folder.name}'")
    if type(entry.get("order")) is not int:
        raise ValueError(f"{path}: 'order' must be a whole number")
    return entry


def _all_settings() -> dict[str, tuple[Path, dict]]:
    found = []
    for root in __path__:
        for folder in Path(root).iterdir():
            # Git leaves a folder with only __pycache__ behind when a branch without the crop is checked out.
            if (folder.is_dir() and folder.name[0] not in "_."
                    and any(p.name != "__pycache__" for p in folder.iterdir())):
                found.append((folder, _read_settings(folder)))
    found.sort(key=lambda item: (item[1]["order"], item[1]["slug"]))
    return {entry["slug"]: (folder, entry) for folder, entry in found}


def folders() -> dict[str, Path]:
    """Every crop's folder by slug, in the order of the site (``order``, then slug)."""
    return {slug: folder for slug, (folder, _) in _all_settings().items()}


def all_settings() -> dict[str, dict]:
    """Every crop's parsed ``crop.yml`` by slug, in the order of the site."""
    return {slug: entry for slug, (_, entry) in _all_settings().items()}


def settings(slug: str) -> dict:
    """One crop's parsed ``crop.yml``."""
    try:
        return all_settings()[slug]
    except KeyError:
        raise ValueError(f"unknown crop: {slug!r}") from None


def table(name: str, slug: str | None = None) -> pd.DataFrame:
    """Every crop's ``<name>.csv`` (or only ``slug``'s) joined, with a ``crop`` column first."""
    columns = TABLES[name]
    frames = []
    for crop, folder in folders().items():
        path = folder / f"{name}.csv"
        if slug in (None, crop) and path.is_file():
            df = pd.read_csv(path)
            if missing := [c for c in columns if c not in df]:
                raise ValueError(f"{path}: missing column(s) {', '.join(missing)}")
            frames.append(df.assign(crop=crop)[["crop", *columns]])
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["crop", *columns])


# --- what the weekly job fetches (``fetch:`` in crop.yml) ------------------------------------

@dataclass(frozen=True)
class WorldSeries:
    """One world price: where it comes from, and what it is quoted in once stored."""
    source: str           # fpma, ec_olive, ec_cereal, imf or worldbank
    id: str               # FPMA uuid, IMF indicator, World Bank column title, "market|product" (ec_olive)
                          # or "country code|market|product|stage" (ec_cereal)
    currency: str = "USD"
    unit: str = "kg"
    per_kg: float = 1     # imf only: the published figure is divided by this (1000 for a price per tonne,
                          # 45.359237 for US cents per pound)


@dataclass(frozen=True)
class CropSpec:
    slug: str
    tobb: dict[str, tuple[int, tuple[int, ...]]] = field(default_factory=dict)  # product -> (ana_kod, alt_kod list)
    comtrade: tuple[str, ...] = ()                                              # HS codes
    world: dict[str, WorldSeries] = field(default_factory=dict)                 # series -> source, id, ...
    weather: dict[str, tuple[float, float]] = field(default_factory=dict)       # place -> (latitude, longitude)
    flows: str = "M,X"                                                          # imports and exports
    trade_start: str = "2005-01"
    detail: str = "totals"                                                      # stored months: "countries", or only the world's "totals"
    izmir: dict[str, list[str]] = field(default_factory=dict)                   # product -> names on the İzmir market
    farm: dict[str, str] = field(default_factory=dict)                          # product -> TÜİK name, imported by hand
    faostat: tuple[str, ...] = ()                                               # FAOSTAT names whose harvests are kept
    ranks: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)  # role -> (flow, HS codes)


def _codes(slug: str, codes: list) -> tuple[str, ...]:
    """HS codes as text: unquoted, YAML may read 0802 as a number and lose the zero."""
    if not all(isinstance(code, str) for code in codes):
        raise ValueError(f"{folders()[slug] / SETTINGS}: quote the HS codes {codes}")
    return tuple(codes)


def _detail(slug: str, detail: str) -> str:
    if detail not in ("countries", "totals"):
        raise ValueError(f"{folders()[slug] / SETTINGS}: trade detail {detail!r} is not countries or totals")
    return detail


def _world(slug: str, name: str, entry: dict) -> WorldSeries:
    try:
        return WorldSeries(**entry)
    except TypeError as exc:
        raise ValueError(f"{folders()[slug] / SETTINGS}: world series {name!r}: {exc}") from None


def _spec(slug: str, fetch: dict) -> CropSpec:
    trade = fetch.get("trade", {})
    return CropSpec(
        slug=slug,
        tobb={product: (p["group"], tuple(p["codes"])) for product, p in fetch.get("tobb", {}).items()},
        comtrade=_codes(slug, trade.get("codes", [])),
        world={name: _world(slug, name, entry) for name, entry in fetch.get("world", {}).items()},
        weather={place: (lat, lon) for place, (lat, lon) in fetch.get("weather", {}).items()},
        flows=trade.get("flows", CropSpec.flows),
        trade_start=trade.get("start", CropSpec.trade_start),
        detail=_detail(slug, trade.get("detail", CropSpec.detail)),
        izmir=fetch.get("izmir", {}),
        farm=fetch.get("farm", {}),
        faostat=tuple(fetch.get("faostat", [])),
        ranks={role: (r["flow"], _codes(slug, r["codes"])) for role, r in fetch.get("ranks", {}).items()},
    )


def fetch_specs() -> dict[str, CropSpec]:
    """What to fetch for every crop, by slug."""
    return {slug: _spec(slug, entry.get("fetch") or {}) for slug, entry in all_settings().items()}
