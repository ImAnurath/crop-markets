# Data sources

Survey done on 2026-11-04. "Verified" means data was actually pulled from the source,
not just found on a web page.

## Prices

| Source | What it has | History | Access | Verified |
|---|---|---|---|---|
| Ordu Commodity Exchange, "Geçmiş Yıllar" sheet | Daily average in-shell price on days with registered trades (about 100 days a year) | 1999 to today | Public Google Sheet, one tab per year, exports as CSV | Yes |
| TOBB exchange price system | Daily min, max and average price, quantity (kg), number of trades and value (TL) for 12 hazelnut grades across 6 exchanges | 2005 to today | HTML form, POST per grade and exchange | Yes |
| Giresun Commodity Exchange statistics page | Monthly min, max and average price in TL and USD, with the monthly exchange rate | 1985 to today | JSON embedded in the page HTML | Yes |
| Giresun Commodity Exchange statistics page | Daily volume-weighted price and quantity | Current season only | Same JSON; history must be built by saving it daily | Yes |
| TMO (Turkish Grain Board) purchase price | One floor price per season and quality | Long | Announced in the news only, compiled by hand | Partly |

TOBB coverage detail: only Ordu / Tombul Levant in-shell is still updated. Kernel prices by
size grade (9-11, 11-13, 13-15 and others) run from 2005 to about 2016, mostly from the Düzce
and Trabzon exchanges. Giresun / Tombul Giresun in-shell runs 2005 to March 2023.

TOBB grade codes (`alt_kod`, with `ana_kod=9`): 204 kernel 11-13, 205 kernel 12-14, 206 kernel
13-15, 908 kernel 9-11, 906 / 907 / 905 kernel 9-15 graded (1st class, 2nd class, extra),
909 kernel wrinkled, 910 kernel defective, 202 in-shell Sivri, 911 in-shell Tombul (Giresun),
904 in-shell Tombul (Levant).

TOBB exchange codes: 5DÜ10 Düzce, 5FA10 Fatsa, 5GI10 Giresun, 5OR10 Ordu, 5AD20 Sakarya,
5TR10 Trabzon.

## Price drivers

| Source | What it has | History | Access | Verified |
|---|---|---|---|---|
| UN Comtrade | Turkey's monthly exports of HS 080221 (in-shell) and 080222 (shelled) by destination country, in kg and USD | 2000 to about 3 months ago | Public preview API, no key, 500 rows per call, rate limited | Yes |
| FAOSTAT | Annual production, area and yield by country | 1961 to latest year | Bulk zip download (the query API now needs a login) | Yes |
| Giresun Commodity Exchange statistics page | Crop estimate vs actual harvest per year; purchases split by traders, TMO and cooperatives | 1990s to today | Same embedded JSON | Yes |
| TÜİK (Turkish Statistical Institute) | Production by province per year | Long | MEDAS query tool needs a browser; likely a manual export | No |
| Open-Meteo archive | Daily weather for any coordinate (temperature, precipitation and more) | 1940 to today | Free API, no key | Yes |
| TCMB (central bank) | Daily exchange rates | 1990s to today | One XML file per day, no key | Yes |
| Inflation | Turkish CPI | Long | Annual from the World Bank API; monthly needs a free TCMB EVDS key | Annual only |

Derived series worth noting: export value divided by export quantity from Comtrade gives a
monthly unit value, which works as an international price for Turkish hazelnuts.

## Wheat, olive oil and sunflower

Added in December 2026. All of these were pulled and stored; `src/hazelnut/ingest/` has the code and
`data/store/<source>/<crop>/<year>.csv` the history.

| Source | What we use | History | Access |
|---|---|---|---|
| TOBB exchange price system | Daily prices and quantities at every exchange: bread and durum wheat, extra virgin, edible and crude olive oil, oilseed sunflower | 2005 to today | Public web form, one request per grade and year |
| UN Comtrade | Monthly imports and exports by country: wheat 1001, flour 1101, olive oil 1509, sunflower seed 1206, sunflower oil 151211 and 151219 | 2005 to about 3 months ago | Free preview API: at most 500 rows per reply and a daily limit on calls |
| FAO food price monitor (FPMA) | Russian wheat export price, EU sunflower seed import price, north-west Europe sunflower oil price; flour and sunflower oil in Turkish shops | Seed and oil from 2006 and 1996, Russian wheat from October 2006, Turkish shop prices from 2022 | JSON, no key |
| European Commission olive oil prices | Weekly extra virgin price in Jaén, EUR | June 2010 to today | JSON, no key, at `api.tech.ec.europa.eu` (the old `ec.europa.eu` address only forwards there, seen 2026-12-26) |
| IMF commodity prices | Monthly world olive oil price, USD | 1992 to today | SDMX API, no key |
| FAOSTAT | Yearly production, area and yield by country: wheat, sunflower seed, olives, olive oil | 1961 to 2024 | Bulk zip download |
| Turkey's agriculture ministry and TÜİK | Production in 2025 and 2026 | Yearly | Copied by hand into each crop's `production.csv` (`src/hazelnut/crops/`) |
| International Olive Council | Olive oil production in 2024 and 2025 | Yearly | Copied by hand; its series is not the same as FAOSTAT's (451,000 t against 302,400 t for 2022) |
| Open-Meteo archive | Daily rain at six points in the wheat areas | 2000 to today | Free API, no key |
| European Central Bank | Daily exchange rates | 2005 to today | CSV, no key |

