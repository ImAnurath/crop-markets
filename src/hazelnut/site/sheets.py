"""A crop's workbook sheets, notes and source credits in the active language.

Crop modules keep only the structure (which file, which columns, which number format). The words
are read from ``site/i18n`` every time they are asked for, so they follow ``i18n.LANG``.
"""

from __future__ import annotations

from collections.abc import Mapping

from hazelnut.site.i18n import has, t

# sheet key -> (csv name, {column: Excel number format or None})
Layout = Mapping[str, tuple[str, Mapping[str, str | None]]]


def sheet_name(prefix: str, key: str) -> str:
    return t(f"{prefix}.sheet.{key}.name")


def named_sheets(prefix: str, layout: Layout) -> dict[str, tuple[str, dict]]:
    """{sheet name: (csv name, {column: (header, number format or None)})}, in workbook order."""
    return {sheet_name(prefix, key): (csv, {c: (t(f"{prefix}.column.{c}"), fmt) for c, fmt in cols.items()})
            for key, (csv, cols) in layout.items()}


def notes(prefix: str, layout: Layout) -> dict[str, str]:
    return {sheet_name(prefix, key): t(f"{prefix}.sheet.{key}.note") for key in layout}


def sources(prefix: str, urls: Mapping[str, str]) -> list[tuple[str, str, str, str]]:
    """(provider, what we use, URL, credit and terms) per source."""
    return [(t(f"{prefix}.source.{key}.name"), t(f"{prefix}.source.{key}.what"), url,
             t(f"{prefix}.source.{key}.terms")) for key, url in urls.items()]


def word(prefix: str, kind: str, code: str) -> str:
    """A data code (a product, a flow, a price series) in words; without an entry it stays as it is."""
    key = f"{prefix}.{kind}.{code}"
    return t(key) if has(key) else code
