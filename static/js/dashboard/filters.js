/**
 * filters.js — Builds the filter bar from /api/meta + /api/options and keeps it
 * in sync with FilterState. Primary filters sit in the top row; everything else
 * filterable (from columns.json, including date groups) is under "More filters",
 * grouped by section.
 */
import { el, clear, debounce } from "./dom.js";
import { MultiSelect } from "./multiselect.js";
import { BLANK } from "./state.js";

export const PRIMARY_FILTERS = [
  "firm", "intake", "case_manager", "state", "status", "case_status_2", "client_status",
  "case_received_date", "any_settlement_date",
];

/** Every filter the page can show: real columns plus date groups (one range over several dates). */
export function filterDefs(meta) {
  const defs = {};
  meta.sections.forEach((section) => section.columns.forEach((key) => {
    const column = meta.columns[key];
    if (column.filter) defs[key] = { ...column, section: section.key };
  }));
  (meta.date_groups || []).forEach((group) => {
    defs[group.key] = { key: group.key, label: group.label, filter: "range", section: group.section, isGroup: true };
  });
  return defs;
}

export function paramKeysFor(def) {
  if (def.filter === "multi") return [`f.${def.key}`];
  if (def.filter === "range") return [`${def.key}.from`, `${def.key}.to`];
  if (def.filter === "presence") return [`${def.key}.has`];
  return [];
}

// ── Date presets for range filters ─────────────────────────────────────────
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export const DATE_PRESETS = {
  this_month: { label: "This month", range: (t) => [new Date(t.getFullYear(), t.getMonth(), 1), new Date(t.getFullYear(), t.getMonth() + 1, 0)] },
  last_month: { label: "Last month", range: (t) => [new Date(t.getFullYear(), t.getMonth() - 1, 1), new Date(t.getFullYear(), t.getMonth(), 0)] },
  last_30: { label: "Last 30 days", range: (t) => [new Date(t.getFullYear(), t.getMonth(), t.getDate() - 29), t] },
  this_year: { label: "This year", range: (t) => [new Date(t.getFullYear(), 0, 1), new Date(t.getFullYear(), 11, 31)] },
};

export function presetDates(name, today = new Date()) {
  const [from, to] = DATE_PRESETS[name].range(today);
  return [iso(from), iso(to)];
}

