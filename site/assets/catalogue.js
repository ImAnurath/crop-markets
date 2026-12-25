/* Pure functions behind the crop catalogue and the compare page: no DOM, no words.
   Problems are codes, and the text for a missing value and the locale come from the page.
   In a page:  <script src="catalogue.js"></script> adds window.CropCatalogue.
   In Node:    require("catalogue.js").
   The URL is untrusted: only known slugs, a YYYY-MM month and a known currency get
   through. Anything put into the page still goes in as text (textContent). */
(function () {
  "use strict";

  var MIN_CROPS = 2;
  var MAX_CROPS = 4;
  var CURRENCIES = ["try", "usd", "eur"];
  var MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;

  // A finite number, else null. An empty CSV cell is missing, not zero.
  function number(v) {
    if (v === null || v === undefined || v === "") return null;
    v = Number(v);
    return isFinite(v) ? v : null;
  }

  // ---- The compare link ---------------------------------------------------
  /* The crops of "?crops=a,b": known ones, once each, the first four.
     problem: "pick_two" (fewer than two left), "too_many" (some were cut),
     "unknown_crop" (some were not known), or null; the first that applies. */
  function parseSelection(search, known) {
    var asked = (new URLSearchParams(search).get("crops") || "").split(",").filter(Boolean);
    var slugs = known.filter(function (s) { return asked.indexOf(s) >= 0; });
    slugs.sort(function (a, b) { return asked.indexOf(a) - asked.indexOf(b); });
    var problem = null;
    if (slugs.length < MIN_CROPS) problem = "pick_two";
    else if (slugs.length > MAX_CROPS) problem = "too_many";
    else if (asked.some(function (s) { return known.indexOf(s) < 0; })) problem = "unknown_crop";
    return { slugs: slugs.slice(0, MAX_CROPS), problem: problem };
  }

  // "&from=2015-01&cur=usd"; anything else is null, and the page uses its default.
  function parseOptions(search) {
    var params = new URLSearchParams(search);
    var from = params.get("from");
    var cur = params.get("cur");
    return {
      from: from !== null && MONTH.test(from) ? from : null,
      cur: CURRENCIES.indexOf(cur) >= 0 ? cur : null,
    };
  }

  function compareLink(slugs, from, cur) {
    return "compare.html?crops=" + slugs.map(encodeURIComponent).join(",") +
      (from ? "&from=" + encodeURIComponent(from) : "") +
      (cur ? "&cur=" + encodeURIComponent(cur) : "");
  }

  // ---- The compare chart --------------------------------------------------
  /* A series is {months: [...], values: {slug: [price or null, ...]}}, one value per month.
     seriesOf makes it from the rows of catalogue_prices.csv. */
  function seriesOf(rows, slugs, cur) {
    var chosen = rows.filter(function (r) { return slugs.indexOf(r.crop) >= 0; });
    var months = Array.from(new Set(chosen.map(function (r) { return r.month; }))).sort();
    var values = {};
    slugs.forEach(function (slug) {
      var byMonth = new Map();
      chosen.forEach(function (r) { if (r.crop === slug) byMonth.set(r.month, number(r[cur + "_kg"])); });
      values[slug] = months.map(function (m) { return byMonth.has(m) ? byMonth.get(m) : null; });
    });
    return { months: months, values: values };
  }

  /* The series as an index: 100 in the first month, from startMonth on, in which every
     crop has a price. Gaps stay null. Without such a month the series is empty. */
  function rebase(series, startMonth) {
    var slugs = Object.keys(series.values);
    var start = series.months.findIndex(function (m, i) {
      return (!startMonth || m >= startMonth) &&
        slugs.every(function (s) { return series.values[s][i] > 0; });
    });
    var from = start < 0 ? series.months.length : start;
    var values = {};
    slugs.forEach(function (s) {
      values[s] = series.values[s].slice(from).map(function (v) {
        return v === null ? null : v / series.values[s][from] * 100;
      });
    });
    return { months: series.months.slice(from), values: values };
  }

  // The rows of a CSV file without quoted cells, each as {column: text}.
  function parseRows(text) {
    var lines = text.split(/\r?\n/).filter(Boolean);
    var columns = lines[0].split(",");
    return lines.slice(1).map(function (line) {
      var cells = line.split(","), row = {};
      columns.forEach(function (c, i) { row[c] = cells[i]; });
      return row;
    });
  }

  // The lines' colour roles; site.js colours them by meta. All are solid, so a gap is a gap.
  var ROLES = ["fg", "accent", "series-3", "series-4"];

  /* One Plotly line per crop of an index made from prices. The hover also has the price
     itself. options: names by slug, price ("${value}"), currency, locale, na, hover. */
  function compareTraces(index, prices, slugs, options) {
    var first = prices.months.indexOf(index.months[0]);
    var all = Object.keys(options.names);
    // A crop keeps its colour whatever else is chosen, as long as there is one for each.
    var fixed = all.length <= ROLES.length;
    return slugs.map(function (slug, i) {
      var ys = index.values[slug];
      // A month between two gaps has no line, so it gets a dot.
      var dots = ys.map(function (v, j) {
        return !missing(v) && missing(ys[j - 1]) && missing(ys[j + 1]) ? 5 : 0;
      });
      return {
        type: "scatter", mode: dots.some(Boolean) ? "lines+markers" : "lines", connectgaps: false,
        meta: ROLES[fixed ? all.indexOf(slug) : i], name: options.names[slug],
        x: index.months, y: ys, marker: { size: dots, opacity: 1 },
        customdata: prices.values[slug].slice(first).map(function (v) {
          return v === null ? options.na
            : fill(options.price, { value: formatPrice(v, options.currency, options.locale, options.na) });
        }),
        line: { width: 2 }, hovertemplate: options.hover,
      };
    });
  }

  // ---- The table ----------------------------------------------------------
  function missing(v) {
    return v === null || v === undefined || v !== v;
  }

  // A sorted copy; dir is "asc" or "desc". Missing values are last in both directions.
  function sortRows(rows, key, dir, locale) {
    var sign = dir === "desc" ? -1 : 1;
    return rows.slice().sort(function (x, y) {
      var a = x[key], b = y[key];
      if (missing(a) || missing(b)) return missing(a) - missing(b);
      return sign * (typeof a === "string" ? a.localeCompare(b, locale) : a - b);
    });
  }

  // The number alone; the page adds the currency. naText stands in for a missing price.
  function formatPrice(value, currency, locale, naText) {
    if (missing(value)) return naText;
    var decimals = currency !== "try" && value < 1 ? 3 : 2;
    return value.toLocaleString(locale, { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  }

  // Fills "{name}" fields; one without a value stays as it is.
  function fill(template, values) {
    return template.replace(/\{(\w+)\}/g, function (field, key) { return key in values ? values[key] : field; });
  }

  // A fraction as a signed percent with one decimal, as page_helpers.fmt_change writes it.
  function formatChange(value, locale, words) {
    if (missing(value)) return words.na;
    var percent = Number((value * 100).toFixed(1));
    var text = Math.abs(percent).toLocaleString(locale, {
      minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false });
    if (percent === 0) return fill(words.pct, { value: text });
    return fill(words.pct_signed, { sign: percent > 0 ? "+" : "\u2212", value: text });
  }

  // The sort after a click on the header of key; first is that column's first direction.
  function nextSort(current, key, first) {
    if (current.key !== key) return { key: key, dir: first };
    return { key: key, dir: current.dir === "asc" ? "desc" : "asc" };
  }

  // The selection after a click on slug; a crop over the limit is not added.
  function toggle(slugs, slug) {
    if (slugs.indexOf(slug) >= 0) return slugs.filter(function (s) { return s !== slug; });
    return slugs.length < MAX_CROPS ? slugs.concat(slug) : slugs;
  }

  var api = {
    MIN_CROPS: MIN_CROPS,
    MAX_CROPS: MAX_CROPS,
    parseSelection: parseSelection,
    parseOptions: parseOptions,
    compareLink: compareLink,
    seriesOf: seriesOf,
    rebase: rebase,
    sortRows: sortRows,
    formatPrice: formatPrice,
    formatChange: formatChange,
    fill: fill,
    nextSort: nextSort,
    toggle: toggle,
    parseRows: parseRows,
    compareTraces: compareTraces,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else window.CropCatalogue = api;
})();
