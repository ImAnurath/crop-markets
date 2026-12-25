"""Finds a crop's data module: ``hazelnut.crops.<crop>.data``, imported only when asked for."""
from __future__ import annotations

from importlib import import_module
from types import ModuleType


def crop_module(slug: str) -> ModuleType:
    name = f"hazelnut.crops.{slug.replace('-', '_')}.data"
    try:
        return import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name and name.startswith(exc.name):  # the crop itself, not something it imports
            raise ValueError(f"unknown crop: {slug!r}") from None
        raise
