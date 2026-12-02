/**
 * drawer.js — Side panel with every field of one case, grouped like the sheet.
 */
import { el, clear } from "./dom.js";

export class DetailDrawer {
  constructor({ api }) {
    this.api = api;
    this.root = document.getElementById("caseDrawer");
    this.backdrop = document.getElementById("drawerBackdrop");
    this.title = document.getElementById("drawerTitle");
    this.sub = document.getElementById("drawerSub");
    this.body = document.getElementById("drawerBody");
    this.link = document.getElementById("drawerGhlLink");
    this.lastFocus = null;

    document.getElementById("drawerClose").addEventListener("click", () => this.close());
    this.backdrop.addEventListener("click", () => this.close());
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && this.isOpen) this.close(); });
  }

  get isOpen() { return this.root.classList.contains("drawer--open"); }

  async open(firm, id) {
    this.lastFocus = document.activeElement;
    this.title.textContent = "Loading…";
    this.sub.textContent = "";
    clear(this.body);
    this.root.classList.add("drawer--open");
    this.root.setAttribute("aria-hidden", "false");
    this.backdrop.hidden = false;
    document.getElementById("drawerClose").focus();

    try {
      const detail = await this.api.get(`/api/cases/${encodeURIComponent(firm)}/${encodeURIComponent(id)}`);
      this._render(detail);
    } catch (err) {
      this.title.textContent = "Could not load this case";
      this.body.appendChild(el("p", { className: "text-muted", text: err.message }));
    }
  }

  close() {
    this.root.classList.remove("drawer--open");
    this.root.setAttribute("aria-hidden", "true");
    this.backdrop.hidden = true;
    if (this.lastFocus) this.lastFocus.focus();
  }

  _render(detail) {
    const general = detail.sections[0].fields;
    const valueOf = (key) => (general.find((f) => f.key === key) || {}).value || "";
    this.title.textContent = valueOf("client_name") || "(no name)";
    this.sub.textContent = [detail.firm_label, valueOf("matter_number") && `Matter # ${valueOf("matter_number")}`].filter(Boolean).join(" · ");
    this.link.href = detail.url;
    this.link.textContent = `Open in ${detail.source_label || "GHL"} ↗`;

    if (detail.issues.length) {
      this.body.appendChild(el("div", { className: "drawer__issues" }, [
        el("strong", { text: "Data quality: " }),
        detail.issues.map((i) => i.replace(":", " → ").replace(/_/g, " ")).join(", "),
      ]));
    }

    detail.sections.forEach((section) => {
      const list = el("dl", { className: "detail-list" });
      section.fields.forEach((field) => {
        list.appendChild(el("dt", { text: field.label }));
        list.appendChild(this._value(field));
      });
      this.body.appendChild(el("section", { className: "drawer__section" }, [el("h3", { text: section.label }), list]));
    });
  }

  _value(field) {
    if (field.stages && field.stages.length) {
      return el("dd", {}, field.stages.map((s) => el("div", { className: "drawer__stage" }, [
        el("span", { className: "stage-chip", text: s.status === "open" ? s.stage : `${s.stage} (${s.status})` }),
        el("span", { className: "drawer__pipeline", text: s.pipeline }),
      ])));
    }
    return el("dd", { className: field.value ? "" : "blank", text: field.value || "—" });
  }
}
