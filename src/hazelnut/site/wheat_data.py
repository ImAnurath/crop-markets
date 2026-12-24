"""Wheat and flour: what its site tables are built from."""

from __future__ import annotations

from hazelnut.site import crop_tables as ct
from hazelnut.site.config import load_crops

CROP = load_crops()["wheat"]
SPEC = ct.TableSpec(
    headline="bread",
    products={"1001": "wheat", "1101": "flour"},
    top_export="flour",
    top_import="wheat",
    world_series="russia_fob",
    fao_item="Wheat",
)

INPUT_FILES = ct.INPUT_FILES
CORE_OUTPUTS = ct.CORE_OUTPUTS
PRICE_COLUMNS = ct.PRICE_COLUMNS
STATS_CROP_TABLE, STATS_CROP_COL = "production_by_year", "production_t"
load_store = ct.load_store
quality = ct.quality

BUILDERS = ct.core_builders(CROP, SPEC)
AS_OF = ct.as_of_overrides(SPEC)
