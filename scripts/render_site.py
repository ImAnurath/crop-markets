"""Render the site in every language: English into site/_site/, Turkish into site/_site/tr/.

A full English render empties site/_site (Turkish tree included), so English always goes
first; rendering only Turkish leaves the English tree as it is. Use this instead of a
plain `quarto render site`, which renders English only.

After the Turkish render, its robots.txt and 404.html are removed: GitHub Pages serves
only the root ones, and the root 404 page is bilingual. The root robots.txt gains the
Turkish sitemap. A tab title that names the site twice ("Ürün Piyasaları – Ürün
Piyasaları" on the Turkish home page, whose front-matter title is the English brand) is
cut to one.

Quarto is `quarto` on PATH unless the QUARTO variable names it. QUARTO_PYTHON defaults
to this interpreter, so run the script with the project venv.

Usage:
    python scripts/render_site.py               # English, then Turkish
    python scripts/render_site.py --lang tr     # Turkish only (English tree kept)
    python scripts/render_site.py --crop wheat  # one crop's pages, to look at them; the tree is not complete
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from hazelnut.site.i18n import DEFAULT, LANGS

SITE = Path(__file__).resolve().parents[1] / "site"
ROOT_ONLY = ("robots.txt", "404.html")  # served from the site root only
# Quarto adds " – <site title>" to a page's tab title when the front-matter title is not the
# site title; it compares the title before filters/lang-meta.lua swaps in title-tr.
_TWICE = re.compile(r"<title>([^<]+?) – \1</title>")


def render_commands(quarto: str, langs: list[str], crop: str | None = None) -> list[list[str]]:
    """One `quarto render` per language, in LANGS order (English first), of the site or one crop's pages."""
    what = str(SITE / crop if crop else SITE)
    return [[quarto, "render", what, "--profile", lang] for lang in LANGS if lang in langs]


def clear_leftovers(folder: Path) -> list[Path]:
    """Delete the .html pages and _files folders that rendering a part of the site leaves beside its .qmd
    files. Returns what was deleted."""
    gone = []
    for page in sorted(Path(folder).rglob("*.qmd")):
        html, files = page.with_suffix(".html"), page.with_name(f"{page.stem}_files")
        if html.is_file():
            html.unlink()
            gone.append(html)
        if files.is_dir():
            shutil.rmtree(files)
            gone.append(files)
    return gone


def finish_tree(site_dir: Path, lang: str) -> None:
    """Tidy a rendered non-default tree (site_dir/<lang>): move its sitemap line into the
    root robots.txt, drop the files only the root serves, and cut a tab title that names
    the site twice to one. Safe to run twice."""
    tree = Path(site_dir) / lang
    robots, root_robots = tree / "robots.txt", Path(site_dir) / "robots.txt"
    if robots.is_file() and root_robots.is_file():
        have = root_robots.read_text(encoding="utf-8").splitlines()
        new = [line for line in robots.read_text(encoding="utf-8").splitlines()
               if line.lower().startswith("sitemap:") and line not in have]
        if new:
            root_robots.write_text("\n".join(have + new) + "\n", encoding="utf-8")
    for name in ROOT_ONLY:
        (tree / name).unlink(missing_ok=True)
    for page in tree.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        fixed = _TWICE.sub(r"<title>\1</title>", text, count=1)
        if fixed != text:
            page.write_text(fixed, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lang", action="append", choices=LANGS,
                        help="render only this language (repeatable); default: all")
    parser.add_argument("--crop", help="render only this crop's pages (its folder in site/)")
    args = parser.parse_args(argv)
    if args.crop and not (SITE / args.crop / "index.qmd").is_file():
        parser.error(f"no pages for {args.crop!r} in site/")
    env = {**os.environ, "QUARTO_PYTHON": os.environ.get("QUARTO_PYTHON") or sys.executable}
    langs = args.lang or list(LANGS)
    for cmd in render_commands(os.environ.get("QUARTO") or "quarto", langs, args.crop):
        print("+ " + " ".join(cmd), flush=True)
        code = subprocess.run(cmd, env=env).returncode
        if args.crop:
            clear_leftovers(SITE / args.crop)
        if code:
            print(f"render failed (exit {code}): {' '.join(cmd)}", file=sys.stderr)
            return code
    for lang in langs:
        if lang != DEFAULT:
            finish_tree(SITE / "_site", lang)
    return 0


if __name__ == "__main__":
    sys.exit(main())
