"""The history store: data/store/<source>/<crop>/<year>.csv, committed to git.

Fresh rows replace whole stored months. A month (or one code's rows in it) that comes back empty
or with clearly fewer rows than the stored copy is treated as a broken reply, and the stored
copy stays.
"""

import io
import os
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[3]
STORE = REPO_ROOT / "data" / "store"
MAX_ROW_DROP = 0.10
# Codes, not numbers: 080221 must keep its leading zero.
TEXT_COLUMNS = {"date": str, "code": str, "hs_code": str}


@dataclass
class UpsertResult:
    replaced: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


def _files(source: str, crop: str, root: Path) -> list[Path]:
    return sorted((root / source / crop).glob("[0-9][0-9][0-9][0-9].csv"))


def read(source: str, crop: str, root: Path = STORE) -> pd.DataFrame:
    """Everything stored for one source and crop; an empty frame if there is nothing."""
    frames = [pd.read_csv(f, dtype=TEXT_COLUMNS)
              for f in _files(source, crop, root)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _as_text(df: pd.DataFrame) -> pd.DataFrame:
    """The frame as it will look in the file, so untouched rows are rewritten byte for byte."""
    return pd.read_csv(io.StringIO(df.to_csv(index=False)), dtype=str, keep_default_na=False)


def _write(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(df.to_csv(index=False, lineterminator="\n").encode("utf-8"))
    os.replace(tmp, path)


def replace_all(source: str, crop: str, rows: pd.DataFrame, keys: list[str], root: Path = STORE) -> None:
    """Rewrite a crop's stored years with ``rows``, without the checks for broken replies. Only for a
    deliberate change of the whole history (scripts/trim_trade.py); fetched rows go through ``upsert``."""
    text = _as_text(rows)
    for year, part in text.groupby(text["date"].str[:4]):
        _write(part.sort_values(keys, kind="stable"), root / source / crop / f"{year}.csv")


def _groups(df: pd.DataFrame, by: list[str]) -> pd.Series:
    """Each row's month, followed by its values in the ``by`` columns: "2025-01 durum 821"."""
    out = df["date"].str[:7]
    for column in by:
        out = out + " " + df[column]
    return out


def _broken(stored: int, fresh: int) -> bool:
    """One row less can be a correction; nothing at all, or a tenth less, is a broken reply."""
    return fresh == 0 or (stored - fresh > 1 and fresh < stored * (1 - MAX_ROW_DROP))


def upsert(source: str, crop: str, fresh: pd.DataFrame, keys: list[str], root: Path = STORE, *,
           by: list[str] = (), asked: tuple[str, str] | None = None) -> UpsertResult:
    """Merge fresh rows into the store, month by month.

    ``by`` names the key columns the source was asked for one at a time: each such group is
    checked on its own, because one empty reply hides among the others. ``asked`` is the first
    and last month requested, so stored months that did not come back are reported as kept."""
    result = UpsertResult()
    if len(fresh) and fresh.duplicated(keys).any():
        raise ValueError(f"{source}/{crop}: duplicate keys in the fresh rows")

    years = set(fresh["date"].str[:4]) if len(fresh) else set()
    if asked:
        years |= {f.stem for f in _files(source, crop, root) if asked[0][:4] <= f.stem <= asked[1][:4]}
    text = _as_text(fresh) if len(fresh) else None
    for year in sorted(years):
        path = root / source / crop / f"{year}.csv"
        old = pd.read_csv(path, dtype=str, keep_default_na=False) if path.exists() else text.iloc[:0]
        new = old.iloc[:0] if text is None else text[text["date"].str[:4] == year]
        old_months, new_months = old["date"].str[:7], new["date"].str[:7]
        old_groups, new_groups = _groups(old, by), _groups(new, by)

        due = old_months.isin(new_months)
        if asked:
            due |= old_months.between(*asked)
        counts = new_groups.value_counts()
        kept = [g for g, n in old_groups[due].value_counts().sort_index().items() if _broken(n, counts.get(g, 0))]
        result.kept += kept

        take = new[~new_groups.isin(kept)]
        if take.empty:
            continue
        for month in sorted(set(take["date"].str[:7])):
            (result.replaced if (old_months == month).any() else result.added).append(month)
        merged = pd.concat([old[~old_months.isin(new_months) | old_groups.isin(kept)], take])
        _write(merged.sort_values(keys, kind="stable"), path)
    return result
