# FirmXOS Case Dashboard

One organised, **read-only** view of every case across the GHL sub-accounts
(DTL, Zentory, ZenXOS, CW), laid out like `Mapping.xlsx`:

* **Summary strip**: total cases, Status (Open / Pending / Closed), Good / Bad / Pending,
  Credit Status, Initial Visit Completed, Client / File Status groups, and settlement
  money totals. Every number is clickable and filters the page to exactly those cases.
* **Breakdowns**: bar lists by Client Status, Firm, Case Manager, Intake, Attorney, State,
  Referral Source, Case Status 1, Liability and BI Limit. Click a bar to filter.
* **Data Quality**: missing Client Status, Status, Case Status 2, CM, Intake and so on,
  plus dates and visit counts that were typed wrong in GHL. Click one to see those cases.
* **Filters**: Firm, Intake, Case Manager, State, Status, Case Status 2, Client Status and
  Case Received Date sit up top. **More filters** holds every other field, grouped by
  section. Every list has a `(Blank)` option for finding cases with nothing filled in.
  Filters show up in the URL, so you can bookmark a filtered view or send it to someone.
* **Search several matters at once**: in the Search box, type Matter #s separated by commas,
  press Enter after each one, or paste a column copied from Excel. Each Matter # is then
  matched **exactly**: 1628 never pulls in 11628, and 2785 does find a Clio number like
  2785-Smith. A banner above the client list shows how many were found, lists the ones
  that weren't, and points out numbers that exist in more than one firm (with "Only
  Zentory" / "Only DTL" buttons). The export gives exactly those cases. One single entry
  still searches as before (name or Matter # *containing* it).
* **Settlement or UM Date** filter (top row): shows a case when *either* its Settlement
  Date *or* its UM Date falls in the range, and every date range has quick picks (This
  month, Last month, Last 30 days, This year). While it's on, a card shows how many cases
  matched by Settlement only, UM only, or Both. The money cards then count each amount by
  its own date, so a case whose UM settled this month doesn't add its earlier main
  settlement to this month's total. Click a money card to see exactly the cases it counted.
* **Client list**: has one tab per sheet section (General, Responsables, Limits / Liability,
  Treatment, Credit, Pipelines, Settlement / Tender) plus an **All fields** tab. Firm,
  Client Name and Matter # stay visible on every tab. Click a client name to see all of
  that case's fields, with a link to open the contact in GHL.
* **Export**: CSV or Excel of the filtered list. It always includes **every field**
  (all sections), plus the GHL contact id and link.

Two more reports sit in the left menu. They were moved in from the standalone
**FirmXos_NewLeads** app (Dec 2026) with their rules unchanged, and cover the four
GHL firms (Legacy Zentory and Legacy DTL have no GHL sub-account):

* **New Leads**: leads per firm by month and by day, by Referral Source and by
  Accident State, with this year's, this month's, yesterday's and daily-average
  counts. It has the same rules as `FirmXos Data Tracking/scripts/generate_new_leads_report.py`:
  * a lead is a contact with the firm's case tag, dated by **Case Received Date**;
  * DTL uses its curated *Referral Source - Converted* field (falling back to the raw
    one when it's blank), and the other firms use the raw field, cleaned;
  * Lambo gets its own tab, carved out of DTL;
  * referral rollups are in `mappings/referral_source_aliases.json`.
* **Pipeline & Stage**: every tagged case and each GHL pipeline/stage it's in, with
  days in stage and days on pipeline. It has a stage summary you can click to filter,
  filters, a per-case or per-pipeline view, and a CSV export. Counts match the GHL
  pipeline board (the opp status filter defaults to *All*).

Both tabs keep their report for 15 minutes. After that, the old copy is still shown
instantly while a fresh one is read in the background, and it swaps in by itself
without clearing your filters. **Refresh** forces a new read, at most once a minute,
which protects GHL's rate limit (shared with n8n).

## Run it on your computer

1. Double-click **`Run Case Dashboard.bat`**.
   * The first time, it creates the `venv` folder and installs the requirements.
   * It then opens http://127.0.0.1:5050 in your browser.
2. Sign in with your normal FirmXOS account (the same one you use for the other tools).
3. The first page load reads every firm from GHL, which takes about 20 seconds (longer when GHL is
   slow). After that the page never waits for GHL. Every 15 minutes the data is re-read in the
   background while you keep working, the top bar says "updating in background…", and the new
   numbers appear by themselves. Press **Refresh** to read GHL right now.
4. Filter dropdowns apply when you close them (**Apply** / **Done**, Enter, or click outside),
   so ticking several values runs one update. Date filters and the search box apply right away.

`.env` holds the GHL keys, so never share it and never commit it. A ready-to-use `.env`
was created from the account files in `FirmXos Data Tracking/accounts/`.
`.env.example` lists every setting with an explanation.

## Legacy Zentory (Clio)

Legacy Zentory has no GHL sub-account, so the dashboard reads it straight from Clio and
shows it as a fifth firm, **Legacy Zentory**, with the same filters, summary and export.
Its columns follow the "Legacy Zentory" row of `Mapping.xlsx` (see `clio_fields` in
`mappings/firms.json`). The Pipelines columns are GHL-only, so they're blank for it. Its
"Client Location" is turned into a two-letter state; locations that can't be read stay as
typed and show up in Data Quality. Every Clio matter counts as a case, and you can narrow
it with the Status filter.

To check the mapping against the real Clio, double-click **`Check Legacy Clio.bat`**. It
writes `clio_check_result.txt`, which lists the fields found, how often each is filled, and
the top values. It contains no client names, no matter numbers and no keys.

## Legacy DTL (Clio) — added 2026-12-10

A sixth firm, **Legacy DTL**, read from its own Clio with the `CLIO_LEGACY_DTL` token-broker
link (same safety rules as below). Its columns follow the "Legacy DTL" row of `Mapping.xlsx`:

| Dashboard column | Legacy DTL Clio field |
|---|---|
| Client Name / Matter # / Case Received / Status / Attorney | Client, Number (display), Open Date, Status, Responsible Attorney |
| State | matter **Location** (there is no "Client Location" field), turned into a state |
| Accident Date | **Date of Loss** (there is no "Accident Date" field) |
| Client / File Status | **Client Status** (there is no "File Status" field) |
| Referral Source / Intake / Case Manager | Referred by / Intake / Case Manager |
| BI Claim / BI Limit / Liability / UM Limit | BI- Def Claim # / BI- Def Limits / Liability / Med Pay/UM/WL/Rental |
| Hospital / EMS | Hospital/DOS / EMS, as **Yes / No** (a name or yes → Yes; no, none, n/a → No; "Pending" and "Unk" stay as Pending / Unknown) |
| Total Visits / Treatment Notes | Total Visits / NEW Treatment Status |
| Settlement / Date, UM / Date | BI Settlement Amount / Date, UM Settlement Amount / Date |
| Total Amount | Settlement + UM (Clio has no total field — same now for Legacy Zentory) |
| Reduction Specialist | Reductions |

* State: Legacy DTL's Location is mostly typed as a city or region ("Miami", "S FLA: Miami-Dade…",
  "Dekalb County"), so `services/us_states.py` also knows common cities/counties. Street
  addresses with no city ("NE 2 Ave & NE 40 St") can't be placed and show in Data Quality.
* Retired dropdown options: Clio's API doesn't return some old Intake / Reductions / Client
  Status options that matters still hold. Their text (from the Clio export) is in
  `clio_retired_options` in `firms.json`; Clio's own list always wins.
* Clio field list: if Clio refuses the full list, each field is tried on its own and every one
  the account allows is kept (`models/clio/repository.py`).
* Check it against the real Clio with **`Check Legacy DTL Clio.bat`**; export every matter and
  field to Excel with **`Export Legacy DTL Clio.bat`** (saved in `exports/`, kept out of git).

**How the Clio credential stays safe**
* `CLIO_LEGACY_ZENTORY` / `CLIO_LEGACY_DTL` (the token-broker links) only lives in `.env` / Vercel settings, and
  `.gitignore` keeps `.env` out of GitHub.
* The link and the Clio token stay on the server. They're never sent to the browser,
  logged, or put in an error message (the code removes them from errors), and the token is
  only sent to `app.clio.com`.
* The Clio client can only read (GET). It has no way to change anything in Clio.
* The link itself is the secret: anyone who has it can get a Clio token. Use a long random
  `auth` value on the broker, and change it if it was ever shared or shown.

## Settlement & Reductions tab

Left menu → **Settlement & Reductions** (`/settlement-reductions`). Uses the same cached cases as
Cases Overview (no extra GHL/Clio calls). Rules live in `mappings/settlement_reductions.json`.

- **Settled in a month** = Settlement (Actual Settlement, by Settlement/Tendered Date) + UM (by UM
  Date), each amount in the month of its own date — the same numbers as Cases Overview's
  "Settlement or UM Date" filter + Total Amount card (checked live: Nov 2026 = 68 cases, $2,180,952.65).
- **Reduction Complete Date** (new column, Reductions section) = the earliest of GHL's
  "Reductions Complete – …" / "Reductions Completed – Payment Processing" date stamps
  (`combine: "earliest"` in columns.json).
- **Reduction state** of each settled case: *complete* (has that date) · *complete, date not recorded*
  (Client / File Status is one of `complete_statuses`, incl. Zentory's "Pending checks to be
  disbursed", but no stamp) · *pending* (everything else).
- GHL only began stamping these dates on **2026-10-08**, so completions before then have no month.
- Page: KPIs, a stacked column per settlement month, the settle-month × completion-month matrix,
  status counts by month, and a click-through case list (links to GHL / Clio). Filters: Year, Firm,
  Case Manager and Accident State (pick one or many, same picker as Cases Overview; `filters` in the
  JSON). Each list shows the year's settled cases narrowed by the other filters. Cases / Amount toggle.
- **Export:** "Export year (Excel)" downloads every settled case in the year with the current filters;
  each clicked list has Export Excel / Export CSV for exactly those rows
  (`/export/settlement-reductions/<xlsx|csv>?…&sel.month=&sel.rstate=&sel.complete_month=&sel.status=`,
  `services/settlement_export.py`). The Excel file has a total row and an "About this export" sheet.
- Code: `services/settlement_reduction_service.py`, `controllers/settlement.py`,
  `templates/settlement/`, `static/css/settlement.css`, `static/js/settlement/`,
  tests in `tests/test_settlement_reductions.py`.

## Read-only guarantee

The dashboard **cannot change anything in GHL or Clio**. The GHL client in
`models/ghl/client.py` only has `get()` and `search()`, and the Clio client in
`models/clio/client.py` only has GET methods. Any other request (create, update,
delete, tag, move) is blocked before it leaves the app. `tests/test_read_only.py` checks this.

## Deploy on Vercel

Vercel hosts the app on the web. Each project there has a settings page where you
store secret values (like a lockbox), and the app reads them instead of `.env`.

1. Push this folder to its own GitHub repo. Run `git status` first and confirm `.env`
   is **not** listed.
2. In Vercel, choose **New Project**, then import the repo. Vercel finds the Flask `app` in `app.py`
   automatically, so no extra setup file is needed.
3. Under **Settings → Environment Variables**, add the same names as `.env.example`:
   `SECRET_KEY` (a new random value), the eight `GHL_*` keys and locations, `CLIO_LEGACY_ZENTORY`, `CLIO_LEGACY_DTL`,
   `DATABASE_URL` (use the Supabase *Transaction Pooler* URL, port 6543),
   `SSO_SHARED_SECRET`, `FIRMXOS_PORTAL_URL`. **Do not** set `FLASK_ENV` or `LOCAL_DEV_NO_AUTH`.
4. Connect it to the FirmXOS Portal. It sits behind the **FirmXOS Analytics** card
   (`analytics_tool`, already in FirmXOS_Auth's `APP_CHOICES`), so whoever has access to that
   card gets in here. In **FirmXOS_Auth's** Vercel project, set `ANALYTICS_TOOL_URL` to this
   app's Vercel address, make sure `SSO_SHARED_SECRET` is the same value in both projects, then
   redeploy FirmXOS_Auth. The card changes from "Not connected yet" to "Launch →".

On Vercel, each server instance keeps its own copy of the data for 15 minutes. A "cold"
instance needs about 20 seconds for its first load (Pipeline & Stage: about a minute,
because it reads every pipeline's opportunities). The two report tabs use the same
`GHL_*` keys as Cases Overview, so the keys need **View Contacts, View Custom Fields
and View Opportunities/Pipelines**. Nothing else is needed.

## Changing what the dashboard shows (no code)

| To change… | Edit |
|---|---|
| Columns, sections, which GHL field feeds a column, filters | `mappings/columns.json` |
| A firm's credentials prefix, case tag, or a field name that differs per firm | `mappings/firms.json` |
| Summary cards, breakdowns, data-quality checks | `mappings/summary.json` |
| New Leads referral rollups, which referral field each firm uses, split-out firms (Lambo) | `mappings/referral_source_aliases.json` |

Field names match GHL ignoring capitals and spaces. For example, the sheet's
"Status (Open/Closed/Pending)" finds GHL's "Status (Open / Closed / Pending)".

## How it's built (MVC monolith)

```
app.py                 Flask app factory + module-level `app` for Vercel
config.py              settings from environment
models/                domain objects and data access
  ghl/client.py        read-only GHL HTTP client (retries 429/5xx)
  ghl/repository.py    custom fields, users, pipelines, case contacts, opportunities for one location
  intake/              New Leads + Pipeline & Stage data: contacts, pipelines, referral config
  case.py, column.py, firm.py, user.py, base.py
services/              business logic, one job per class
  firm_context.py      resolves the sheet's field names to each firm's GHL field ids
  case_mapper.py       GHL contact -> typed Case
  value_parsers.py     dates / money / text cleanup + data-quality flags
  case_source.py       loads one firm (fail soft: one firm down doesn't block others)
  case_service.py      parallel load of all firms, 15-minute cache, name canonicalisation
  filter_service.py    query-string filters (shared by table, summary and export)
  summary_service.py   KPI strip, breakdowns, data quality
  table_service.py     sorting + pagination
  export_service.py    CSV / Excel exporters (formula-injection safe)
  presenter.py         how values are displayed
  intake/              New Leads + Pipeline & Stage report rules and their cache
  container.py         wires everything together (dependency injection)
controllers/           HTTP only: dashboard page, /api/*, /export/*, /auth/*,
                       intake.py (/new-leads, /pipeline-stages, /api/intake/*)
templates/             Jinja views (base, login, dashboard partials)
static/css, static/js  separate CSS and ES-module JS files (no inline scripts or styles;
                       the Content-Security-Policy blocks them)
tests/                 offline tests (no GHL calls)
```

The SOLID principles show up like this:
* **Single responsibility**: every class above does one job.
* **Open/closed**: new columns, filters and summary cards come from JSON, and a new
  export format is one new class.
* **Liskov substitution**: tests swap in a fake GHL repository with the same interface.
* **Interface segregation**: `CaseSource` and `Exporter` are small protocols.
* **Dependency inversion**: services receive their collaborators through `services/container.py`.

## Data notes (from profiling the live GHL data, 30 Nov 2026)

* Cases = contacts tagged `application submitted via api` (DTL, ZenXOS, CW) or
  `form submitted` (Zentory). That came to 3,415 / 2,789 / 88 / 84 = 6,376 cases.
* **Case Status 2 (Good/Bad/Pending) and Case Status 1 exist only in DTL.** The summary
  says so, and the blank counts in Data Quality only include DTL.
* **Status (Open / Closed / Pending)** is filled for 2,058 DTL cases. For Zentory, ZenXOS
  and CW the field exists but is empty. Zentory's "Matter Status" field does have values,
  so if you want to use it as a fallback, add `"Matter Status"` after the Status name in
  `columns.json`.
* **Credit Due Date** has no GHL field in the sheet, so it shows as "not mapped".
* Zentory, ZenXOS and CW have one generic "B4) Rideshare Backend Pipeline". It isn't split
  into client and defendant, so it isn't mapped to either rideshare column.
* Typos are flagged, not guessed. Examples: an accident date in year 0026, Initial Visit
  dates like 0007-11-25, a phone number typed into Total Visit, and "Last Visit" values
  with no year. You can find them under **Data Quality**.
* Spelling and capitalisation variants are merged into one value, so
  "JOSHUA RASCO" and "Joshua Rasco" count as one case manager.

## Tests

```
venv\Scripts\python -m pip install -r requirements-dev.txt
venv\Scripts\python -m pytest -q
```
