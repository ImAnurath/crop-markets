# Turkish Crop Market Data

A data platform for four Turkish crops: hazelnut, wheat and flour, olive oil, and sunflower. Exchange
prices, trade, production and weather are collected every week and turned into a public site with
dashboards and analyses, and an Excel workbook per crop. Hazelnut also has a tested price forecast.

Turkey is the largest hazelnut producer and the largest flour exporter. Traders, cooperatives and
exporters make pricing and stocking decisions on exactly this data, mostly from memory and WhatsApp
groups.

**Site:** <https://imanurath.github.io/crop-markets/> (live once the first deploy from `main` has run).

![Hazelnut overview page of the site, dark theme](docs/site-overview.webp)

## Status

Raw data is collected and explored (`notebooks/01_first_look.py`). The price forecasting
comparison is done: see [reports/forecast_results.md](reports/forecast_results.md). The site
(`site/`, Quarto) is built, with a weekly refresh-and-deploy workflow; it goes live when the
branch is merged to `main`.

## Parts

| Part      | What it does                                                    | State |
|-----------|-----------------------------------------------------------------|-------|
| Ingestion | Python jobs pulling prices, exchange rates, weather, production, exports | Done; runs weekly in GitHub Actions |
| Warehouse | PostgreSQL with raw, cleaned and reporting layers               | Not built yet; the pipeline uses CSV files |
| Analysis  | Answers to real questions about price movements                 | Done: notebooks and the site's analysis pages |
| Dashboard | Price trends, export destinations, crop size, forecast scores   | Done on the site (Plotly). Power BI: maybe later, as a template download |
| Excel     | Automated weekly workbook                                       | Done: full workbook, plus any filtered view from the data explorer |
| ML        | Price forecast with a baseline comparison and backtest          | Done: [results](reports/forecast_results.md) |

## What the site shows

- **Catalogue**: all crops in one table to filter and sort, and a page that compares up to four of them.
- **Wheat, olive oil, sunflower**: the same overview, dashboard, analyses, explorer and workbook for each,
  with three questions of their own (for example Turkey against the Black Sea price). No forecasts.

For hazelnut:

- **Overview**: the market in numbers (price in USD and lira, distance from the peak, the crop
  estimate) and four ways in.
- **Dashboard**: price history in USD or lira (5y, 10y, all), where the USD price could be in
  6 months, export destinations, crop size against price, and the forecast scoreboard.
- **Analyses**: seasonality, export markets, crop and frost years, Giresun against Ordu, and
  forecasting. The honest result, that no model beats "next month's price = this month's
  price" in USD, is the centrepiece; holdout scores are labelled "scored once, never tuned on".
- **Data explorer**: every monthly record, filterable, with "Download this view (.xlsx)".
- **Methods**: a plain-language glossary and how each number is made, including the leak-free testing.
- **Downloads**: the full formatted workbook, with source credits.

The Turkish site is live under `/tr/`: every page in Turkish at the same paths (a switch in
the navbar, and a Turkish-first browser is sent there once), with a Turkish workbook
(`hazelnut-market-data-tr.xlsx`).

## Weekly refresh

`.github/workflows/refresh-site.yml` runs every Monday 05:00 UTC (and on demand):
`check_site_vars.py` (owner details filled in, `author_bio_tr` included; no `TODO` left in
any Turkish text file, since the workflow sets `SITE_DEPLOY=en,tr`) → fetch → `build_tables.py` →
`build_site_data.py` → `check_countries.py` (warns, never fails, about an export destination
without a Turkish name) → `build_workbook.py` (both workbooks) → `pytest tests/site
tests/test_fetch_raw.py` → `render_site.py` (English, then Turkish) → rendered-site tests
and link check over both trees → bot commit of `site/data/` to `main` → GitHub Pages deploy.
Forecast scores come from the committed `reports/backtest/` results; only the cheap
naive-empirical price range is recomputed each week.

When something fails:

- **One source fails** (even halfway): its raw folder is dropped, so a partial fetch is never
  published as fresh. Its outputs keep the last good files from the committed `site/data/`, are
  marked stale in the manifest, and show their own "as of" date. The run carries on. An output
  whose row count falls more than 10% below the last build counts as failed in the same way.
- **A crop's core price series fails** (including such a row-count drop), or validation finds a
  problem (latest month too old, gaps, negative prices): that crop keeps its last good data and
  every other crop is still published. The run is marked failed after the deploy, so it is noticed.
- **Owner details, a Turkish `TODO`, workbook, tests, render or link test fail**: no commit and
  no deploy; the live site stays as it was.
- Failed sources, the per-output status / as-of table and any validation problems go to the
  run's Actions summary.

