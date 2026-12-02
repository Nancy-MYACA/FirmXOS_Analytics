/**
 * main.js — Entry point: wires the views together.
 *
 *   FilterState  <->  FiltersView (controls + chips)
 *        |                SummaryView (KPI strip, clicks apply filters)
 *        +---> on change: TableView (client list) + summary reload
 */
import { ApiClient } from "./api.js";
import { debounce } from "./dom.js";
import { DetailDrawer } from "./drawer.js";
import { FiltersView, filterDefs, paramKeysFor } from "./filters.js";
import { FilterState } from "./state.js";
import { StatusView } from "./status.js";
import { SummaryView } from "./summary.js";
import { TableView } from "./table.js";

const api = new ApiClient();
const loadingPanel = document.getElementById("loadingPanel");
const errorPanel = document.getElementById("errorPanel");
const updatingPill = document.getElementById("updatingPill");

// "Updating results…" stays visible while any reload is in flight.
let inFlight = 0;
async function withUpdating(work) {
  inFlight += 1;
  updatingPill.hidden = false;
  document.body.classList.add("is-updating");
  try {
    return await work();
  } finally {
    inFlight -= 1;
    if (inFlight === 0) {
      updatingPill.hidden = true;
      document.body.classList.remove("is-updating");
    }
  }
}

const dropdownOpen = () => Boolean(document.querySelector(".ms__popover:not([hidden])"));

function showError(err) {
  if (err && err.name === "AbortError") return;
  errorPanel.textContent = err && err.message ? err.message : "Something went wrong.";
  errorPanel.hidden = false;
}

async function start() {
  loadingPanel.hidden = false;
  try {
    const meta = await api.get("/api/meta");
    const allowed = new Set(["q", "issue", ...Object.values(filterDefs(meta)).flatMap(paramKeysFor)]);
    const state = FilterState.fromLocation(window.location, (key) => allowed.has(key));

    // First call triggers the GHL read (slow once; after that data is served instantly
    // and re-read in the background).
    const { options, status } = await api.get("/api/options");
    loadingPanel.hidden = true;

    const drawer = new DetailDrawer({ api });
    const filters = new FiltersView({ meta, options, state });
    const summary = new SummaryView({ meta, state });
    const table = new TableView({ meta, api, state, drawer });
    table.onError = showError;

    let statusView = null;
    let summaryController = null;
    const loadSummary = async () => {
      if (summaryController) summaryController.abort();
      summaryController = new AbortController();
      const data = await api.get("/api/summary", state.toSearchParams(), { signal: summaryController.signal });
      summary.render(data.summary);
      if (statusView) statusView.render(data.status);   // shows "updating in background…" when it applies
    };

    const reloadAll = () => withUpdating(async () => {
      errorPanel.hidden = true;
      try {
        await Promise.all([loadSummary(), table.load()]);
      } catch (err) {
        showError(err);
      }
    });

    const reloadWithNewOptions = async () => {
      const fresh = await api.get("/api/options");
      filters.setOptions(fresh.options);
      await reloadAll();
    };

    // New background data arrived: swap it in, but never under an open dropdown
    // (that would throw away the boxes someone is ticking).
    const applyNewData = async () => {
      if (dropdownOpen()) {
        setTimeout(applyNewData, 2000);
        return;
      }
      await reloadWithNewOptions();
    };

    statusView = new StatusView({ api, onRefreshed: reloadWithNewOptions, onNewData: applyNewData });
    statusView.render(status);

    const onFiltersChanged = debounce(() => {
      state.syncToUrl();
      table.resetPage();
      reloadAll();
    }, 150);
    state.onChange(onFiltersChanged);

    await reloadAll();
  } catch (err) {
    loadingPanel.hidden = true;
    showError(err);
  }
}

start();
