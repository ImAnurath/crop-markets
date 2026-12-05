# Idea cards (scout, 2026-12-05)

Nine cards. Five are marked `pick: candidate`. None of them repeats a method that is already registered. Settings are fixed in advance, and any setting that would need tuning is flagged.

## TMO floor gap
- target: t2 (TRY), h=1 and h=3. Also t1, by converting the TMO price to USD at that month's USD/TRY.
- hypothesis: When TMO announces a Giresun price above the last monthly Giresun price, the next 1-3 months' log change is positive and roughly proportional to the gap. When TMO announces below market, nothing happens (asymmetric floor).
- sources: https://www.hurriyet.com.tr/ekonomi/hukumet-findik-4-ytl-dedi-uretici-kabul-edilemez-buldu-9785255 (2008: TMO set 4 YTL while the minister expected the free market near 3 YTL); https://www.ekonomigazetesi.com/sektor-haberleri/findikta-piyasa-fiyatlari-tmo-fiyatlarinin-uzerinde-seyredecek-56138 (2025: traders call the TMO price a real floor; the market was already at or above it, so no lift expected); https://ticaret.gov.tr/data/5d41e59913b87639ac9e02e8/5c41e34d540794faaa011bdfa3466ff3.pdf (2017/18: TMO bought to stop a price collapse in a big crop year)
- inputs: TMO purchase prices (new file), Giresun price (target lags), USD/TRY (t1 only)
- build sketch:
  - gap_t = max(0, log(TMO_price / P_{t-1})), set in the month the price becomes visible: the announced month for day precision, the following month for month precision. gap = 0 in all other months and in seasons with no TMO purchase.
  - forecast: log P_{t+h} - log P_t = beta_h * gap_t. There is no intercept, so the model equals naive whenever gap = 0.
  - beta_h is estimated by OLS on an expanding window. Use naive until at least 5 events with gap > 0 exist.
  - Only 13 TMO seasons exist (2006-08, 2017-26). Report how many events actually fall in the test window.
- pick: candidate
- decision (sprint lead): not picked. Only 3 TMO seasons (2006-2008) fall in the selection period, fewer than the 5 events the rule needs, so it would equal naive there and could not pass selection.

## Announcement-timed crop surprise
- target: t1 and t2, h=1 and h=3
- hypothesis: The log ratio of the Ministry's first national estimate to the previous year's national estimate predicts a negative price change from the announcement month onward. The effect is visible only when the timing uses the dated announcement, not the approximate August visibility.
- sources: https://www.ers.usda.gov/amber-waves/2012/june/wasde (crop-report price effects concentrate in crop-production report months and are larger when inventories are low); https://www.karar.com/findik-fiyatini-belirleyecek-rekoltede-fark-buyuyor-25409 (2015: Ministry, TZOB, exporters and TÜİK estimates ranged from 585 to 733 kt within days)
- inputs: crop estimate announcements (new rows), national crop estimate (previous-year base, and fallback when no dated Ministry row exists)
- build sketch:
  - s_y = log(first Ministry estimate_y / national estimate_{y-1}). Visible from the announced month (day precision) or the month after (month precision). Unverified years fall back to national_crop_estimate.visible_from.
  - Regress the h-month log change on s_y, using only the announcement month and the month after. Use naive otherwise.
  - One coefficient per horizon, expanding window, no other settings.
  - This is a re-timed version of the registered Jul-Sep crop-surprise regression. Run both and compare them directly.
- pick: candidate
- decision (sprint lead): not picked. No dated Ministry estimate exists before 2016, so in the selection period it would use the same timing as the registered crop_surprise. It can't be told apart from it there.

## Volatility-implied big-move probability
- target: t3
- hypothesis: The chance of a ±10% 3-month move rises with trailing realized volatility. A zero-drift normal probability based on a 24-month volatility scores a better Brier score than the base rate.
- sources: https://www.nber.org/papers/w10009 (volatility dynamics alone make direction and size forecastable at intermediate horizons, even when the mean is not); https://rune.une.edu.au/web/handle/1959.11/16370 (the RiskMetrics 0.97 EWMA default is not optimal for monthly data, so use a plain fixed window instead of choosing lambda)
- inputs: Giresun price only (target lags)
- build sketch:
  - sigma_t = std of monthly log changes over months t-23..t (fixed 24-month window, not tuned).
  - P(up) = 1 - Phi(log(1.10) / (sigma_t * sqrt(3))), P(down) = Phi(log(0.90) / (sigma_t * sqrt(3))), P = P(up) + P(down).
  - No fitted parameters. Score Brier against the base rate on the same origins.
  - Optional second run: calibrate with a one-parameter Platt scaling on logit(P), expanding window. Register it as a separate method.
- pick: candidate
- decision (sprint lead): picked. Registered as T3U-03/T3D-03, method `vol_normal`.