The bot commit lands every week (the manifest's build time always changes), which also keeps
GitHub from disabling the schedule after 60 idle days.

## Render the site locally

Needs Quarto CLI 1.11.9 and the venv with `requirements-site.txt` and `pip install -e .`
(details in [site/README.md](site/README.md)):

```bash
export QUARTO_PYTHON="$PWD/.venv/Scripts/python.exe"   # PowerShell: $env:QUARTO_PYTHON = "..."
./.venv/Scripts/python.exe scripts/build_site_data.py    # refresh site/data/ (needs data/interim)
./.venv/Scripts/python.exe scripts/build_workbook.py     # site/downloads/*.xlsx (English and -tr)
./.venv/Scripts/python.exe scripts/render_site.py        # English -> site/_site/, Turkish -> site/_site/tr/
./.venv/Scripts/python.exe scripts/render_site.py --lang tr   # Turkish only (keeps the English tree)
```

`render_site.py` runs `quarto` from PATH unless `QUARTO` names it. A plain `quarto render
site` renders English only and empties `site/_site/tr`. To look at the result, serve
`site/_site` under a `crop-markets/` folder (the site's path on Pages), for example with
`python -m http.server`.

## Adding a crop

A crop is a folder. The site, the weekly fetch, the texts and the tests find it by themselves; no
shared file lists the crops. For the slug `black-fig` (the Python folder name has `_` for `-`):

1. **`src/hazelnut/crops/black_fig/`**, with an empty `__init__.py` and:
   - `crop.yml`: `slug`, `order` (place in every list; new crops 10 and up), `name`, `country`, `group`,
     `exchanges`, `sections`, `analyses`, the season and gap rules, `photo` (credit line), `outlook`
     (which export product and clue its outlook names) and `fetch` (TOBB, trade, world price and rain
     codes; trade codes in quotes, they start with 0). `wheat/crop.yml` shows every key.
     A crop exported in a few months of the year has `export_view: season` and `season_months: [5, 6, 7, 8]`
     (in a row, in one calendar year), and passes `season_months=CROP.season_months` to
     `outlook_tables.builders`: its pages compare seasons instead of forecasting months. List every month
     that may have no price in `gap_months`, so a closed season is not taken for old data,
     and leave `seasonality` out of `analyses` if no year has a price in all the other months.
     Any other crop goes without `seasonality`, `unusual-months` or `outlook` only with a reason:
     `left_out: {seasonality: "the dip is only fresh figs coming in"}`.
   - `en.yml` and `tr.yml`: the crop's texts. Every key has the slug in it, or belongs to one of the
     families `event.*`, `crop_data.product.*`, `crop_data.goods.*`, `crop_data.series.*`,
     `core.outlook.product.*`, `core.effect.product.*` and `catalogue.role.*`. These families are shared
     by all crops, so give products and events distinctive names: a key defined twice is an error.
     The exchange products on the methods page are the crop's own: `data_made.product.black-fig.<product>`.
     Optional: `crop_data.goods.<product>` and `black-fig.page.goods`, the plural for sentences such as
     "the biggest buyers of Turkish figs". In Turkish texts a field can take the ending of its number:
     `{share:'inde}` gives "%57'sinde", and of a date or a country: `{month:'de}`, `{first:'den}` and
     `{names:'ye}` give "Ağustos 2026'da", "2012'den" and "Irak ve Romanya'ya" (`i18n.ending`).
     Also optional, each in both languages; without them the pages keep the shared words:

     | text | where it shows | example |
     | --- | --- | --- |
     | `black-fig.page.harvest` | names the harvest where it is not the priced product: overview card, home page table, note under the dashboard's harvest chart | "seed cotton" / "kütlü pamuk" |
     | `black-fig.page.world_price` | the name of the world price in the dashboard's comparison title and description, without "the" | "US price" / "ABD fiyatı" |
     | `black-fig.dashboard.price_note` | a sentence at the end of the note under the dashboard's price chart | "Fresh figs share the customs code." |
     | `black-fig.outlook.note` | a sentence near the end of the outlook page | |

     A price that starts later than 2005 needs `page.since` (`2007`, in Turkish `2007'den`).
     Set `page.world_price` before running `new_crop.py`: the page descriptions use it. If the pages are there
     already, change the two descriptions in `dashboard.qmd` by hand; a test says what they should be.
   - `data.py`: the tables behind the pages, built by `crop_tables` from a `SPEC` (see
     `wheat/data.py`): `BUILDERS`, `INPUT_FILES`, `PRICE_COLUMNS`, workbook and explorer sheets.
     `price` in the `SPEC` says what the headline price is: `exchange` (the default), `wholesale`
     (İzmir), `export_value` or `import_value` (trade dollars divided by kilos) or `world`; `headline` is
     its product or series. `second_export` names another product whose buyers the trade page also
     ranks. `world_series` and `farm` (a TÜİK farm price as a second line) are optional.
     Panels, texts and sheets a crop has no data for are left out by themselves. Only an `exchange`
     crop lists `exchanges` in `crop.yml`; list all that have data, because the pages of a crop with a
     single one name that exchange instead of a median. If the farm price is for another product than the headline
     (fresh apricots, say), name it in `crop_data.series.farm_<product>`; if a shared source's
     description does not fit, give the crop's own in `black-fig.source.<source>`.
   - `events.csv`, `production.csv`, `roles.csv`: facts copied by hand, each row with its source link.
     Leave a file out if the crop has none.
   - `analyses.py`: only for analyses no other crop has; what their pages say about the data.
2. **Photos**: `site/assets/black-fig.jpg` and `site/assets/thumb-black-fig.jpg`.
3. **Pages**: `python scripts/new_crop.py black-fig` writes the standard ones into `site/black-fig/`,
   from `crop.yml` and the texts `black-fig.page.name` and `black-fig.page.thing`. It never overwrites
   a page. Write the pages of the crop's own analyses by hand. A page whose data end before the main
   price gives its own date: `page.head(found, as_of="2026-08")`. `op.effect_panel` draws every event of a
   product; `event="<event_key>"` picks one.
4. **Test**: `tests/crops/test_black_fig.py`, for what is special about this crop. The shared tests
   already run over every crop. Mark a test that checks a figure in the committed data
   `committed_data`: the weekly job skips it, so a source that revises its past cannot stop the site.
5. **Data**: `fetch_crops.py`, `build_site_data.py --crop black-fig`, `build_workbook.py --crop black-fig`.
   The weekly job does the same for every crop. A table that lost over a tenth of its rows keeps its last
   copy; if it shrank on purpose (an event was dropped), add `--may-shrink event_effects event_paths`.
   To look at the pages: `python scripts/render_site.py --crop black-fig`, which also deletes the
   `.html` files Quarto leaves beside the pages.

Shared code changes only for something new to the whole site: a data source, a crop group, or a
country without a Turkish name.
