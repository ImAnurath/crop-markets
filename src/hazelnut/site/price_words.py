"""What a crop's headline price is called on its pages: an exchange, wholesale or world price, or an
export or import value, which is never called a price."""

from __future__ import annotations

from hazelnut.site import i18n
from hazelnut.site.crops import crop_module
from hazelnut.site.i18n import has, t

VALUE_FLOWS = {"export_value": "export", "import_value": "import"}  # trade value divided by weight


def price_kind(slug: str) -> str:
    """The ``TableSpec.price`` of a crop; hazelnut, which has no spec, is priced at its exchanges."""
    return getattr(getattr(crop_module(slug), "SPEC", None), "price", "exchange")


def words(key: str, kind: str, **values) -> str:
    """The text ``key``. An export or import value has its own wording where one exists
    (``<key>_value``, with the value's name in ``{value}``)."""
    if kind in VALUE_FLOWS and has(f"{key}_value"):
        return i18n.upper_first(t(f"{key}_value", value=t(f"core.price.{kind}.name"), **values))
    return t(key, **values)


def exchange_words(key: str, crop, **values) -> str:
    """The text ``key``. A crop with a single exchange has its own wording where one exists
    (``<key>_one``, with the exchange in ``{exchange}``)."""
    if crop is not None and len(crop.exchanges) == 1 and has(f"{key}_one"):
        return t(f"{key}_one", exchange=crop.exchanges[0], **values)
    return t(key, **values)


def line_name(spec) -> str:
    """The headline price's name in a chart legend, the explorer and the workbook."""
    return t(f"crop_data.series.{spec.headline}" if spec.price == "world" else f"core.price.{spec.price}.local_name")


def farm_name(product: str) -> str:
    """The farm price's name. Where farmers sell something else than the headline price is for (fresh
    apricots, seed cotton, paddy), the crop names it: ``crop_data.series.farm_<product>``."""
    own = f"crop_data.series.farm_{product}"
    return t(own) if has(own) else t("core.price.farm.local_name")


def what_it_is(kind: str) -> str:
    """One or two plain sentences on what the price is; "" for an exchange price."""
    return t(f"core.price.{kind}.what") if kind != "exchange" else ""


def chart_foot(spec, farm_month: str | None = None, crop=None) -> str:
    """The note under the price chart: what each line is. ``farm_month`` is the farm price's last month.
    A crop can add a note of its own: ``<slug>.dashboard.price_note``."""
    others = []
    if spec.world_series:
        others.append(t("core.price.dotted", world=t(f"crop_data.series.{spec.world_series}")))
    if farm_month:
        others.append(t("core.price.farm.foot", farm=farm_name(spec.farm), month=i18n.month_label(farm_month)))
    text = exchange_words(f"core.price.{spec.price}.foot", crop, series=line_name(spec), tonnes=i18n.fmt_number(spec.min_tonnes, 0),
             others=" ".join(others))
    if crop is not None and has(own := f"{crop.slug}.dashboard.price_note"):
        text += " " + t(own)
    return " ".join(text.split())