/** Entries of a list search: split on commas, semicolons, line breaks or tabs. */
function splitList(text) {
  return String(text || "").split(/[\r\n\t,;]+/).map((v) => v.trim().replace(/^#/, "")).filter(Boolean);
}

/** Same rule as the server (filter_service.parse_search_list): a separator, or several plain numbers. */
function isList(text) {
  const value = String(text || "");
  if (/[\r\n\t,;]/.test(value)) return true;
  const words = value.trim().split(/\s+/);
  return words.length > 1 && words.every((w) => /^#?\d+$/.test(w));
}

export class FiltersView {
  constructor({ meta, options, state }) {
    this.meta = meta;
    this.defs = filterDefs(meta);
    this.options = options;
    this.state = state;
    this.controls = new Map(); // filter key -> { sync() }

    this.primary = document.getElementById("primaryFilters");
    this.more = document.getElementById("moreFilters");
    this.moreBtn = document.getElementById("moreFiltersBtn");
    this.moreCount = document.getElementById("moreFiltersCount");
    this.chips = document.getElementById("activeChips");
    this.search = document.getElementById("searchInput");

    this._build();
    this._bindStatic();
    this.sync();
    state.onChange(() => this.sync());
  }

  setOptions(options) {
    this.options = options;
    clear(this.primary);
    clear(this.more);
    this.controls.clear();
    this._build();
    this.sync();
  }

  // ── Build ──────────────────────────────────────────────────────────────
  _build() {
    PRIMARY_FILTERS.filter((k) => this.defs[k]).forEach((key) => this.primary.appendChild(this._control(this.defs[key])));

    this.meta.sections.forEach((section) => {
      const defs = Object.values(this.defs).filter((d) => d.section === section.key && !PRIMARY_FILTERS.includes(d.key));
      if (!defs.length) return;
      const grid = el("div", { className: "filters__grid" });
      defs.forEach((d) => grid.appendChild(this._control(d)));
      this.more.appendChild(el("fieldset", { className: "filters__section" }, [el("legend", { text: section.label }), grid]));
    });
  }

  _control(def) {
    const id = `flt-${def.key}`;
    const wrapper = el("div", { className: `filter-group filter-group--${def.filter}${def.isGroup ? " filter-group--group" : ""}` }, [
      el("label", {
        className: "filter-label", text: def.label,
        attrs: { for: def.filter === "range" ? `${id}-from` : id },
        title: def.isGroup ? "Matches a case when ANY of these dates is in the range" : null,
      }),
    ]);

    if (def.filter === "multi") {
      const param = `f.${def.key}`;
      const ms = new MultiSelect({
        id, label: def.label, options: this.options[def.key] || [],
        selected: this.state.get(param), onChange: (values) => this.state.set(param, values),
      });
      wrapper.appendChild(ms.element);
      this.controls.set(def.key, { sync: () => ms.setSelected(this.state.get(param)) });
    } else if (def.filter === "range") {
      wrapper.appendChild(this._rangeControl(def, id));
    } else if (def.filter === "presence") {
      const select = el("select", { className: "filter-select", attrs: { id } }, [
        el("option", { text: "Any", attrs: { value: "" } }),
        el("option", { text: "Has a value", attrs: { value: "yes" } }),
        el("option", { text: "Blank", attrs: { value: "no" } }),
      ]);
      select.addEventListener("change", () => this.state.setSingle(`${def.key}.has`, select.value));
      wrapper.appendChild(select);
      this.controls.set(def.key, { sync: () => { select.value = this.state.first(`${def.key}.has`); } });
    }
    return wrapper;
  }

  _rangeControl(def, id) {
    const fromKey = `${def.key}.from`;
    const toKey = `${def.key}.to`;
    const from = el("input", { className: "filter-input", attrs: { type: "date", id: `${id}-from`, "aria-label": `${def.label} from` } });
    const to = el("input", { className: "filter-input", attrs: { type: "date", id: `${id}-to`, "aria-label": `${def.label} to` } });
    from.addEventListener("change", () => this.state.setSingle(fromKey, from.value));
    to.addEventListener("change", () => this.state.setSingle(toKey, to.value));

    const preset = el("select", { className: "filter-select filter-select--preset", attrs: { "aria-label": `${def.label} quick range` } }, [
      el("option", { text: "Quick…", attrs: { value: "" } }),
      ...Object.entries(DATE_PRESETS).map(([value, p]) => el("option", { text: p.label, attrs: { value } })),
    ]);
    preset.addEventListener("change", () => {
      if (!preset.value) return;
      const [start, end] = presetDates(preset.value);
      this.state.apply({ [fromKey]: [start], [toKey]: [end] });
      preset.value = "";
    });

    this.controls.set(def.key, {
      sync: () => { from.value = this.state.first(fromKey); to.value = this.state.first(toKey); },
    });
    return el("div", { className: "date-range" }, [from, el("span", { className: "date-range__sep", text: "to" }), to, preset]);
  }

  _bindStatic() {
    this.moreBtn.addEventListener("click", () => {
      const open = this.more.hidden;
      this.more.hidden = !open;
      this.moreBtn.setAttribute("aria-expanded", String(open));
    });
    document.getElementById("clearFiltersBtn").addEventListener("click", () => this.state.clear());
    this._bindSearch();
  }

  /**
   * The search box takes one client name / Matter # ("contains"), or a LIST of
   * Matter #s matched exactly: separate them with commas, press Enter after each
   * one, or paste a column copied from Excel (its line breaks become commas,
   * because a one-line box would otherwise glue the numbers together).
   */
  _bindSearch() {
    const apply = () => this.state.setSingle("q", this.search.value.trim());
    this.search.addEventListener("input", debounce(apply, 300));
    this.search.addEventListener("paste", (event) => {
      const text = (event.clipboardData || window.clipboardData)?.getData("text") || "";
      if (!/[\r\n\t]/.test(text.trim())) return;              // an ordinary one-line paste
      event.preventDefault();
      const pasted = splitList(text).join(", ");
      const { selectionStart, selectionEnd, value } = this.search;
      const before = value.slice(0, selectionStart).replace(/[\s,;]+$/, "");
      const after = value.slice(selectionEnd).replace(/^[\s,;]+/, "");
      this.search.value = [before, pasted, after].filter(Boolean).join(", ");
      apply();
    });
    this.search.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      const value = this.search.value.replace(/\s+$/, "");
      if (value && !/[,;]$/.test(value)) this.search.value = `${value}, `;   // ready for the next one
      apply();
    });
  }

  // ── Sync from state ────────────────────────────────────────────────────
  sync() {
    this.controls.forEach((control) => control.sync());
    if (document.activeElement !== this.search) this.search.value = this.state.first("q");

    const moreKeys = Object.values(this.defs).filter((d) => !PRIMARY_FILTERS.includes(d.key)).flatMap(paramKeysFor);
    const moreActive = this.state.count((k) => moreKeys.includes(k));
    this.moreCount.hidden = moreActive === 0;
    this.moreCount.textContent = String(moreActive);

    this._renderChips();
  }

  _renderChips() {
    clear(this.chips);
    const columns = this.meta.columns;
    const labelFor = (key) => {
      if (key === "q") return isList(this.state.first("q")) ? "Matter list" : "Search";
      if (key === "issue") return "Data quality";
      const defKey = key.startsWith("f.") ? key.slice(2) : key.split(".")[0];
      const def = this.defs[defKey] || columns[defKey];
      if (!def) return key;
      if (key.endsWith(".from")) return `${def.label} from`;
      if (key.endsWith(".to")) return `${def.label} to`;
      return def.label;
    };
    const valueLabel = (key, value) => {
      if (value === BLANK) return "(Blank)";
      if (key === "q" && isList(value)) {
        const n = new Set(splitList(value).map((v) => v.toLowerCase())).size;
        return `${n} matter${n === 1 ? "" : "s"}`;
      }
      if (key.endsWith(".has")) return value === "yes" ? "has a value" : "blank";
      if (key === "issue") {
        const [kind, col] = value.split(":");
        return `${kind} ${columns[col] ? columns[col].label : col}`;
      }
      return value;
    };

    this.state.keys().forEach((key) => {
      this.state.get(key).forEach((value) => {
        this.chips.appendChild(el("span", { className: "chip" }, [
          el("span", { className: "chip__key", text: `${labelFor(key)}:` }),
          el("span", { className: "chip__value", text: valueLabel(key, value), title: value }),
          el("button", {
            className: "chip__remove", text: "×",
            attrs: { type: "button", "aria-label": `Remove ${labelFor(key)} ${valueLabel(key, value)}` },
            on: { click: () => this.state.remove(key, value) },
          }),
        ]));
      });
    });
    this.chips.hidden = this.chips.childElementCount === 0;
  }
}
