/**
 * multiselect.js — Searchable checkbox dropdown used by every "pick values" filter.
 *
 * Ticking boxes only changes a draft. The draft is applied ONCE when the dropdown
 * closes (Done/Apply button, Enter in the search box, click outside, or Escape),
 * so picking 5 statuses runs one update instead of 5.
 *
 *   const ms = new MultiSelect({ id, label, options: [{value, label, count}], selected: [], onChange });
 *   container.appendChild(ms.element);
 */
import { el, clear } from "./dom.js";
import { fmtInt } from "./format.js";

let openInstance = null;

document.addEventListener("click", (e) => {
  // composedPath() is captured at dispatch, so it still works after the list re-renders.
  if (openInstance && !e.composedPath().includes(openInstance.element)) openInstance.close();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && openInstance) openInstance.close();
});

const sameSet = (a, b) => a.size === b.size && [...a].every((v) => b.has(v));

export class MultiSelect {
  constructor({ id, label, options, selected = [], onChange }) {
    this.options = options || [];
    this.selected = new Set(selected);   // applied
    this.draft = new Set(selected);      // being edited while open
    this.onChange = onChange;
    this.label = label;

    this.button = el("button", {
      className: "ms__button filter-select",
      attrs: { type: "button", id, "aria-haspopup": "listbox", "aria-expanded": "false" },
      on: { click: () => (this.isOpen ? this.close() : this.open()) },
    });
    this.search = el("input", {
      className: "filter-input ms__search",
      attrs: { type: "search", placeholder: `Search ${label.toLowerCase()}…`, "aria-label": `Search ${label}` },
      on: {
        input: () => this._renderList(),
        keydown: (e) => { if (e.key === "Enter") { e.preventDefault(); this.close(); } },
      },
    });
    this.list = el("div", { className: "ms__list", attrs: { role: "listbox", "aria-multiselectable": "true" } });
    this.doneBtn = el("button", { className: "btn-primary btn--sm ms__done", text: "Done", attrs: { type: "button" }, on: { click: () => this.close() } });
    this.popover = el("div", { className: "ms__popover", hidden: true }, [
      this.search,
      el("div", { className: "ms__tools" }, [
        el("button", { className: "btn-link", text: "Select shown", attrs: { type: "button" }, on: { click: () => this._selectShown() } }),
        el("button", { className: "btn-link", text: "Clear", attrs: { type: "button" }, on: { click: () => this._setDraft([]) } }),
      ]),
      this.list,
      el("div", { className: "ms__footer" }, [
        el("span", { className: "ms__hint", text: "Applies when you close this list" }),
        this.doneBtn,
      ]),
    ]);
    this.element = el("div", { className: "ms" }, [this.button, this.popover]);
    this._renderButton();
  }

  get isOpen() { return !this.popover.hidden; }

  open() {
    if (openInstance && openInstance !== this) openInstance.close();
    openInstance = this;
    this.draft = new Set(this.selected);
    this.popover.hidden = false;
    this.button.setAttribute("aria-expanded", "true");
    this.search.value = "";
    this._renderButton();
    this._renderList();
    this.search.focus();
  }

  /** Close and apply the draft (only if it changed). */
  close() {
    if (!this.isOpen) return;
    this.popover.hidden = true;
    this.button.setAttribute("aria-expanded", "false");
    if (openInstance === this) openInstance = null;
    const changed = !sameSet(this.draft, this.selected);
    this.selected = new Set(this.draft);
    this._renderButton();
    if (changed) this.onChange([...this.selected]);
  }

  /** Sync from outside (e.g. a chip was removed). Never fires onChange. */
  setSelected(values) {
    this.selected = new Set(values);
    if (!this.isOpen) this.draft = new Set(values);
    this._renderButton();
  }

  _setDraft(values) {
    this.draft = new Set(values);
    this._renderButton();
    this._renderList();
  }

  _toggle(value) {
    const next = new Set(this.draft);
    if (next.has(value)) next.delete(value); else next.add(value);
    this._setDraft([...next]);
  }

  _visibleOptions() {
    const term = this.search.value.trim().toLowerCase();
    return term ? this.options.filter((o) => o.label.toLowerCase().includes(term)) : this.options;
  }

  _selectShown() {
    this._setDraft([...this.draft, ...this._visibleOptions().map((o) => o.value)]);
  }

  _renderButton() {
    const shown = this.isOpen ? this.draft : this.selected;
    const count = shown.size;
    let text = "All";
    if (count === 1) {
      const value = [...shown][0];
      const option = this.options.find((o) => o.value === value);
      text = option ? option.label : value;
    } else if (count > 1) {
      text = `${count} selected`;
    }
    this.button.textContent = text;
    this.button.classList.toggle("ms__button--active", count > 0);
    this.button.title = count ? [...shown].join(", ") : `All ${this.label}`;
    const pending = this.isOpen && !sameSet(this.draft, this.selected);
    this.doneBtn.textContent = pending ? "Apply" : "Done";
    this.doneBtn.classList.toggle("ms__done--pending", pending);
  }

  _renderList() {
    clear(this.list);
    const visible = this._visibleOptions();
    if (!visible.length) {
      this.list.appendChild(el("p", { className: "ms__empty", text: "No matches" }));
      return;
    }
    visible.forEach((option) => {
      const checked = this.draft.has(option.value);
      const box = el("input", { attrs: { type: "checkbox", checked, tabindex: "-1" } });
      const row = el("label", {
        className: `ms__option${checked ? " ms__option--checked" : ""}`,
        attrs: { role: "option", "aria-selected": String(checked) },
      }, [box, el("span", { className: "ms__label", text: option.label }), el("span", { className: "ms__count", text: fmtInt(option.count) })]);
      box.addEventListener("change", () => this._toggle(option.value));
      this.list.appendChild(row);
    });
  }
}
