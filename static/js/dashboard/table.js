/**
 * table.js — The client list: section tabs (like the Mapping.xlsx sections),
 * sortable headers, server-side pagination and the export links.
 * Firm / Client Name / Matter # are pinned on every tab.
 */
import { el, clear } from "./dom.js";
import { fmtInt } from "./format.js";

const RIGHT_ALIGNED = new Set(["money", "number"]);

export class TableView {
  constructor({ meta, api, state, drawer }) {
    this.meta = meta;
    this.api = api;
    this.state = state;
    this.drawer = drawer;

    this.section = meta.sections[0].key;
    this.sort = "case_received_date";
    this.dir = "desc";
    this.page = 1;
    this.pageSize = meta.default_page_size;
    this.controller = null;

    this.root = document.getElementById("clientList");
    this.head = document.getElementById("caseHead");
    this.body = document.getElementById("caseBody");
    this.count = document.getElementById("resultsCount");
    this.searchReport = document.getElementById("searchReport");
    this.pagination = document.getElementById("pagination");
    this.pageSizeSelect = document.getElementById("pageSize");
    this.exportGroup = document.getElementById("exportGroup");
    this.wrapper = document.getElementById("tableWrapper");

    this._bindTabs();
    this._buildPageSize();
    this._buildExports();
  }

  resetPage() { this.page = 1; }

  async load() {
    if (this.controller) this.controller.abort();
    this.controller = new AbortController();
    const params = this.state.toSearchParams({ sort: this.sort, dir: this.dir, page: this.page, page_size: this.pageSize });
    this.root.classList.add("is-loading");
    try {
      const data = await this.api.get("/api/cases", params, { signal: this.controller.signal });
      this.page = data.page;
      this._render(data);
      this.root.hidden = false;
    } finally {
      this.root.classList.remove("is-loading");
    }
    this._updateExportLinks();
  }

  // ── Columns for the active tab ─────────────────────────────────────────
  _visibleColumns() {
    const cols = this.meta.columns;
    // Order comes from the sections list (JSON object key order is not guaranteed).
    const ordered = this.meta.sections.flatMap((s) => s.columns);
    if (this.section === "all") return ordered.map((k) => cols[k]);
    const pinned = ordered.filter((k) => cols[k].pinned);
    const section = this.meta.sections.find((s) => s.key === this.section);
    const keys = [...pinned, ...section.columns.filter((k) => !pinned.includes(k))];
    return keys.map((k) => cols[k]);
  }

  // ── Rendering ──────────────────────────────────────────────────────────
  _render(data) {
    const columns = this._visibleColumns();
    this._renderHead(columns);
    this._renderBody(columns, data.rows);
    this._renderPagination(data);
    const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
    const end = Math.min(data.total, data.page * data.page_size);
    this.count.textContent = data.total
      ? `Showing ${fmtInt(start)}–${fmtInt(end)} of ${fmtInt(data.total)} cases`
      : "No cases match these filters";
    this._renderSearchReport(data.search_report);
  }

  /** Banner for a list search: how many Matter #s were found, which weren't, and which
   *  matched more than one firm (with one-click buttons to keep a single firm). */
  _renderSearchReport(report) {
    clear(this.searchReport);
    this.searchReport.hidden = !report;
    if (!report) return;
    const allFound = report.missing.length === 0;
    this.searchReport.classList.toggle("search-report--ok", allFound);
    this.searchReport.appendChild(el("p", { className: "search-report__line" }, [
      el("strong", { text: "Matter list: " }),
      `${fmtInt(report.entered)} entered · ${fmtInt(report.found)} found`,
      allFound ? " — all found." : ` · ${fmtInt(report.missing.length)} not found with the current filters:`,
    ]));
    if (!allFound) {
      this.searchReport.appendChild(el("p", { className: "search-report__values" },
        report.missing.map((m) => el("span", { className: "search-report__tag", text: m }))));
    }
    if (report.in_several_firms.length) {
      const firms = [...new Set(report.in_several_firms.flatMap((x) => x.firms))].sort();
      const sample = report.in_several_firms.slice(0, 6).map((x) => x.entry).join(", ");
      const more = report.in_several_firms.length > 6 ? `, +${report.in_several_firms.length - 6} more` : "";
      this.searchReport.appendChild(el("p", { className: "search-report__line search-report__warn" }, [
        `${fmtInt(report.in_several_firms.length)} of these Matter #s exist in more than one firm (${sample}${more}). `,
        "Keep one firm: ",
        ...firms.map((firm) => el("button", {
          className: "btn-secondary btn--sm search-report__firm",
          attrs: { type: "button" },
          text: `Only ${firm}`,
          on: { click: () => this.state.set("f.firm", [firm]) },
        })),
      ]));
    }
  }

  _renderHead(columns) {
    clear(this.head);
    this.head.parentElement.classList.toggle("has-groups", this.section === "all");
    if (this.section === "all") {
      const groupRow = el("tr", { className: "case-table__groups" });
      this.meta.sections.forEach((section) => {
        groupRow.appendChild(el("th", { text: section.label, attrs: { colspan: section.columns.length, scope: "colgroup" } }));
      });
      this.head.appendChild(groupRow);
    }
    const row = el("tr");
    columns.forEach((column) => {
      const active = this.sort === column.key;
      const arrow = active ? (this.dir === "asc" ? "▲" : "▼") : "↕";
      const th = el("th", {
        className: `sortable${column.pinned ? " is-pinned" : ""}${RIGHT_ALIGNED.has(column.type) ? " num" : ""}`,
        attrs: { scope: "col", "aria-sort": active ? (this.dir === "asc" ? "ascending" : "descending") : "none" },
        data: { key: column.key },
      }, [
        el("button", { className: "th-btn", attrs: { type: "button" }, on: { click: () => this._toggleSort(column.key) } }, [
          column.label,
          el("span", { className: `sort-icon${active ? " sort-icon--active" : ""}`, text: arrow }),
        ]),
        column.mapped ? null : el("span", { className: "not-mapped", text: "not mapped", title: "No GHL field mapped in Mapping.xlsx yet" }),
      ]);
      row.appendChild(th);
    });
    this.head.appendChild(row);
  }

