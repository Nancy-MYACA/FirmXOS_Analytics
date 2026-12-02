/**
 * status.js — "Data as of" label, per-firm warnings, the Refresh button, and the
 * background-refresh watcher.
 *
 * When the server says a background re-read of GHL is running, this polls the
 * cheap /api/status endpoint. As soon as newer data is ready it calls
 * onNewData() so the page updates by itself; the person never has to wait or click.
 */
import { el, clear } from "./dom.js";
import { fmtTime } from "./format.js";

const POLL_MS = 10000;

export class StatusView {
  constructor({ api, onRefreshed, onNewData }) {
    this.api = api;
    this.onRefreshed = onRefreshed;
    this.onNewData = onNewData || onRefreshed;
    this.freshness = document.getElementById("freshness");
    this.banners = document.getElementById("firmBanners");
    this.button = document.getElementById("refreshBtn");
    this.button.addEventListener("click", () => this.refresh());
    this.loadedAt = null;
    this.pollTimer = null;
  }

  /** Render a status payload from any API response. */
  render(status) {
    if (!status) return;
    const isNewer = this.loadedAt && status.loaded_at !== this.loadedAt;
    if (!this.loadedAt || isNewer) this.loadedAt = status.loaded_at;

    const minutes = Math.round(status.ttl_seconds / 60);
    const counts = status.firms.filter((f) => f.ok).map((f) => `${f.label} ${f.cases.toLocaleString()}`).join(" · ");
    this.freshness.textContent = `GHL data as of ${fmtTime(status.loaded_at)}${status.refreshing ? " · updating in background…" : ""}`;
    this.freshness.title = `${counts}\nRe-read from GHL every ${minutes} min in the background, or press Refresh.`;
    this.freshness.classList.toggle("freshness--updating", Boolean(status.refreshing));

    clear(this.banners);
    status.firms.forEach((firm) => {
      let message = null;
      let tone = "warning";
      if (!firm.configured) { message = `${firm.label}: ${firm.error}`; tone = "info"; }
      else if (!firm.ok) { message = `${firm.label} could not be loaded — ${firm.error} Other firms are shown.`; tone = "danger"; }
      else if (!firm.complete) { message = `${firm.label}: GHL returned fewer contacts than it reported; numbers may be slightly low. Press Refresh.`; }
      if (message) this.banners.appendChild(el("div", { className: `flash flash--${tone}`, text: message }));
    });

    if (status.refreshing) this._startPolling();
    return isNewer;
  }

  _startPolling() {
    if (this.pollTimer) return;
    const shownAt = this.loadedAt;
    this.pollTimer = setInterval(async () => {
      try {
        const { status } = await this.api.get("/api/status");
        if (!status) return;
        if (status.loaded_at !== shownAt) {
          this._stopPolling();
          this.render(status);
          await this.onNewData();
        } else if (!status.refreshing) {
          this._stopPolling();          // refresh failed; keep showing the previous data
          this.render(status);
        }
      } catch (err) {
        if (err.status === 401) this._stopPolling();
      }
    }, POLL_MS);
  }

  _stopPolling() {
    clearInterval(this.pollTimer);
    this.pollTimer = null;
  }

  async refresh() {
    this.button.disabled = true;
    this._stopPolling();
    this.freshness.textContent = "Reading GHL…";
    try {
      const { status } = await this.api.post("/api/refresh");
      this.render(status);
      await this.onRefreshed();
    } catch (err) {
      this.freshness.textContent = `Refresh failed: ${err.message}`;
    } finally {
      this.button.disabled = false;
    }
  }
}
