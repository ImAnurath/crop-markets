/* The controls of the crop catalogue (home page) and of the compare page. The logic is in
   catalogue.js (window.CropCatalogue); this file only reads and changes the page. The HTML
   and its JSON data block, with every word shown here, come from
   src/hazelnut/site/catalogue_page.py. */
(function () {
  "use strict";

  var C = window.CropCatalogue;

  function all(root, selector) { return Array.from(root.querySelectorAll(selector)); }
  function press(buttons, key, isOn) {
    buttons.forEach(function (b) { b.setAttribute("aria-pressed", String(isOn(b.dataset[key]))); });
  }
  function rowOf(root, slug) { return root.querySelector('tr[data-slug="' + slug + '"]'); }

  // Rewrites the cells that depend on the currency.
  function showCurrency(root, page, cur) {
    var words = page.words;
    press(all(root, "button[data-cur]"), "cur", function (c) { return c === cur; });
    page.rows.forEach(function (r) {
      var row = rowOf(root, r.slug), price = r.price[cur];
      var cell = row.querySelector('[data-col="price"]');
      (cell.querySelector("[data-price]") || cell).textContent = price === null ? words.na
        : C.fill(words.price[cur], { value: C.formatPrice(price, cur, words.locale, words.na) });
      row.querySelector('[data-col="change"]').textContent = C.formatChange(r.change[cur], words.locale, words);
      row.querySelector(".spark .line").setAttribute("d", r.spark[cur].d);
      row.querySelector(".spark .end").setAttribute("d", r.spark[cur].end);
    });
  }

  function order(root, slugs) {
    var body = root.querySelector("tbody");
    slugs.forEach(function (s) { body.appendChild(rowOf(root, s)); });
  }

  // ---- Home page ----------------------------------------------------------
  function catalogue(root) {
    var page = JSON.parse(root.querySelector("script[type='application/json']").textContent);
    var words = page.words, cur = "try", sort = { key: null, dir: null }, chosen = [];
    var boxes = all(root, ".pick input");
    var link = root.querySelector(".cat-bar a"), status = root.querySelector(".cat-bar p");

    function sortTable() {
      if (!sort.key) return;
      var rows = page.rows.map(function (r) {
        var value = r[sort.key];
        return { slug: r.slug, value: value !== null && typeof value === "object" ? value[cur] : value };
      });
      order(root, C.sortRows(rows, "value", sort.dir, words.locale).map(function (r) { return r.slug; }));
      all(root, "th[data-sort]").forEach(function (th) {
        if (th.dataset.sort !== sort.key) th.removeAttribute("aria-sort");
        else th.setAttribute("aria-sort", sort.dir === "asc" ? "ascending" : "descending");
      });
    }

    function showChosen() {
      var n = chosen.length, ready = n >= C.MIN_CROPS, full = n >= C.MAX_CROPS;
      status.textContent = C.fill(words[full ? "full" : ready ? "ready" : n ? "one" : "none"], { n: n });
      if (ready) {
        link.setAttribute("href", C.compareLink(chosen, null, cur));
        link.removeAttribute("aria-disabled");
      } else {
        link.removeAttribute("href");
        link.setAttribute("aria-disabled", "true");
      }
      boxes.forEach(function (b) { b.disabled = full && !b.checked; });
    }

    all(root, "th[data-sort]").forEach(function (th) {
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = th.textContent;
      th.textContent = "";
      th.appendChild(button);
      button.addEventListener("click", function () {
        sort = C.nextSort(sort, th.dataset.sort, th.dataset.first);
        sortTable();
      });
    });
    all(root, "button[data-cur]").forEach(function (b) {
      b.addEventListener("click", function () {
        cur = b.dataset.cur;
        showCurrency(root, page, cur);
        sortTable();
        showChosen();
      });
    });
    var groups = all(root, "button[data-group]");
    groups.forEach(function (b) {
      b.addEventListener("click", function () {
        var group = b.dataset.group;
        press(groups, "group", function (g) { return g === group; });
        all(root, "tbody tr").forEach(function (tr) { tr.hidden = group !== "all" && tr.dataset.group !== group; });
      });
    });
    boxes.forEach(function (b) {
      b.addEventListener("change", function () { chosen = C.toggle(chosen, b.value); showChosen(); });
    });
    all(root, ".cat-tools, .cat-bar, .pick").forEach(function (el) { el.hidden = false; });
    showChosen();
  }

  // ---- Compare page -------------------------------------------------------
  function compare(root) {
    var page = JSON.parse(root.querySelector("script[data-page]").textContent);
    var words = page.words, names = {}, prices = null, failed = false;
    page.rows.forEach(function (r) { names[r.slug] = r.name; });
    var known = Object.keys(names);
    var asked = C.parseSelection(location.search, known), options = C.parseOptions(location.search);
    var slugs = asked.slugs, problem = asked.problem, cur = options.cur || "try", from = options.from || page.from;

    var buttons = all(root, "button[data-crop]"), start = root.querySelector("select");
    var message = root.querySelector(".cat-message"), panel = root.querySelector(".cat-chart");
    var chart = panel.querySelector("[data-plotly]"), subtitle = panel.querySelector(".sub");

    function monthName(month) {
      return new Date(month + "-01T00:00:00Z").toLocaleDateString(words.locale, {
        month: "long", year: "numeric", timeZone: "UTC" });
    }

    // Every January with prices, and the month of the link when it is another one.
    function fillStart(months) {
      var starts = months.filter(function (m) { return m.slice(5) === "01"; });
      if (starts.indexOf(from) < 0) starts = starts.concat(from).sort();
      start.textContent = "";
      starts.reverse().forEach(function (m) { start.add(new Option(monthName(m), m, m === from, m === from)); });
    }

    // Before site.js has drawn the chart it still reads the JSON block; after that, redraw.
    function drawLines(traces) {
      if (!chart.classList.contains("js-plotly-plot")) {
        var block = chart.querySelector("script");
        if (!block) return;  // site.js shows that the library did not load
        var spec = JSON.parse(block.textContent);
        spec.data = traces;
        block.textContent = JSON.stringify(spec);
        return;
      }
      var css = getComputedStyle(document.documentElement);
      traces.forEach(function (t) { t.line.color = css.getPropertyValue("--" + t.meta).trim(); });
      window.Plotly.react(chart, traces, chart.layout).then(function () { window.Plotly.Plots.resize(chart); });
    }

    function show() {
      showCurrency(root, page, cur);
      press(buttons, "crop", function (s) { return slugs.indexOf(s) >= 0; });
      buttons.forEach(function (b) {
        b.disabled = slugs.length >= C.MAX_CROPS && slugs.indexOf(b.dataset.crop) < 0;
      });
      // With no crop chosen the table keeps every crop, as it does without this script.
      page.rows.forEach(function (r) { rowOf(root, r.slug).hidden = slugs.length > 0 && slugs.indexOf(r.slug) < 0; });
      order(root, slugs);

      var index = null, code = problem;
      if (slugs.length < C.MIN_CROPS) code = "pick_two";
      else if (failed) code = "failed";
      else if (prices) {
        var series = C.seriesOf(prices, slugs, cur);
        index = C.rebase(series, from);
        if (!index.months.length) { index = null; code = "no_common_month"; }
      }
      message.textContent = code ? words.problem[code] : "";
      panel.hidden = !index;
      if (!index) return;
      subtitle.textContent = C.fill(words.subtitle[cur], { month: monthName(index.months[0]) });
      drawLines(C.compareTraces(index, series, slugs, {
        names: names, price: words.price[cur], currency: cur, locale: words.locale, na: words.na, hover: words.hover }));
    }

    function change() {
      problem = null;  // it was about the link, and the visitor has now chosen
      history.replaceState(null, "", location.pathname + C.compareLink(slugs, from, cur).replace(/^[^?]*/, "") + location.hash);
      show();
    }

    buttons.forEach(function (b) {
      b.addEventListener("click", function () { slugs = C.toggle(slugs, b.dataset.crop); change(); });
    });
    all(root, "button[data-cur]").forEach(function (b) {
      b.addEventListener("click", function () { cur = b.dataset.cur; change(); });
    });
    start.addEventListener("change", function () { from = start.value; change(); });

    fillStart([]);
    root.querySelector(".cat-tools").hidden = false;
    show();
    fetch(root.dataset.prices).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text();
    }).then(function (text) {
      prices = C.parseRows(text);
      fillStart(Array.from(new Set(prices.map(function (r) { return r.month; }))).sort());
    }).catch(function () { failed = true; }).then(show);
  }

  document.querySelectorAll("[data-catalogue]").forEach(catalogue);
  document.querySelectorAll("[data-compare]").forEach(compare);
})();