  _renderBody(columns, rows) {
    clear(this.body);
    if (!rows.length) {
      this.body.appendChild(el("tr", {}, [el("td", { className: "empty-state", attrs: { colspan: columns.length }, text: "No cases match these filters." })]));
      return;
    }
    rows.forEach((row) => {
      const tr = el("tr");
      columns.forEach((column) => tr.appendChild(this._cell(column, row)));
      this.body.appendChild(tr);
    });
  }

  _cell(column, row) {
    const value = row.cells[column.key] || "";
    const classes = [`t-${column.type}`];
    if (column.pinned) classes.push("is-pinned");
    if (RIGHT_ALIGNED.has(column.type)) classes.push("num");
    const td = el("td", { className: classes.join(" ") });

    if (column.key === "client_name") {
      td.appendChild(el("button", {
        className: "link-btn", text: value || "(no name)", attrs: { type: "button", title: "Open case details" },
        on: { click: () => this.drawer.open(row.firm, row.id) },
      }));
      return td;
    }
    if (!value) {
      td.appendChild(el("span", { className: "blank", text: "—" }));
      return td;
    }
    if (column.type === "pipeline") {
      value.split(" | ").forEach((stage) => td.appendChild(el("span", { className: "stage-chip", text: stage, title: stage })));
      return td;
    }
    if (column.type === "longtext") {
      td.appendChild(el("span", { className: "clamp", text: value, title: value }));
      return td;
    }
    td.textContent = value;
    return td;
  }

  _renderPagination(data) {
    clear(this.pagination);
    if (data.pages <= 1) return;
    const button = (label, page, { active = false, disabled = false } = {}) => el("button", {
      className: `page-btn${active ? " page-btn--active" : ""}`,
      text: label,
      attrs: { type: "button", disabled, "aria-current": active ? "page" : null },
      on: { click: () => { this.page = page; this._reload(); } },
    });
    const controls = el("div", { className: "pagination__controls" });
    controls.appendChild(button("‹ Prev", data.page - 1, { disabled: data.page === 1 }));
    pageWindow(data.page, data.pages).forEach((p) => {
      controls.appendChild(p === null ? el("span", { className: "page-ellipsis", text: "…" }) : button(String(p), p, { active: p === data.page }));
    });
    controls.appendChild(button("Next ›", data.page + 1, { disabled: data.page === data.pages }));
    this.pagination.appendChild(el("span", { className: "pagination__info", text: `Page ${data.page} of ${data.pages}` }));
    this.pagination.appendChild(controls);
  }

  // ── Interactions ───────────────────────────────────────────────────────
  _toggleSort(key) {
    if (this.sort === key) this.dir = this.dir === "asc" ? "desc" : "asc";
    else { this.sort = key; this.dir = "asc"; }
    this.page = 1;
    this._reload();
  }

  _reload() {
    this.load().catch((err) => { if (err.name !== "AbortError") this.onError(err); });
    this.wrapper.scrollTop = 0;
  }

  onError(err) { console.error(err); }

  _bindTabs() {
    const tabs = document.querySelectorAll("#sectionTabs .tab");
    tabs.forEach((tab) => tab.addEventListener("click", () => {
      tabs.forEach((t) => { t.classList.remove("tab--active"); t.setAttribute("aria-selected", "false"); });
      tab.classList.add("tab--active");
      tab.setAttribute("aria-selected", "true");
      this.section = tab.dataset.section;
      this._reload();
    }));
  }

  _buildPageSize() {
    this.meta.page_sizes.forEach((size) => {
      this.pageSizeSelect.appendChild(el("option", { text: String(size), attrs: { value: size, selected: size === this.pageSize } }));
    });
    this.pageSizeSelect.addEventListener("change", () => {
      this.pageSize = Number(this.pageSizeSelect.value);
      this.page = 1;
      this._reload();
    });
  }

  _buildExports() {
    this.exportLinks = this.meta.export_formats.map((fmt) => {
      const link = el("a", { className: "export-btn", text: fmt.toUpperCase(), attrs: { href: `/export/${fmt}`, download: "" }, data: { format: fmt } });
      this.exportGroup.appendChild(link);
      return link;
    });
  }

  _updateExportLinks() {
    const query = this.state.toSearchParams({ sort: this.sort, dir: this.dir }).toString();
    this.exportLinks.forEach((link) => { link.href = `/export/${link.dataset.format}?${query}`; });
  }
}

/** Page numbers to show: first, last, and a window around the current page (null = gap). */
export function pageWindow(current, total, radius = 2) {
  const pages = [];
  for (let p = 1; p <= total; p += 1) {
    if (p === 1 || p === total || Math.abs(p - current) <= radius) pages.push(p);
    else if (pages[pages.length - 1] !== null) pages.push(null);
  }
  return pages;
}
