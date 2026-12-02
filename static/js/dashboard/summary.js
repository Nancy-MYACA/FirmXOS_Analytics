/**
 * summary.js — Renders the KPI cards, money cards, breakdown bars and the
 * data-quality list from /api/summary. Every number is clickable and applies
 * the filter that reproduces it.
 */
import { el, clear } from "./dom.js";
import { fmtInt, fmtMoney, fmtMoneyCompact, fmtPct } from "./format.js";
import { BLANK } from "./state.js";

export class SummaryView {
  constructor({ state, meta }) {
    this.state = state;
    this.meta = meta;
    this.root = document.getElementById("summary");
    this.kpis = document.getElementById("kpiCards");
    this.money = document.getElementById("moneyCards");
    this.breakdowns = document.getElementById("breakdowns");
    this.quality = document.getElementById("qualityList");
    this.qualityHint = document.getElementById("qualityHint");
  }

  render(summary) {
    this.root.hidden = false;
    this._renderKpis(summary);
    this._renderMoney(summary.money);
    this._renderBreakdowns(summary.breakdowns);
    this._renderQuality(summary.quality);
  }

  // ── KPI cards ──────────────────────────────────────────────────────────
  _renderKpis(summary) {
    clear(this.kpis);
    this.kpis.appendChild(el("article", { className: "kpi kpi--total" }, [
      el("h3", { className: "kpi__title", text: "Total Cases" }),
      el("p", { className: "kpi__value", text: fmtInt(summary.total) }),
      el("p", { className: "kpi__sub", text: this.state.keys().length ? "matching the filters" : "all firms" }),
    ]));

    (summary.date_splits || []).forEach((split) => this.kpis.appendChild(this._dateSplitCard(split)));
    summary.cards.forEach((card) => this.kpis.appendChild(this._distributionCard(card)));
  }

  _distributionCard(card) {
    const rows = card.items.map((item) => this._row({
      label: item.label, count: item.count, pct: item.pct, tone: item.tone,
      onClick: () => this.state.apply({ [`f.${card.column}`]: [item.value] }),
    }));
    const values = card.items.filter((i) => i.value !== BLANK).length;
    return el("article", { className: card.wide ? "kpi kpi--wide kpi--scroll" : "kpi" }, [
      el("h3", { className: "kpi__title" }, [
        card.title,
        card.wide ? el("span", { className: "kpi__title-hint", text: ` · ${values} values` }) : null,
      ]),
      el("div", { className: "kpi__rows" }, rows),
      card.missing_in && card.missing_in.length
        ? el("p", { className: "kpi__note", text: `No such field in GHL for ${card.missing_in.join(", ")}` })
        : null,
    ]);
  }

  /** For a date-group filter (e.g. Settlement or UM Date): how many matched by each date. */
  _dateSplitCard(split) {
    const tones = ["info", "warn", "good"];
    const rows = split.items.map((item, i) => el("div", { className: "kpi__row kpi__row--static" }, [
      el("span", { className: `dot dot--${tones[i] || "muted"}` }),
      el("span", { className: "kpi__label", text: item.label }),
      el("span", { className: "kpi__count", text: fmtInt(item.count) }),
      el("span", { className: "kpi__pct", text: fmtPct(item.pct) }),
    ]));
    const range = [split.from, split.to].filter(Boolean).join(" → ");
    return el("article", { className: "kpi kpi--split" }, [
      el("h3", { className: "kpi__title", text: split.title }),
      el("div", { className: "kpi__rows" }, rows),
      el("p", { className: "kpi__note", text: `${range}. Amounts below only count the date that falls in this range.` }),
    ]);
  }

  _row({ label, count, pct, tone, onClick }) {
    return el("button", {
      className: "kpi__row", attrs: { type: "button", title: `Show these ${fmtInt(count)} cases` }, on: { click: onClick },
    }, [
      el("span", { className: `dot dot--${tone || "muted"}` }),
      el("span", { className: "kpi__label", text: label }),
      el("span", { className: "kpi__count", text: fmtInt(count) }),
      el("span", { className: "kpi__pct", text: fmtPct(pct) }),
    ]);
  }

