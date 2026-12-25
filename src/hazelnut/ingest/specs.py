"""What to fetch for each crop: exchange codes, trade codes, world price series, weather points."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CropSpec:
    slug: str
    tobb: dict[str, tuple[int, tuple[int, ...]]]  # product -> (ana_kod, alt_kod list)
    comtrade: tuple[str, ...]                     # HS codes
    fpma: dict[str, str]                          # series -> FAO FPMA id
    weather: dict[str, tuple[float, float]]       # place -> (latitude, longitude)
    flows: str = "M,X"                            # imports and exports
    trade_start: str = "2005-01"
    detail: str = "totals"                        # stored months: "countries", or only the world's "totals"


SPECS = {
    # Hazelnut's other sources are fetched by scripts/fetch_raw.py.
    "hazelnut": CropSpec(slug="hazelnut", tobb={}, comtrade=("080221", "080222"), fpma={}, weather={},
                         flows="X", trade_start="2000-01", detail="countries"),
    "wheat": CropSpec(
        slug="wheat",
        detail="countries",
        # Every milling grade. Feed and off-spec wheat (824, 825, 831) are left out.
        tobb={"bread": (1, (*range(808, 824), 835, 836, 837)), "durum": (1, (807,))},
        comtrade=("1001", "1101"),
        fpma={"russia_fob": "9af3d755-75c1-4c9f-9593-3667f1b5bf8c",
              "flour_retail_tr": "8d36be07-9740-4eb0-b367-9ae4a7e2c083"},
        weather={"konya": (37.87, 32.48), "polatli": (39.58, 32.15), "eskisehir": (39.78, 30.52),
                 "sanliurfa": (37.16, 38.79), "edirne": (41.68, 26.56), "corum": (40.55, 34.95)},
    ),
    "olive-oil": CropSpec(
        slug="olive-oil",
        detail="countries",
        tobb={"extra_virgin": (6, (603,)), "crude": (6, (501,)), "edible": (6, (502,))},
        comtrade=("1509",),
        fpma={},
        weather={},
    ),
    "sunflower": CropSpec(
        slug="sunflower",
        detail="countries",
        tobb={"oilseed": (4, (602,))},
        comtrade=("1206", "151211", "151219"),
        fpma={"eu_seed": "35c70575-f1e9-4859-adec-31c39548447f",
              "nwe_oil": "a8138ffa-bda2-4503-9d83-dbc4d3b998ad",
              "oil_retail_tr": "cd59d5eb-61ad-43dc-8113-34b79149f518"},
        weather={},
    ),
}
