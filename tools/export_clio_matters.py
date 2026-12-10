"""
tools/export_clio_matters.py — Read-only export of every matter in a Clio account
(standard attributes + every matter custom field) to Excel, for mapping a new firm.

Run:  venv\\Scripts\\python -m tools.export_clio_matters CLIO_LEGACY_DTL "Legacy DTL"

Uses the dashboard's own GET-only Clio client. The token-broker link in .env is
never printed or written. The output holds client names, so it goes to exports/
(git-ignored).
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from models.clio.client import ClioApiError, ClioTokenProvider, ReadOnlyClioClient  # noqa: E402
from models.clio.repository import ClioAccountRepository, PAGE_LIMIT  # noqa: E402

CFV = "custom_field_values{id,value,field_name,field_type,custom_field{id},picklist_option{id,option}}"

STANDARD = [  # (column header, path in the matter JSON)
    ("Matter Number", "display_number"), ("Clio Matter ID", "id"), ("Number", "number"),
    ("Client", "client.name"), ("Client ID", "client.id"), ("Description", "description"),
    ("Status", "status"), ("Open Date", "open_date"), ("Pending Date", "pending_date"),
    ("Close Date", "close_date"), ("Location", "location"), ("Practice Area", "practice_area.name"),
    ("Matter Stage", "matter_stage.name"), ("Responsible Attorney", "responsible_attorney.name"),
    ("Originating Attorney", "originating_attorney.name"), ("Responsible Staff", "responsible_staff.name"),
    ("Group", "group.name"), ("Statute of Limitations", "statute_of_limitations.due_at"),
    ("Billable", "billable"), ("Billing Method", "billing_method"),
    ("Created", "created_at"), ("Updated", "updated_at"),
]


def read_env(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name]
    for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:]
        if "=" in line and not line.startswith("#"):
            key, val = line.split("=", 1)
            if key.strip() == name:
                return val.strip().strip('"').strip("'")
    return ""


def path_value(obj, path):
    for part in path.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(part)
    return obj


def ref_id(value):
    if isinstance(value, dict):
        value = value.get("id")
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text if text.isdigit() else None


OPTIONAL_FIELDS = [
    "display_number", "number", "description", "status", "open_date", "pending_date", "close_date",
    "location", "billable", "billing_method", "created_at", "updated_at",
    "statute_of_limitations{due_at,status}", "client{id,name}", "responsible_attorney{name}",
    "originating_attorney{name}", "responsible_staff{name}", "matter_stage{name}",
    "practice_area{name}", "group{name}",
]
CFV_CHOICES = [
    CFV,
    "custom_field_values{id,value,field_name,field_type,picklist_option{id,option}}",
    "custom_field_values{id,value,field_name,field_type}",
]


def _accepted(client, field: str) -> bool:
    try:
        client.get("/matters.json", {"fields": "id," + field, "limit": 1})
        return True
    except ClioApiError as exc:
        if exc.status == 400:
            return False
        raise


def matter_field_list(client) -> str:
    """Ask Clio for everything at once; if it says no, test each field alone and keep the ones it accepts."""
    full = "id," + ",".join(OPTIONAL_FIELDS) + "," + CFV
    if _accepted(client, full[3:]):
        return full
    kept = [f for f in OPTIONAL_FIELDS if _accepted(client, f)]
    dropped = [f.split("{")[0] for f in OPTIONAL_FIELDS if f not in kept]
    if dropped:
        print("Clio does not allow these matter fields for this account: " + ", ".join(dropped))
    cfv = next((c for c in CFV_CHOICES if _accepted(client, c)), CFV_CHOICES[-1])
    return "id," + ",".join(kept) + "," + cfv


def fetch_matters(client, repo):
    fields = matter_field_list(client)
    body = client.get("/matters.json", {"fields": fields, "limit": PAGE_LIMIT, "order": "id(asc)"})
    total = int(((body.get("meta") or {}).get("records")) or 0)
    matters = list(body.get("data") or [])
    while True:
        nxt = (body.get("meta") or {}).get("paging", {}).get("next")
        if not nxt:
            break
        body = client.get_next(nxt)
        matters.extend(body.get("data") or [])
        print(f"  {len(matters)} / {total} matters", flush=True)
    return list({m["id"]: m for m in matters if m.get("id") is not None}.values())


def main(env_name: str, label: str) -> int:
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    broker = read_env(env_name)
    if not broker:
        print(f"{env_name} is empty or missing in .env")
        return 1
    client = ReadOnlyClioClient(ClioTokenProvider(broker))
    repo = ClioAccountRepository(client)
    try:
        who = (client.get("/users/who_am_i.json", {"fields": "name"}).get("data") or {}).get("name", "?")
        print(f"Connected to Clio as {who}")
        defs = repo.matter_custom_fields()
        print(f"{len(defs)} matter custom fields defined")
        matters = fetch_matters(client, repo)
        print(f"{len(matters)} matters read")
    except ClioApiError as exc:
        print(f"STOPPED: {exc}")
        return 1

    picklist = {str(o["id"]): o.get("option") for f in defs for o in (f.get("picklist_options") or []) if o.get("id") is not None}
    types = {f.get("name"): str(f.get("field_type") or "").lower() for f in defs}
    options = {f.get("name"): [o.get("option") for o in (f.get("picklist_options") or []) if not o.get("deleted_at")] for f in defs}

    contact_ids = set()
    for m in matters:
        for e in m.get("custom_field_values") or []:
            kind = str(e.get("field_type") or types.get(e.get("field_name"), "")).lower()
            v = e.get("value")
            if kind == "contact" and not (isinstance(v, dict) and v.get("name")) and ref_id(v):
                contact_ids.add(ref_id(v))
    contacts = repo.contact_names(contact_ids) if contact_ids else {}

    def readable(e):
        v, opt = e.get("value"), e.get("picklist_option")
        kind = str(e.get("field_type") or types.get(e.get("field_name"), "")).lower()
        if isinstance(opt, dict) and opt.get("option") not in (None, ""):
            return opt["option"]
        if isinstance(v, dict):
            return v.get("name") or v.get("display_number") or v.get("id")
        if kind == "picklist" and ref_id(v):
            return picklist.get(ref_id(v), f"(option id {v})")
        if kind == "contact" and ref_id(v):
            return contacts.get(ref_id(v), f"(contact id {v})")
        if isinstance(v, bool):
            return "Yes" if v else "No"
        return v

    # Custom field columns: every defined field (even if never filled) + any seen only on matters
    custom_names = sorted({f.get("name") for f in defs if f.get("name")}, key=str.lower)
    seen_extra = sorted({e.get("field_name") for m in matters for e in (m.get("custom_field_values") or [])
                         if e.get("field_name") and e.get("field_name") not in types}, key=str.lower)
    custom_names += seen_extra

    rows = []
    for m in sorted(matters, key=lambda m: str(m.get("display_number") or "")):
        row = {h: path_value(m, p) for h, p in STANDARD}
        for e in m.get("custom_field_values") or []:
            val = readable(e)
            if val not in (None, ""):
                row[e.get("field_name")] = val
        rows.append(row)

    std_headers = [h for h, _ in STANDARD if any(r.get(h) not in (None, "") for r in rows) or h in ("Matter Number", "Number", "Client", "Status")]
    headers = std_headers + custom_names

    def cell(v):
        if isinstance(v, (list, dict)):
            v = str(v)
        if isinstance(v, str):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                return date.fromisoformat(v)
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}T[\d:.]+([+-]\d{2}:\d{2}|Z)?", v):
                try:
                    return datetime.fromisoformat(v.replace("Z", "+00:00")).replace(tzinfo=None)
                except ValueError:
                    return v
            return ILLEGAL_CHARACTERS_RE.sub("", v)
        return v

    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3864")
    custom_fill = PatternFill("solid", fgColor="7B2C2C")

    ws = wb.active
    ws.title = "Matters"
    ws.append(headers)
    for r in rows:
        ws.append([cell(r.get(h)) for h in headers])
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=i)
        c.font, c.fill = head_font, (head_fill if h in std_headers else custom_fill)
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = max(12, min(40, len(str(h)) + 2))
        for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
            if isinstance(row[0].value, datetime):
                row[0].number_format = "yyyy-mm-dd hh:mm"
            elif isinstance(row[0].value, date):
                row[0].number_format = "yyyy-mm-dd"
    ws.row_dimensions[1].height = 45
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions

    fs = wb.create_sheet("Field Summary")
    fs.append(["Field", "Source", "Clio Type", "Matters Filled", "% Filled", "Distinct Values",
               "Top Values (count)", "Dropdown Options in Clio"])
    total = len(rows) or 1
    for h in headers:
        vals = [str(r.get(h)) for r in rows if r.get(h) not in (None, "")]
        cnt = Counter(vals)
        is_custom = h not in std_headers
        kind = types.get(h, "(not in field list)" if h in seen_extra else "") if is_custom else "standard"
        top = ""
        if vals and h not in ("Matter Number", "Clio Matter ID", "Number", "Client", "Client ID", "Description", "Created", "Updated"):
            if len(cnt) <= 60 or kind in ("picklist", "checkbox", "contact"):
                top = "; ".join(f"{v} ({n})" for v, n in cnt.most_common(15))
        fs.append([h, "Custom field" if is_custom else "Standard", kind, len(vals),
                   round(len(vals) / total, 3), len(cnt), ILLEGAL_CHARACTERS_RE.sub("", top)[:3000],
                   ILLEGAL_CHARACTERS_RE.sub("", "; ".join(o for o in options.get(h, []) if o))[:3000]])
    for i, w in enumerate([38, 13, 14, 14, 10, 14, 80, 60], start=1):
        fs.column_dimensions[get_column_letter(i)].width = w
        fs.cell(row=1, column=i).font, fs.cell(row=1, column=i).fill = head_font, head_fill
    for row in fs.iter_rows(min_row=2):
        row[4].number_format = "0%"
        row[6].alignment = row[7].alignment = Alignment(wrap_text=True, vertical="top")
    fs.freeze_panes = "B2"
    fs.auto_filter.ref = fs.dimensions

    st = wb.create_sheet("By Status")
    st.append(["Status", "Matters"])
    for s, n in Counter(r.get("Status") or "(blank)" for r in rows).most_common():
        st.append([s, n])
    st.append(["Total", len(rows)])
    st.cell(row=1, column=1).font = st.cell(row=1, column=2).font = Font(bold=True)
    st.column_dimensions["A"].width = 20

    out_dir = ROOT / "exports"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{label.replace(' ', '_')}_Clio_Matters_{date.today():%Y-%m-%d}.xlsx"
    wb.save(out)
    print(f"Saved {out.name}: {len(rows)} matters, {len(std_headers)} standard + {len(custom_names)} custom field columns")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "CLIO_LEGACY_DTL",
                  sys.argv[2] if len(sys.argv) > 2 else "Legacy DTL"))