  // ── Money ──────────────────────────────────────────────────────────────
  _renderMoney(cards) {
    clear(this.money);
    cards.forEach((card) => {
      this.money.appendChild(el("button", {
        className: "money", attrs: { type: "button", title: `Show the cases counted in ${card.title}` },
        on: { click: () => this.state.apply(this._moneyParams(card)) },
      }, [
        el("span", { className: "money__title", text: card.title }),
        el("span", { className: "money__value", text: fmtMoneyCompact(card.total), title: fmtMoney(card.total) }),
        el("span", {
          className: "money__sub",
          text: card.count ? `${fmtInt(card.count)} cases · avg ${fmtMoney(card.average)} · median ${fmtMoney(card.median)}` : "no amounts yet",
        }),
        card.combined_from
          ? el("span", { className: "money__dated", text: `${card.combined_from.join(" + ")} with their own date in range (not GHL's Total field)` })
          : card.dated_by ? el("span", { className: "money__dated", text: `only where ${card.dated_by} is in range` }) : null,
      ]));
    });
  }

  /** Filter that reproduces exactly the cases a money card counted. */
  _moneyParams(card) {
    const params = { [`${card.column}.has`]: ["yes"] };
    if (card.date_column) {
      params[`${card.date_column}.from`] = card.window_from ? [card.window_from] : [];
      params[`${card.date_column}.to`] = card.window_to ? [card.window_to] : [];
    }
    return params;
  }

  // ── Breakdowns ─────────────────────────────────────────────────────────
  _renderBreakdowns(list) {
    clear(this.breakdowns);
    list.forEach((breakdown) => {
      const max = Math.max(1, ...breakdown.items.map((i) => i.count));
      const bars = breakdown.items.map((item) => {
        const fill = el("span", { className: "bar__fill" });
        fill.style.width = `${Math.max(2, (100 * item.count) / max)}%`;
        const content = [
          el("span", { className: "bar__label", text: item.label, title: item.label }),
          el("span", { className: "bar__track" }, [fill]),
          el("span", { className: "bar__count", text: fmtInt(item.count) }),
        ];
        return breakdown.filterable
          ? el("button", { className: "bar", attrs: { type: "button" }, on: { click: () => this.state.apply({ [`f.${breakdown.column}`]: [item.value] }) } }, content)
          : el("div", { className: "bar" }, content);
      });

      const footer = [];
      if (breakdown.others) footer.push(`+${fmtInt(breakdown.others)} in ${fmtInt(breakdown.others_values)} more values`);
      if (breakdown.blank) footer.push(`${fmtInt(breakdown.blank)} blank`);

      this.breakdowns.appendChild(el("article", { className: "breakdown" }, [
        el("h3", { className: "breakdown__title", text: breakdown.title }),
        bars.length ? el("div", { className: "bar-list" }, bars) : el("p", { className: "text-muted", text: "No values" }),
        footer.length ? el("p", { className: "breakdown__foot", text: footer.join(" · ") }) : null,
      ]));
    });
  }

  // ── Data quality ───────────────────────────────────────────────────────
  _renderQuality(checks) {
    clear(this.quality);
    const issues = checks.filter((c) => c.count > 0);
    this.qualityHint.textContent = issues.length ? `${issues.length} things to review` : "all clear";
    checks.forEach((check) => {
      const clickable = check.params && check.count > 0;
      const note = check.missing_in && check.missing_in.length ? `not a GHL field in ${check.missing_in.join(", ")}` : "";
      const content = [
        el("span", { className: `dot dot--${check.count ? (check.kind === "blank" ? "warn" : "bad") : "good"}` }),
        el("span", { className: "quality__label", text: check.label }),
        note ? el("span", { className: "quality__note", text: note }) : null,
        el("span", { className: "quality__count", text: fmtInt(check.count) }),
      ];
      this.quality.appendChild(clickable
        ? el("button", { className: "quality", attrs: { type: "button" }, on: { click: () => this.state.apply(check.params) } }, content)
        : el("div", { className: "quality quality--static" }, content));
    });
  }
}