## Calendar base rate with shrinkage
- target: t3
- hypothesis: Big 3-month moves cluster at origins whose window covers April frost news or the July-September window when the crop estimates, the TMO price and the harvest arrive. A month-of-origin base rate shrunk toward the overall rate beats the unconditional base rate.
- sources: https://www.ers.usda.gov/amber-waves/2012/june/wasde (announcement effects are seasonal and tied to crop-report months); https://www.bloomberght.com/tmo-findikta-yuzde-37-rekolte-kaybi-ongoruyor-3754292 (2025: April frost, 37% crop loss); dates in data/manual/tmo_purchase_price.csv (TMO prices fall between late July and mid-August from 2019 on)
- inputs: Giresun price only (target lags); calendar month
- build sketch:
  - For origin month m: p_m = (k_m + a * p_all) / (n_m + a), where k_m is the number of big moves among n_m past origins in month m, p_all is the pooled rate, and a = 12 pseudo-observations (fixed).
  - Expanding window, using only past origins whose 3-month outcome is already known (no leakage from overlapping windows).
  - Brier score against the unconditional base rate.
- pick: candidate
- decision (sprint lead): picked. Registered as T3U-04/T3D-04, method `calendar_rate`.

## Quantile regression averaging (QRA) on existing point forecasts
- target: t4 (5/10/50/90/95%), all horizons
- hypothesis: A linear quantile regression of the realized h-month log change on the changes implied by naive, seasonal naive and SARIMA has a lower pinball loss than empirical naive quantiles, because it lets interval width respond to model disagreement.
- sources: https://en.wikipedia.org/wiki/Quantile_regression_averaging (QRA: quantile regression on a few individual point forecasts; keep the regressors few and not strongly collinear)
- inputs: Giresun price (target); walk-forward point forecasts already produced by the registered naive, seasonal naive and SARIMA runs
- build sketch:
  - Regressors: forecast log change of seasonal naive and of SARIMA. Naive is 0, so it is absorbed in the intercept.
  - statsmodels QuantReg for each quantile and horizon, on an expanding window of past out-of-sample forecasts. Use at least 60 origins, with the empirical naive quantile as fallback before that.
  - Sort the five predicted quantiles to remove crossings.
  - Settings: the 60-origin minimum only. Do not add more regressors.
- pick: candidate
- decision (sprint lead): not picked. It needs walk-forward SARIMA forecasts at every past origin inside the method (hundreds of refits per run), and the plan says to cut T4 first.

## Frost-conditioned move probability
- target: t3 (origins April-July)
- hypothesis: A non-zero March-April frost-day count raises the probability of a ±10% move over the next 3 months, mostly upward.
- sources: https://www.bloomberght.com/tmo-findikta-yuzde-37-rekolte-kaybi-ongoruyor-3754292 (2025 frost, 453 kt vs 717 kt); https://ticaret.gov.tr/data/5d41e59913b87639ac9e02e8/5c41e34d540794faaa011bdfa3466ff3.pdf (after the 2014 frost, Giresun prices rose from 6.6 TRY at the start of the season to 10.6 in May 2014 and 14.39 in Dec 2014)
- inputs: March-April frost days, Giresun price
- build sketch:
  - Indicator f_y = frost days > 0. For April-July origins, P = base rate if f = 0, else the rate among past frost-year origins (shrunk with a = 12 as in the calendar card).
- pick: no — Only about three damaging frost seasons (2004, 2014, 2025), so the frost-year rate is essentially one or two observations by the time it is tested.

## Exporter vs Ministry estimate gap
- target: t4 widths, t3
- hypothesis: A large gap between the KFMİB and Ministry estimates in the same season signals crop uncertainty and predicts wider 3-6 month price quantiles.
- sources: https://www.ekonomigazetesi.com/sektor-haberleri/findikta-iki-rekolte-100-bin-tonluk-fark-84285 (2026: 805 kt vs 705 kt; the article expects the gap to be watched for its effect on prices); https://www.ekonomim.com/sektorler/tarim/findikta-rekolte-oyunu-haberi-628553 (2021: 815 kt vs 650 kt, re-survey ordered)
- inputs: crop estimate announcements (KFMİB and Ministry rows)
- build sketch:
  - gap_y = |log(KFMİB / Ministry)|, used to scale the empirical quantile spread by (1 + c * gap_y).
- pick: no — Dated KFMİB and Ministry pairs exist for only about 3 seasons (2015, 2021, 2026), and c would need tuning.

## Crop surprise times tightness (Adjemian low-stocks interaction)
- target: t1 and t2, h=3
- hypothesis: The price response to a crop surprise is larger when the previous season was tight, proxied by the previous national estimate minus 2x the trailing 12-month kernel exports in in-shell terms.
- sources: https://www.ers.usda.gov/amber-waves/2012/june/wasde (the report effect grows in low-inventory periods)
- inputs: national crop estimate, exports kg (lag 3), crop estimate announcements
- build sketch:
  - Regress the h=3 log change on s_y, s_y * tight_{y-1} and tight_{y-1}, in announcement months only.
- pick: no — Three coefficients on about 20 annual events, plus an assumed kernel-to-in-shell factor of about 2. Too many free choices for the sample size.

## Equal-weight median of all registered point models
- target: t1 and t2
- hypothesis: The median of naive, seasonal naive, SARIMA, SARIMAX, LightGBM and Chronos beats the registered mean combinations, because the median is robust to one model's outlier.
- sources: https://wrap.warwick.ac.uk/id/eprint/28157 (Smith and Wallis 2009: equal weights beat estimated weights because of the error in estimating the weights)
- inputs: none new (existing walk-forward forecasts)
- build sketch:
  - Median of the six forecast log changes per origin and horizon. No weights, no window.
- pick: no — This is close to the registered mean combinations, and the expected gain is small. Worth running only as a cheap robustness row.
