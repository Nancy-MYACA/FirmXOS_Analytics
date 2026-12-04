/**
 * js/intake/new_leads.js — New Leads tab.
 *
 * Loads the server-rendered report fragment (escaped by Jinja), then wires the
 * firm tabs and bar widths. If the server says it is rebuilding the report in
 * the background, it checks back every 15 s and swaps the new numbers in.
 */
(function () {
  "use strict";

  var root = document.getElementById("nlContent");
  if (!root) return;
  var refreshBtn = document.getElementById("nlRefresh");
  var refreshLabel = refreshBtn.querySelector("span");
  var meta = document.getElementById("nlMeta");
  var freshness = document.getElementById("nlFreshness");
  var activePane = null;
  var pollTimer = null;
  var POLL_MS = 15000;

  function fmtWhen(iso) {
    var d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }

  function setBusy(busy) {
    refreshBtn.disabled = busy;
    refreshLabel.textContent = busy ? "Refreshing…" : "Refresh";
    root.classList.toggle("is-busy", busy && !!root.querySelector(".nl-report"));
  }

  function showError(message) {
    root.textContent = "";
    var box = document.createElement("div");
    box.className = "il-alert il-alert--error";
    box.textContent = message;
    root.appendChild(box);
  }

  function activate(paneId) {
    if (!document.getElementById(paneId)) return;
    activePane = paneId;
    root.querySelectorAll(".pane").forEach(function (p) { p.classList.toggle("active", p.id === paneId); });
    root.querySelectorAll(".firm-tab").forEach(function (t) {
      var on = t.dataset.pane === paneId;
      t.classList.toggle("active", on);
      t.setAttribute("aria-selected", on ? "true" : "false");
    });
  }

  function wire() {
    root.querySelectorAll(".firm-tab").forEach(function (tab) {
      tab.addEventListener("click", function () { activate(tab.dataset.pane); });
    });
    root.querySelectorAll(".bar-inner[data-w]").forEach(function (bar) {
      bar.style.width = Math.max(0, Math.min(100, Number(bar.dataset.w) || 0)) + "%";
    });
    var report = root.querySelector(".nl-report");
    if (!report) return;
    if (meta) meta.textContent = report.dataset.meta;
    var refreshing = report.dataset.refreshing === "1";
    freshness.textContent = (refreshing ? "Updating in background… · " : "") + "Pulled " + fmtWhen(report.dataset.generated);
    freshness.classList.toggle("freshness--updating", refreshing);
    if (activePane) activate(activePane);   // keep the chosen firm tab across reloads
    clearTimeout(pollTimer);
    if (refreshing) pollTimer = setTimeout(function () { load(false, true); }, POLL_MS);
  }

  function load(force, quiet) {
    if (!quiet) setBusy(true);
    fetch(root.dataset.src + (force ? "?refresh=1" : ""), {
      credentials: "same-origin",
      headers: { "Accept": "text/html" }
    }).then(function (resp) {
      if (resp.status === 401) { window.location.href = root.dataset.login; return null; }
      return resp.text().then(function (html) { return { ok: resp.ok, html: html }; });
    }).then(function (res) {
      if (!res) return;
      if (!res.ok && quiet && root.querySelector(".nl-report")) return;  // keep showing the last good report
      root.innerHTML = res.html;        // trusted: server-rendered and escaped by Jinja
      if (res.ok) wire();
    }).catch(function (err) {
      if (!quiet) showError("Could not load the report: " + err.message);
    }).finally(function () {
      if (!quiet) setBusy(false);
    });
  }

  refreshBtn.addEventListener("click", function () { load(true, false); });
  load(false, false);
})();
