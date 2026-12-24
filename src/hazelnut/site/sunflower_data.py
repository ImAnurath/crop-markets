"""Sunflower seed and oil: what its site tables are built from."""

from __future__ import annotations

from hazelnut.site import crop_tables as ct
from hazelnut.site.config import load_crops

CROP = load_crops()["sunflower"]
SPEC = ct.TableSpec(
    headline="oilseed",
    # 1512 also covers cottonseed oil, so the two six-digit codes are used (they include safflower).
    products={"1206": "seed", "151211": "oil", "151219": "oil"},
    top_export="oil",
    top_import="oil",
    world_series="eu_seed",
    fao_item="Sunflower seed",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality

BUILDERS = ct.core_builders(CROP, SPEC)
AS_OF = ct.as_of_overrides(SPEC)
