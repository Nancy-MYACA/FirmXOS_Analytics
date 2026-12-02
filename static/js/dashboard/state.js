/**
 * state.js — The active filters, kept in one place and mirrored to the URL
 * (so a filtered view can be bookmarked or shared with a teammate).
 *
 * Keys are the server's query parameters, e.g. "f.state", "case_received_date.from",
 * "total_visits.has", "issue", "q". Each key holds a list of values.
 */

export const BLANK = "__blank__";

export class FilterState {
  constructor(entries = []) {
    this._values = new Map();
    this._listeners = [];
    entries.forEach(([key, value]) => this._push(key, value));
  }

  static fromLocation(location, allowedKeys) {
    const params = new URLSearchParams(location.search);
    return new FilterState([...params.entries()].filter(([k]) => allowedKeys(k)));
  }

  get(key) { return this._values.get(key) || []; }
  first(key) { return this.get(key)[0] || ""; }
  has(key) { return this.get(key).length > 0; }
  keys() { return [...this._values.keys()]; }

  /** Replace one key's values (empty list removes it). */
  set(key, values) {
    const clean = (values || []).filter((v) => v !== "" && v !== null && v !== undefined);
    if (clean.length) this._values.set(key, [...new Set(clean)]);
    else this._values.delete(key);
    this._emit();
  }

  setSingle(key, value) { this.set(key, value ? [value] : []); }

  remove(key, value) {
    if (value === undefined) this.set(key, []);
    else this.set(key, this.get(key).filter((v) => v !== value));
  }

  /** Apply several keys at once (one change event), e.g. a click on a summary number. */
  apply(params) {
    Object.entries(params).forEach(([key, values]) => {
      const list = (Array.isArray(values) ? values : [values]).filter((v) => v !== "" && v != null);
      if (list.length) this._values.set(key, [...new Set(list)]);
      else this._values.delete(key);
    });
    this._emit();
  }

  clear() {
    this._values.clear();
    this._emit();
  }

  count(predicate = () => true) {
    return this.keys().filter(predicate).length;
  }

  toSearchParams(extra = {}) {
    const params = new URLSearchParams();
    this._values.forEach((values, key) => values.forEach((v) => params.append(key, v)));
    Object.entries(extra).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") params.set(k, v); });
    return params;
  }

  syncToUrl() {
    const query = this.toSearchParams().toString();
    const url = `${window.location.pathname}${query ? `?${query}` : ""}`;
    window.history.replaceState(null, "", url);
  }

  onChange(listener) { this._listeners.push(listener); }

  _push(key, value) {
    const list = this._values.get(key) || [];
    if (!list.includes(value)) list.push(value);
    this._values.set(key, list);
  }

  _emit() { this._listeners.forEach((fn) => fn(this)); }
}
