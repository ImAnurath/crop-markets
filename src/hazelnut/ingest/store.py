"""The history store: data/store/<source>/<crop>/<year>.csv, committed to git.

Fresh rows replace whole stored months. A month that comes back with clearly fewer rows than
the stored copy is treated as a broken reply, and the stored copy stays.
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
    frames = [pd.read_csv(f, dtype=TEXT_COLUMNS, float_precision="round_trip")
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


def upsert(source: str, crop: str, fresh: pd.DataFrame, keys: list[str],
           root: Path = STORE) -> UpsertResult:
    """Merge fresh rows into the store, month by month."""
    result = UpsertResult()
    if fresh.empty:
        return result
    if fresh.duplicated(keys).any():
        raise ValueError(f"{source}/{crop}: duplicate keys in the fresh rows")

    fresh = _as_text(fresh)
    for year, new in fresh.groupby(fresh["date"].str[:4]):
        path = root / source / crop / f"{year}.csv"
        old = pd.read_csv(path, dtype=str, keep_default_na=False) if path.exists() else new.iloc[:0]
        old_months, new_months = old["date"].str[:7], new["date"].str[:7]
        stored = old_months.value_counts()
        take = []
        for month, count in new_months.value_counts().sort_index().items():
            if month not in stored:
                result.added.append(month)
            elif count < stored[month] * (1 - MAX_ROW_DROP):
                result.kept.append(month)
                continue
            else:
                result.replaced.append(month)
            take.append(month)
        if take:
            merged = pd.concat([old[~old_months.isin(take)], new[new_months.isin(take)]])
            _write(merged.sort_values(keys, kind="stable"), path)
    return result
