/**
 * js/settlement/settlement_reductions.js — Settlement & Reductions tab.
 *
 * Loads /api/settlement-reductions (same cached cases as Cases Overview) and draws:
 *   KPIs · a stacked column per settlement month (complete / complete, no date / pending)
 *   · the settle-month × reduction-complete-month matrix · status counts · a drill-down list.
 * Every number opens its client list at the bottom (with Excel / CSV export), the KPI cards
 * included — their lists have one row per case (sel.once) so they match the card's count.
 * Everything is built with DOM methods and textContent (no HTML strings), so client
 * names can never inject markup. Sizes are set through element.style (allowed by the CSP).
 * Case Manager / State use the same MultiSelect as Cases Overview (pick one or many; it
 * applies when the list closes).
 */
import { MultiSelect } from "../dashboard/multiselect.js";

(function () {
  "use strict";

  var root = document.getElementById("srRoot");
  if (!root) return;
  var $ = function (id) { return document.getElementById(id); };
  var els = {
    year: $("srYear"), firms: $("srFirms"), measure: $("srMeasure"), loading: $("srLoading"), error: $("srError"),
    body: $("srBody"), note: $("srNote"), kpis: $("srKpis"), chart: $("srChart"), matrix: $("srMatrix"),
    status: $("srStatus"), drill: $("srDrill"), drillTitle: $("srDrillTitle"), drillTable: $("srDrillTable"),
    drillClose: $("srDrillClose"), qualityWrap: $("srQualityWrap"), quality: $("srQuality"),
    tooltip: $("srTooltip"), refresh: $("srRefresh"), freshness: $("srFreshness"),
    facets: $("srFacets"), clear: $("srClear"),
    drillXlsx: $("srDrillXlsx"), drillCsv: $("srDrillCsv"), allXlsx: $("srExportAll")
  };
  var state = { year: null, firms: [], facets: {}, measure: "cases", data: null };
  var pickers = {};   // filter key -> MultiSelect (built once, options refreshed on each load)
  var pollTimer = null;
  var POLL_MS = 15000;
  var STATE_LABEL = { dated: "Reduction complete", undated: "Complete, date not recorded", pending: "Reduction pending" };

  // ── Formatting ────────────────────────────────────────────────────────────
  function money(n) { return "$" + Math.round(n || 0).toLocaleString("en-US"); }
  function moneyShort(n) {
    n = n || 0;
    if (n >= 1e6) return "$" + (n / 1e6).toFixed(n >= 1e7 ? 1 : 2).replace(/\.?0+$/, "") + "M";
    if (n >= 1e3) return "$" + Math.round(n / 1e3) + "K";
    return "$" + Math.round(n);
  }
  function count(n) { return (n || 0).toLocaleString("en-US"); }
  function usDate(iso) { if (!iso) return ""; var p = iso.split("-"); return p[1] + "/" + p[2] + "/" + p[0]; }
  function pick(bucket) { return state.measure === "amount" ? bucket.amount : bucket.cases; }
  function fmt(v) { return state.measure === "amount" ? money(v) : count(v); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function when(iso) {
    var d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }

  // ── Tooltip ───────────────────────────────────────────────────────────────
  function tip(target, lines) {
    target.addEventListener("mouseenter", function () {
      els.tooltip.textContent = "";
      lines.forEach(function (line, i) { els.tooltip.appendChild(el(i === 0 ? "strong" : "div", null, line)); });
      els.tooltip.hidden = false;
    });
    target.addEventListener("mousemove", function (ev) {
      var x = Math.min(ev.clientX + 14, window.innerWidth - els.tooltip.offsetWidth - 8);
      els.tooltip.style.left = x + "px";
      els.tooltip.style.top = (ev.clientY + 14) + "px";
    });
    target.addEventListener("mouseleave", function () { els.tooltip.hidden = true; });
    target.addEventListener("click", function () { els.tooltip.hidden = true; });
  }
  window.addEventListener("scroll", function () { els.tooltip.hidden = true; }, { passive: true });

  // ── Loading ───────────────────────────────────────────────────────────────
  function query(force) {
    var p = new URLSearchParams();
    if (state.year) p.set("year", state.year);
    state.firms.forEach(function (f) { p.append("f.firm", f); });
    Object.keys(state.facets).forEach(function (key) {
      state.facets[key].forEach(function (v) { p.append("f." + key, v); });
    });
    if (force) p.set("refresh", "1");
    return root.dataset.src + "?" + p.toString();
  }

  function load(force, quiet) {
    if (!quiet) {
      els.refresh.disabled = true;
      if (state.data) els.body.classList.add("sr-body-busy");
    }
    fetch(query(force), { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (resp) {
        if (resp.status === 401) { window.location.href = root.dataset.login; return null; }
        if (!resp.ok) throw new Error("the server answered " + resp.status);
        return resp.json();
      })
      .then(function (data) {
        if (!data) return;
        state.data = data;
        state.year = data.report.year;
        els.error.hidden = true;
        els.loading.hidden = true;
        els.body.hidden = false;
        render();
        var st = data.status;
        els.freshness.textContent = (st.refreshing ? "Updating in background… · " : "") + "Pulled " + when(st.loaded_at);
        els.freshness.classList.toggle("freshness--updating", !!st.refreshing);
        clearTimeout(pollTimer);
        if (st.refreshing) pollTimer = setTimeout(function () { load(false, true); }, POLL_MS);
      })
      .catch(function (err) {
        if (quiet && state.data) return;
        els.loading.hidden = true;
        els.error.hidden = false;
        els.error.textContent = "Could not load the report (" + err.message + "). Try Refresh.";
      })
      .finally(function () {
        els.refresh.disabled = false;
        els.body.classList.remove("sr-body-busy");
      });
  }

  // ── Render ────────────────────────────────────────────────────────────────
  function render() {
    var r = state.data.report;
    renderControls();
    renderFacets();
    renderNote(r);
    renderKpis(r);
    renderChart(r);
    renderMatrix(r);
    renderStatuses(r);
    renderQuality(r);
    els.allXlsx.href = exportUrl("xlsx", {});
    els.drill.hidden = true;
  }

  function renderControls() {
    var r = state.data.report;
    els.year.textContent = "";
    r.years.slice().reverse().forEach(function (y) {
      var o = el("option", null, String(y));
      o.value = y;
      if (y === r.year) o.selected = true;
      els.year.appendChild(o);
    });
    els.firms.textContent = "";
    var all = el("button", "sr-toggle__btn" + (state.firms.length ? "" : " is-on"), "All firms");
    all.type = "button";
    all.setAttribute("aria-pressed", state.firms.length ? "false" : "true");
    all.addEventListener("click", function () { state.firms = []; load(false, false); });
    els.firms.appendChild(all);
    state.data.firms.forEach(function (f) {
      var on = state.firms.indexOf(f.label) >= 0;
      var b = el("button", "sr-toggle__btn" + (on ? " is-on" : ""), f.label);
      b.type = "button";
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.addEventListener("click", function () {
        var i = state.firms.indexOf(f.label);
        if (i >= 0) state.firms.splice(i, 1); else state.firms.push(f.label);
        load(false, false);
      });
      els.firms.appendChild(b);
    });
  }

  function renderFacets() {
    (state.data.filters || []).forEach(function (f) {
      var picker = pickers[f.key];
      if (!picker) {
        picker = new MultiSelect({
          id: "srFacet-" + f.key, label: f.label, options: f.options, selected: f.selected,
          onChange: function (values) { state.facets[f.key] = values; load(false, false); }
        });
        pickers[f.key] = picker;
        var wrap = el("div", "sr-control sr-control--facet");
        var lab = el("label", "sr-control__label", f.label);
        lab.setAttribute("for", "srFacet-" + f.key);
        wrap.appendChild(lab);
        wrap.appendChild(picker.element);
        els.facets.appendChild(wrap);
      }
      picker.options = f.options;
      picker.setSelected(f.selected);
      state.facets[f.key] = f.selected.slice();
    });
    var active = Object.keys(state.facets).some(function (k) { return state.facets[k].length; }) || state.firms.length;
    els.clear.hidden = !active;
  }

  function renderNote(r) {
    var since = r.stamps_since ? usDate(r.stamps_since) : null;
    els.note.textContent = since
      ? "GHL started recording the date a case reaches “Reductions Complete” on " + since +
        ". Cases that finished reductions before then are counted as complete, but their completion month is unknown (“date not recorded”)."
      : "";
  }

  // A KPI card; with `onOpen` it becomes a button that opens its client list below.
  function kpi(cls, title, value, sub, onOpen) {
    var card = el(onOpen ? "button" : "div", "kpi " + cls + (onOpen ? " sr-kpi--link" : ""));
    if (onOpen) {
      card.type = "button";
      card.title = "Show these clients below";
      card.addEventListener("click", onOpen);
    }
    card.appendChild(el("div", "kpi__title", title));
    card.appendChild(el("div", "kpi__value", value));
    if (sub) card.appendChild(el("div", "kpi__sub", sub));
    if (onOpen) card.appendChild(el("div", "sr-kpi__hint", "View list ↓"));
    return card;
  }

  function renderKpis(r) {
    var t = r.totals;
    els.kpis.textContent = "";
    var partText = r.parts.map(function (p) { return p + " " + money(t.parts[p]); }).join(" · ");
    var open = function (title, sel) {
      return t.cases ? function () { drill(title, Object.assign({ once: "1" }, sel)); } : null;
    };
    els.kpis.appendChild(kpi("kpi--info", "Settled in " + r.year, money(t.amount), count(t.cases) + " cases · " + partText,
      open("Settled in " + r.year + " — all cases", {})));
    els.kpis.appendChild(kpi("kpi--done", "Reduction complete", count(t.complete.cases),
      (t.pct_complete === null ? "" : t.pct_complete + "% of cases · ") + money(t.complete.amount) +
      " · " + count(t.dated.cases) + " with a date, " + count(t.undated.cases) + " without",
      t.complete.cases ? open("Settled in " + r.year + " — reduction complete", { rstate: "complete" }) : null));
    els.kpis.appendChild(kpi("kpi--pending", "Reduction pending", count(t.pending.cases), money(t.pending.amount) + " settled, not yet through reductions",
      t.pending.cases ? open("Settled in " + r.year + " — reduction pending", { rstate: "pending" }) : null));
    els.kpis.appendChild(kpi("kpi--info", "Median days to complete",
      t.median_days === null ? "—" : String(Math.round(t.median_days)),
      "From settlement date to Reduction Complete Date (cases with both dates)",
      t.dated.cases ? open("Settled in " + r.year + " — reduction complete with a date", { rstate: "dated" }) : null));
  }

  function renderChart(r) {
    els.chart.textContent = "";
    var segKeys = ["dated", "undated", "pending"];
    var max = 0;
    r.months.forEach(function (m) { max = Math.max(max, pick(m)); });
    r.months.forEach(function (m) {
      var col = el("div", "sr-col" + (m.future ? " sr-col--future" : ""));
      col.appendChild(el("div", "sr-col__total", m.cases ? fmt(pick(m)) : ""));
      var plot = el("div", "sr-col__plot");
      segKeys.forEach(function (k) {
        var v = pick(m[k]);
        if (!v) return;
        var seg = el("button", "sr-seg sr-seg--" + k);
        seg.type = "button";
        seg.style.height = (max ? (v / max) * 100 : 0) + "%";
        seg.setAttribute("aria-label", m.label + ": " + STATE_LABEL[k] + " " + fmt(v));
        tip(seg, [m.label + " — " + STATE_LABEL[k],
          count(m[k].cases) + " of " + count(m.cases) + " cases (" + Math.round(100 * m[k].cases / m.cases) + "%)",
          money(m[k].amount) + " settled"]);
        seg.addEventListener("click", function () {
          drill(m.label + " settlements — " + STATE_LABEL[k],
            { month: m.key, rstate: k });
        });
        plot.appendChild(seg);
      });
      col.appendChild(plot);
      col.appendChild(el("div", "sr-col__month", m.label.split(" ")[0]));
      col.appendChild(el("div", "sr-col__sub", m.cases
        ? (state.measure === "amount" ? count(m.cases) + " cases" : moneyShort(m.amount)) : "—"));
      els.chart.appendChild(col);
    });
  }

  function cellButton(bucket, title, sel) {
    var b = el("button", "sr-cell", fmt(pick(bucket)));
    b.type = "button";
    b.appendChild(el("span", "sr-cell__amt", state.measure === "amount" ? count(bucket.cases) + " cases" : moneyShort(bucket.amount)));
    b.addEventListener("click", function () { drill(title, sel); });
    return b;
  }

  function renderMatrix(r) {
    var t = els.matrix;
    t.textContent = "";
    var cols = r.columns;
    var thead = el("thead"), hr = el("tr");
    hr.appendChild(el("th", null, "Settled in"));
    hr.appendChild(el("th", null, state.measure === "amount" ? "Settled $" : "Cases settled"));
    cols.forEach(function (c, i) { hr.appendChild(el("th", i === 0 ? "sr-sep" : null, c.label)); });
    hr.appendChild(el("th", "sr-sep", "Complete, no date"));
    hr.appendChild(el("th", null, "Still pending"));
    hr.appendChild(el("th", null, "% complete"));
    hr.appendChild(el("th", null, "Median days"));
    thead.appendChild(hr);
    t.appendChild(thead);

    var maxCell = 0;
    r.months.forEach(function (m) {
      Object.keys(m.by_complete_month).forEach(function (k) { maxCell = Math.max(maxCell, pick(m.by_complete_month[k])); });
    });

    var tbody = el("tbody");
    var colTotals = {};
    r.months.forEach(function (m) {
      if (m.future && !m.cases) return;
      var tr = el("tr");
      tr.appendChild(el("td", null, m.label));
      var settledTd = el("td");
      if (m.cases) settledTd.appendChild(cellButton(m, m.label + " settlements — all",
        { month: m.key }));
      else settledTd.textContent = "—";
      tr.appendChild(settledTd);
      cols.forEach(function (c, i) {
        var td = el("td", i === 0 ? "sr-sep" : null);
        var b = m.by_complete_month[c.key];
        if (b && b.cases) {
          td.className += " sr-heat";
          td.style.backgroundColor = "rgba(var(--sr-done-rgb), " + (0.12 + 0.5 * pick(b) / (maxCell || 1)).toFixed(2) + ")";
          if (c.key === m.key) td.className += " sr-diag";
          td.appendChild(cellButton(b, m.label + " settlements — reductions completed in " + c.label,
            { month: m.key, complete_month: c.key }));
          colTotals[c.key] = colTotals[c.key] || { cases: 0, amount: 0 };
          colTotals[c.key].cases += b.cases; colTotals[c.key].amount += b.amount;
        } else if (c.key !== "earlier" && c.key < m.key) {
          td.className += " sr-muted";
        }
        tr.appendChild(td);
      });
      var und = el("td", "sr-sep");
      if (m.undated.cases) und.appendChild(cellButton(m.undated, m.label + " settlements — complete, date not recorded",
        { month: m.key, rstate: "undated" }));
      tr.appendChild(und);
      var pen = el("td");
      if (m.pending.cases) pen.appendChild(cellButton(m.pending, m.label + " settlements — reduction pending",
        { month: m.key, rstate: "pending" }));
      tr.appendChild(pen);
      var pct = el("td");
      if (m.pct_complete !== null) {
        pct.appendChild(el("span", "sr-pct", m.pct_complete + "%"));
        var bar = el("span", "sr-bar"), fill = el("span", "sr-bar__fill");
        fill.style.width = m.pct_complete + "%";
        bar.appendChild(fill);
        pct.appendChild(bar);
      }
      tr.appendChild(pct);
      tr.appendChild(el("td", null, m.median_days === null ? "" : String(Math.round(m.median_days))));
      tbody.appendChild(tr);
    });
    t.appendChild(tbody);

    var tfoot = el("tfoot");
    var f1 = el("tr");
    var totalLabel = el("td", null, r.year + " total");
    totalLabel.title = "Each case counted once, even if it settled in two months (e.g. Settlement and UM).";
    f1.appendChild(totalLabel);
    f1.appendChild(el("td", null, fmt(pick(r.totals))));
    cols.forEach(function (c, i) {
      f1.appendChild(el("td", i === 0 ? "sr-sep" : null, colTotals[c.key] ? fmt(pick(colTotals[c.key])) : ""));
    });
    f1.appendChild(el("td", "sr-sep", r.totals.undated.cases ? fmt(pick(r.totals.undated)) : ""));
    f1.appendChild(el("td", null, r.totals.pending.cases ? fmt(pick(r.totals.pending)) : ""));
    f1.appendChild(el("td", null, r.totals.pct_complete === null ? "" : r.totals.pct_complete + "%"));
    f1.appendChild(el("td"));
    tfoot.appendChild(f1);

    var f2 = el("tr");
    var lab = el("td", "sr-muted", "All settlements finishing reductions");
    lab.title = "Cases settled in any month or year whose reductions were completed in this month (each case once, with all it settled for).";
    f2.appendChild(lab);
    f2.appendChild(el("td"));
    cols.forEach(function (c, i) {
      var v = r.completed_in_month[c.key];
      f2.appendChild(el("td", "sr-muted" + (i === 0 ? " sr-sep" : ""), v && v.cases ? fmt(pick(v)) : ""));
    });
    ["sr-sep", null, null, null].forEach(function (cls) { f2.appendChild(el("td", cls)); });
    tfoot.appendChild(f2);
    t.appendChild(tfoot);
  }

  function renderStatuses(r) {
    var t = els.status;
    t.textContent = "";
    var months = r.months.filter(function (m) { return m.cases; });
    var thead = el("thead"), hr = el("tr");
    hr.appendChild(el("th", null, "Client / File Status"));
    months.forEach(function (m) { hr.appendChild(el("th", null, m.label.split(" ")[0])); });
    hr.appendChild(el("th", "sr-sep", "Cases"));
    hr.appendChild(el("th", null, "Settled $"));
    thead.appendChild(hr);
    t.appendChild(thead);
    var tbody = el("tbody");
    r.statuses.forEach(function (s) {
      var tr = el("tr");
      var name = el("td", null, s.status);
      name.appendChild(el("span", "sr-badge " + (s.complete ? "sr-badge--done" : "sr-badge--pending"), s.complete ? "Complete" : "Not complete"));
      tr.appendChild(name);
      months.forEach(function (m) {
        var td = el("td");
        var n = s.by_month[m.key];
        if (n) {
          var b = el("button", "sr-cell", count(n));
          b.type = "button";
          b.addEventListener("click", function () {
            drill(m.label + " settlements — " + s.status, { month: m.key, status: s.status });
          });
          td.appendChild(b);
        }
        tr.appendChild(td);
      });
      var tot = el("td", "sr-sep");
      var tb = el("button", "sr-cell", count(s.cases));
      tb.type = "button";
      tb.addEventListener("click", function () {
        drill(r.year + " settlements — " + s.status, { status: s.status });
      });
      tot.appendChild(tb);
      tr.appendChild(tot);
      tr.appendChild(el("td", null, money(s.amount)));
      tbody.appendChild(tr);
    });
    t.appendChild(tbody);
  }

  function renderQuality(r) {
    els.quality.textContent = "";
    r.quality.forEach(function (q) { els.quality.appendChild(el("li", null, count(q.count) + " — " + q.label)); });
    els.qualityWrap.hidden = !r.quality.length;
  }

  // ── Drill-down ────────────────────────────────────────────────────────────
  // A drill selection is plain data ({month, rstate, complete_month, status}) so the same
  // selection can be sent to the server for the Excel / CSV export of exactly these rows.
  var RSTATE_GROUPS = { complete: ["dated", "undated"] };   // same as the server's Selection
  function matches(c, sel) {
    return (!sel.month || c.month === sel.month) &&
      (!sel.rstate || (RSTATE_GROUPS[sel.rstate] || [sel.rstate]).indexOf(c.state) >= 0) &&
      (!sel.complete_month || c.complete_month === sel.complete_month) &&
      (!sel.status || (c.status || "(Blank)") === sel.status);
  }

  // One row per case (KPI cards): amounts added up, dated by the first settlement.
  // Mirrors merge_per_case() in services/settlement_export.py, so the export matches the list.
  function mergePerCase(rows) {
    var byKey = {}, out = [];
    rows.forEach(function (c) {
      var key = c.firm + "|" + c.id, m = byKey[key];
      if (!m) {
        m = byKey[key] = Object.assign({}, c, { parts: Object.assign({}, c.parts) });
        out.push(m);
        return;
      }
      if (c.settled_on < m.settled_on) { m.month = c.month; m.settled_on = c.settled_on; m.complete_month = c.complete_month; }
      m.amount += c.amount;
      Object.keys(c.parts).forEach(function (k) { m.parts[k] = (m.parts[k] || 0) + c.parts[k]; });
    });
    return out;
  }

  function exportUrl(fmt, sel) {
    var p = new URLSearchParams(query(false).split("?")[1]);
    Object.keys(sel || {}).forEach(function (k) { if (sel[k]) p.set("sel." + k, sel[k]); });
    return root.dataset.export.replace("__fmt__", fmt) + "?" + p.toString();
  }

  function drill(title, sel) {
    state.drillSel = sel;
    var rows = state.data.report.cases.filter(function (c) { return matches(c, sel); });
    if (sel.once) rows = mergePerCase(rows);
    els.drillXlsx.href = exportUrl("xlsx", sel);
    els.drillCsv.href = exportUrl("csv", sel);
    var total = rows.reduce(function (s, c) { return s + c.amount; }, 0);
    els.drillTitle.textContent = title + " (" + count(rows.length) + (sel.once ? " cases" : "") + " · " + money(total) + ")";
    var t = els.drillTable;
    t.textContent = "";
    var thead = el("thead"), hr = el("tr");
    ["Firm", "Client", "Matter #", "Settled on", "Amount", "Reduction complete", "Client / File Status", "Case Manager", "State", "Reduction Specialist", ""]
      .forEach(function (h) { hr.appendChild(el("th", null, h)); });
    thead.appendChild(hr);
    t.appendChild(thead);
    var tbody = el("tbody");
    rows.forEach(function (c) {
      var tr = el("tr");
      tr.appendChild(el("td", null, c.firm));
      tr.appendChild(el("td", null, c.name));
      tr.appendChild(el("td", null, c.matter));
      tr.appendChild(el("td", null, usDate(c.settled_on)));
      var amt = el("td", null, money(c.amount));
      amt.title = Object.keys(c.parts).map(function (k) { return k + " " + money(c.parts[k]); }).join(" + ");
      tr.appendChild(amt);
      tr.appendChild(el("td", null, c.completed_on ? usDate(c.completed_on) : (c.state === "undated" ? "Yes (no date)" : "—")));
      tr.appendChild(el("td", null, c.status));
      tr.appendChild(el("td", null, c.case_manager));
      tr.appendChild(el("td", null, c.accident_state));
      tr.appendChild(el("td", null, c.specialist));
      var linkTd = el("td");
      if (/^https:\/\//.test(c.url)) {
        var a = el("a", null, "Open");
        a.href = c.url; a.target = "_blank"; a.rel = "noopener noreferrer";
        linkTd.appendChild(a);
      }
      tr.appendChild(linkTd);
      tbody.appendChild(tr);
    });
    t.appendChild(tbody);
    els.drill.hidden = false;
    els.drill.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // ── Wiring ────────────────────────────────────────────────────────────────
  els.year.addEventListener("change", function () { state.year = Number(els.year.value); load(false, false); });
  els.measure.querySelectorAll("button").forEach(function (b) {
    b.addEventListener("click", function () {
      state.measure = b.dataset.measure;
      els.measure.querySelectorAll("button").forEach(function (x) {
        var on = x === b;
        x.classList.toggle("is-on", on);
        x.setAttribute("aria-pressed", on ? "true" : "false");
      });
      if (state.data) render();
    });
  });
  els.drillClose.addEventListener("click", function () { els.drill.hidden = true; });
  els.clear.addEventListener("click", function () {
    state.firms = [];
    Object.keys(state.facets).forEach(function (k) { state.facets[k] = []; });
    load(false, false);
  });
  els.refresh.addEventListener("click", function () { load(true, false); });
  load(false, false);
})();
