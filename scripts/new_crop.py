"""Write a crop's standard pages: overview, dashboard, explorer and the shared analyses.

Usage:
    python scripts/new_crop.py black-fig    # writes site/black-fig/

Reads the crop's folder in src/hazelnut/crops/: data.py (what its price is, and the files its
explorer reads, so the folder comes first), and two texts in each
language, <slug>.page.name (starts a title: "Wheat and flour") and <slug>.page.thing (inside a
sentence: "wheat and flour"). <slug>.page.goods is optional, for a crop whose name has a plural
("chickpea prices", but "who buys chickpeas"). Analyses only this crop has are written by hand. A page that is
already there is never overwritten: the script stops before it writes anything.
"""

import argparse
import sys
from pathlib import Path

from hazelnut.site import i18n
from hazelnut.site.config import SITE_DIR, load_crops
from hazelnut.site.core_pages import has_harvest, has_world_price
from hazelnut.site.crops import crop_module
from hazelnut.site.price_words import VALUE_FLOWS, price_kind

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
        "Türkiye'de {thing}: 2005'ten bu yana fiyat, dünya fiyatıyla fark, ticaret ortakları ve üretim."),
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
        "Who buys {goods} from Turkey, who sells {it} to Turkey, and at what value per kg.",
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

# What the four pages that talk about the price say when it is not an exchange price: (English, Turkish).
OTHER_PRICES = {
    "wholesale": {
        "index": ("Turkish {thing} market: wholesale prices in İzmir, trade, production and what drives them, updated every week.",
                  "Türkiye {thing} piyasası: İzmir'deki toptan fiyatlar, dış ticaret, üretim ve bunların arkasındaki etkenler; "
                  "her hafta güncellenir."),
        "dashboard": ("Turkish {thing}: the wholesale price in İzmir since 2005, trade partners and production.",
                      "Türkiye'de {thing}: 2005'ten bu yana İzmir'deki toptan fiyat, ticaret ortakları ve üretim."),
        "explorer": ("Monthly {thing} wholesale prices in İzmir, filtered in the browser and downloadable as Excel.",
                     "İzmir'deki aylık toptan {thing} fiyatları; tarayıcıda filtreleyip Excel olarak indirebilirsiniz.")},
    "world": {
        "index": ("Turkish {thing} market: world prices, trade, production and what drives them, updated every week.",
                  "Türkiye {thing} piyasası: dünya fiyatları, dış ticaret, üretim ve bunların arkasındaki etkenler; "
                  "her hafta güncellenir."),
        "dashboard": ("Turkish {thing}: the world price since 2005, trade partners and production.",
                      "Türkiye'de {thing}: 2005'ten bu yana dünya fiyatı, ticaret ortakları ve üretim."),
        "explorer": ("Monthly {thing} world prices, filtered in the browser and downloadable as Excel.",
                     "Aylık {thing} dünya fiyatları; tarayıcıda filtreleyip Excel olarak indirebilirsiniz."),
        "analyses/seasonality": (
            "Does the {thing} price follow the harvest calendar? Average price by month of the season.",
            "Dünya {thing} fiyatı hasat takvimini izliyor mu? Sezonun aylarına göre ortalama fiyat.")},
    "value": {
        "index": ("Turkish {thing} market: {value}, trade, production and what drives them, updated every week.",
                  "Türkiye {thing} piyasası: {value}, dış ticaret, üretim ve bunların arkasındaki etkenler; "
                  "her hafta güncellenir."),
        "dashboard": ("Turkish {thing}: the {value} per kilogram since 2005, trade partners and production.",
                      "Türkiye'de {thing}: 2005'ten bu yana kilogram başına {value}, ticaret ortakları ve üretim."),
        "explorer": ("Monthly {thing} figures ({value} per kilogram), filtered in the browser and downloadable as Excel.",
                     "Aylık {thing} rakamları (kilogram başına {value}); tarayıcıda filtreleyip Excel olarak indirebilirsiniz."),
        "analyses/seasonality": (
            "Does the {value} of Turkish {thing} follow the harvest calendar? Average by month of the season.",
            "Türkiye'de {thing}: {value} hasat takvimini izliyor mu? Sezonun aylarına göre ortalama."),
        "analyses/trade": (
            "Who buys {goods} from Turkey, who sells {it} to Turkey, and what a kilogram is worth.",
            "Türkiye'den {thing} alanlar, Türkiye'ye satanlar ve kilogram başına değer.")},
}
# An exchange price without a world price beside it, and a crop with a single exchange.
NO_WORLD = ("Turkish {thing}: the price since 2005, trade partners and production.",
            "Türkiye'de {thing}: 2005'ten bu yana fiyat, ticaret ortakları ve üretim.")
