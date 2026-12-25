"""Write a crop's standard pages: overview, dashboard, explorer and the shared analyses.

Usage:
    python scripts/new_crop.py black-fig    # writes site/black-fig/

Reads the crop's folder in src/hazelnut/crops/: the exchanges in crop.yml, and two texts in each
language, <slug>.page.name (starts a title: "Wheat and flour") and <slug>.page.thing (inside a
sentence: "wheat and flour"). Analyses only this crop has are written by hand. A page that is
already there is never overwritten: the script stops before it writes anything.
"""

import argparse
import sys
from pathlib import Path

from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.crop_tables import exchange_slug

# page: (title, Turkish title, description, Turkish description)
PAGES = {
    "index": (
        "{name} overview", "{name}: genel bakış",
        "Turkish {thing} market: exchange prices, trade, production and what drives them, updated every week.",
        "Türkiye {thing} piyasası: borsa fiyatları, dış ticaret, üretim ve bunların arkasındaki etkenler; "
        "her hafta güncellenir."),
    "dashboard": (
        "{name} dashboard", "{name}: gösterge paneli",
        "Turkish {thing}: the price since 2005, the gap to the world price, trade partners and production.",
        "Türkiye {thing}: 2005'ten bu yana fiyat, dünya fiyatıyla fark, ticaret ortakları ve üretim."),
    "explorer": (
        "{name} data explorer", "{name}: veri gezgini",
        "Monthly {thing} prices from each Turkish exchange, filtered in the browser and downloadable as Excel.",
        "Türkiye borsalarının aylık {thing} fiyatları; tarayıcıda filtreleyip Excel olarak indirebilirsiniz."),
    "analyses/index": (
        "{name} analyses", "{name} analizleri",
        "What the data says about the Turkish {thing} market, one question per page.",
        "Verinin Türkiye {thing} piyasası hakkında söyledikleri, her sayfada bir soru."),
    "analyses/seasonality": (
        "{name} seasonality", "{name}: mevsimsellik",
        "Does the Turkish {thing} price follow the harvest calendar? Average price by month of the season.",
        "Türkiye {thing} fiyatı hasat takvimini izliyor mu? Sezonun aylarına göre ortalama fiyat."),
    "analyses/trade": (
        "{name} trade", "{name}: dış ticaret",
        "Who buys {thing} from Turkey, who sells it to Turkey, and at what price per kg.",
        "Türkiye'den {thing} alanlar, Türkiye'ye satanlar ve kilogram başına değer."),
    "analyses/unusual-months": (
        "{name}: unusual months", "{name}: olağan dışı aylar",
        "{name}. Which months were far from normal for the season?",
        "{name}. Hangi aylar mevsim normallerinin çok dışında kaldı?"),
    "analyses/outlook": (
        "{name}: outlook", "{name}: beklentiler",
        "{name}. What may come next for exports and the harvest?",
        "{name}. İhracatta ve hasatta sırada ne olabilir?"),
}
# The two pages a crop with an export season (crop.yml: export_view: season) has other titles for.
SEASON_PAGES = {
    "analyses/unusual-months": (
        "{name}: unusual seasons", "{name}: olağan dışı sezonlar",
        "{name}. Which seasons were far from normal?", "{name}. Hangi sezonlar normalin çok dışındaydı?"),
    "analyses/outlook": (
        "{name}: seasons and harvest", "{name}: sezonlar ve hasat",
        "{name}. How was the last season?", "{name}. Son sezon nasıl geçti?"),
}
SHARED = {"index": "../_shared/overview.qmd", "analyses/index": "../../_shared/analyses-index.qmd"}
EXPLORER = """{{{{< include ../_shared/explorer-setup.qmd >}}}}

```{{python}}
link = f'<a href="../downloads.qmd">{{ph.escape(t("core.downloads_link"))}}</a>'
ph.raw_html(f'<div class="lede explorer-lede"><p>{{t("core.explorer_lede", link=link)}}</p></div>')
```

```{{ojs}}
//| output: false
// FileAttachment takes only literal paths, so this page names its files here.
attachments = new Map([
{files}
])
```

"""


def _attachment(slug: str, exchange: str) -> str:
    path = f"../data/{slug}/ex_{exchange_slug(exchange)}.csv"
    return f'  ["{path}", FileAttachment("{path}")],'


def page_text(page: str, slug: str, words: dict[str, dict[str, str]], exchanges: tuple[str, ...],
              by_season: bool = False) -> str:
    """One page: its titles and descriptions, then the shared page it includes."""
    title, title_tr, description, description_tr = (SEASON_PAGES if by_season else {}).get(page, PAGES[page])
    en, tr = words["en"], words["tr"]
    folder, _, name = page.rpartition("/")
    include = SHARED.get(page, f"{'../../' if folder else '../'}_shared/{name}.qmd")
    extra = EXPLORER.format(files="\n".join(_attachment(slug, x) for x in exchanges)) if page == "explorer" else ""
    return (f'---\ntitle: "{title.format(**en)}"\ntitle-tr: "{title_tr.format(**tr)}"\n'
            f'description: "{description.format(**en)}"\ndescription-tr: "{description_tr.format(**tr)}"\n---\n\n'
            f'```{{python}}\nSLUG = "{slug}"\n```\n\n{extra}{{{{< include {include} >}}}}\n')


def write_pages(slug: str, site: Path = SITE_DIR) -> list[Path]:
    """Write every standard page of ``slug`` under ``site``; ValueError before any is written."""
    crops = load_crops()
    if slug not in crops:
        raise ValueError(f"no crop {slug!r}: add its folder to src/hazelnut/crops/ first")
    texts = {lang: i18n.strings(lang) for lang in i18n.LANGS}
    keys = {word: f"{slug}.page.{word}" for word in ("name", "thing")}
    missing = [f"{key} ({lang})" for lang in texts for key in keys.values() if key not in texts[lang]]
    if missing:
        raise ValueError(f"texts missing: {', '.join(missing)}")
    words = {lang: {word: texts[lang][key] for word, key in keys.items()} for lang in texts}
    paths = {page: site / slug / f"{page}.qmd" for page in PAGES}
    there = [path.as_posix() for path in paths.values() if path.exists()]
    if there:
        raise ValueError(f"already there, not overwritten: {', '.join(there)}")
    for page, path in paths.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page_text(page, slug, words, crops[slug].exchanges, bool(crops[slug].season_months)), encoding="utf-8", newline="\n")
    return list(paths.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("slug", help="the crop's slug, as in its crop.yml")
    try:
        written = write_pages(parser.parse_args(argv).slug)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(path.as_posix() for path in written))
    return 0


if __name__ == "__main__":
    sys.exit(main())