Known limits:
- Flour and sunflower oil have almost no Turkish exchange price. They are shown as trade value divided by weight.
- Turkey's wheat import weights are missing for some months of 2006-2009 and 2013. They stay empty.
- Russia has not reported to Comtrade since 2022, so ranks of exporters leave it out.
- `scripts/trade_ranks.py` prints the figures behind each crop's `roles.csv`.

## Price sources for the next crops

Added on 2026-12-26. All were pulled except where it says otherwise.

| Source | What we use | History | Access | Code |
|---|---|---|---|---|
| İzmir wholesale market halls | Lowest and highest price per kind and market day, TL per kg | 2005 to today (the service answers from 1999) | One CSV a year for 2006-2025, JSON a day for the rest, no key | `ingest/izmir.py` |
| TÜİK farm prices | Monthly price the farmer gets, TL per kg, Turkey | 2005 to 2025-12, 164 crops | **By hand**: browser download at https://biruni.tuik.gov.tr/medas/?kn=92&locale=tr, then `scripts/import_farm_prices.py`. The site refuses scripts | `ingest/farm.py` |
| World Bank "Pink Sheet" | Monthly world prices, USD: `Cotton, A Index`, `Maize`, `Rice, Thai 5%` | 1960 to last month | Excel file; its address changes, so it is read from https://www.worldbank.org/en/research/commodity-markets | `ingest/worldbank.py` |
| European Commission cereal prices | Weekly feed barley price delivered to the port of Rouen, EUR per tonne: `FR\|Rouen\|Feed barley\|Rendu Port - Delivered` | November 2015 to today | JSON, no key | `ingest/world.py`, source `ec_cereal` |

What to know about them:
- **İzmir names change.** Greenhouse tomatoes were `DOMATES SERA`, then `DOMATES (DIGER)`, then `SERA` again, and the daily service
  shows old days under today's names. A crop therefore lists every name it had. Names are stored without Turkish letters.
- **İzmir units.** Low and high are per unit: KG, ADET (piece), BAĞ (bunch) or KOLİ (box). Only KG is used. `LIMON KASA` is
  marked KG but ran about 1.7 times loose lemons; it ended in 2019 and should not be joined with them.
- **İzmir errors.** `izmir.monthly` leaves out rows whose low is above their high and prices more than five
  times off the same kind's market days around them. The store keeps them as published. The daily service gives new lira for every year, also before 2005.
- **Field tomatoes are left out.** They are cheaper and only on sale in summer. In August and September 2008 no other kind was
  listed, and the average fell to half of the farm price. Without them 4 of 264 months have no price.
- **İzmir renames.** The weekly run prints a warning when a name disappears that was there just before and a year earlier.
- **Barley is the Commission's Rouen price.** FAO's French barley price was a median 2.6% above it over 133 months (2015-2026,
  in USD) and moved with it. FAO's barley prices are longer but belong to the International Grains Council, whose terms
  for reuse are not confirmed, so they are not used.
- **World Bank barley stopped in August 2020** and had repeated the same figure for months before. The IMF still updates a barley
  price, but at about half of the French price, so it is not used.
- IMF has cotton, maize and rice as well. The World Bank is used because its history is longer (IMF rice starts in 2010) and
  its file states the units. IMF cotton is in US cents per pound.

Licences and the credit to show:

| Source | What it allows | Credit line |
|---|---|---|
| İzmir | CC BY 4.0, commercial use too (https://acikveri.bizizmir.com/tr/license) | Source: İzmir Büyükşehir Belediyesi Açık Veri Portalı, CC BY 4.0. Monthly averages are our own. |
| TÜİK | Reuse without permission if the source is named (https://www.tuik.gov.tr/Kurumsal/Yasal_Uyari) | Source: TÜİK, Bitkisel Ürün Fiyatları |
| World Bank | CC BY 4.0 for the bank's own datasets (https://datacatalog.worldbank.org/public-licenses) | Source: World Bank, Commodity Price Data (The Pink Sheet), CC BY 4.0 |
| FAO FPMA | FAO databases: CC BY 4.0, not to promote a company (https://www.fao.org/contact-us/terms/db-terms-of-use/en/). Data from third parties can have other terms | Source: FAO GIEWS FPMA Tool |
| European Commission | CC BY 4.0 unless marked otherwise (https://commission.europa.eu/legal-notice_en) | Source: European Commission, Agri-food Data Portal, CC BY 4.0 |
| IMF | Not checked: its terms page refuses scripts | Source: IMF, Primary Commodity Prices |

## Checked and not useful

- TÜRİB (Turkish product exchange): it listed only 29 hazelnut trades, from 2020 to 2023; too few to use.
- TMO website: no downloadable hazelnut tables.
- INC (International Nut and Dried Fruit Council): yearly narrative review, not data tables.
- USDA FAS GAIN "Turkey: Tree Nuts Annual": yearly PDF reports, useful for reading, not for data.
- Italian prices (Cuneo and Alessandria-Asti chambers of commerce): scattered PDF price lists only.

## Things to handle in cleaning

- Prices before 2005 are in old lira. Turkey removed six zeros on 1 January 2005.
- In the Ordu sheet, most prices carry an asterisk meaning "special-terms producer average".
- Exporters and TMO work on a September to August season, not the calendar year.
- The Ordu sheet is a live Google Sheet that can change or disappear, so every pull saves a raw copy.