ONE_EXCHANGE = ("Monthly {thing} prices from the {exchange} exchange, filtered in the browser and downloadable as Excel.",
                "{exchange} borsasının aylık {thing} fiyatları; tarayıcıda filtreleyip Excel olarak indirebilirsiniz.")
# What the descriptions say of a crop without a harvest, and of one that names its world price.
NO_HARVEST = ((", trade, production and what", ", trade and what"), (", trade partners and production.", " and trade partners."),
              (", dış ticaret, üretim ve bunların", ", dış ticaret ve bunların"),
              (", ticaret ortakları ve üretim.", " ve ticaret ortakları."),
              ("for exports and the harvest?", "for exports?"), ("İhracatta ve hasatta sırada", "İhracatta sırada"))
OWN_WORLD = (("the gap to the world price", "the gap to the {world}"), ("dünya fiyatıyla fark", "{world} ile fark"))
SHARED = {"index": "../_shared/overview.qmd", "analyses/index": "../../_shared/analyses-index.qmd"}
EXPLORER = """{{{{< include ../_shared/explorer-setup.qmd >}}}}

```{{python}}
ph.raw_html(cp.explorer_lede_html(crop))
```

```{{ojs}}
//| output: false
// FileAttachment takes only literal paths, so this page names its files here.
attachments = new Map([
{files}
])
```

"""


def explorer_files(slug: str) -> list[str]:
    """The site data files behind the explorer's choices, in order."""
    mod = crop_module(slug)
    sheets = mod.workbook_sheets()
    return [sheets[sheet][0] for sheet in mod.explorer_sheets().values()]


def _attachment(slug: str, file: str) -> str:
    path = f"../data/{slug}/{file}"
    return f'  ["{path}", FileAttachment("{path}")],'


def page_text(page: str, slug: str, words: dict[str, dict[str, str]], files: list[str], kind: str,
              by_season: bool = False, own: dict[str, tuple[str, str]] | None = None,
              changes: tuple[tuple[str, str], ...] = ()) -> str:
    """One page: its titles and descriptions (``own`` replaces a page's), then the shared page it includes.
    ``changes`` are phrases to replace in the descriptions."""
    title, title_tr, *descriptions = (SEASON_PAGES if by_season else {}).get(page, PAGES[page])
    description, description_tr = OTHER_PRICES.get("value" if kind in VALUE_FLOWS else kind, {}).get(page, descriptions)
    description, description_tr = (own or {}).get(page, (description, description_tr))
    for old, new in changes:
        description, description_tr = description.replace(old, new), description_tr.replace(old, new)
    en, tr = words["en"], words["tr"]
    folder, _, name = page.rpartition("/")
    include = SHARED.get(page, f"{'../../' if folder else '../'}_shared/{name}.qmd")
    extra = EXPLORER.format(files="\n".join(_attachment(slug, x) for x in files)) if page == "explorer" else ""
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
    for lang in texts:
        goods = texts[lang].get(f"{slug}.page.goods")
        words[lang] |= {"goods": goods or words[lang]["thing"], "it": "them" if goods else "it",
                        "exchange": ", ".join(crops[slug].exchanges)}
    kind, files = price_kind(slug), explorer_files(slug)
    if kind in VALUE_FLOWS:
        for lang in texts:
            words[lang]["value"] = texts[lang][f"core.price.{kind}.name"]
    crop, own, changes = crops[slug], {}, ()
    if not has_harvest(crop):
        changes += NO_HARVEST
    if all(f"{slug}.page.world_price" in texts[lang] for lang in texts):
        changes += OWN_WORLD
        for lang in texts:
            words[lang]["world"] = texts[lang][f"{slug}.page.world_price"]
    if all(f"{slug}.page.since" in texts[lang] for lang in texts):  # a price that starts later than 2005
        changes += (("since 2005", f"since {texts['en'][f'{slug}.page.since']}"),
                    ("2005'ten", texts["tr"][f"{slug}.page.since"]))
    if kind == "exchange" and not has_world_price(slug):
        own["dashboard"] = NO_WORLD
    if len(crop.exchanges) == 1:
        own["explorer"] = ONE_EXCHANGE
    paths = {page: site / slug / f"{page}.qmd" for page in PAGES
             if page.removeprefix("analyses/") in ("index", "dashboard", "explorer", *crop.analyses)}
    there = [path.as_posix() for path in paths.values() if path.exists()]
    if there:
        raise ValueError(f"already there, not overwritten: {', '.join(there)}")
    for page, path in paths.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        # A season crop's dashboard has no harvest panel, so its description names no harvest.
        season = NO_HARVEST if page == "dashboard" and crop.export_view == "season" and has_harvest(crop) else ()
        text = page_text(page, slug, words, files, kind, bool(crop.season_months), own, changes + season)
        path.write_text(text, encoding="utf-8", newline="\n")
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
