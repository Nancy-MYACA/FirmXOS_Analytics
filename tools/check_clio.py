"""
tools/check_clio.py — Read-only check of a Clio firm's mapping (Legacy Zentory, or
`python -m tools.check_clio legacy_dtl` / "Check Legacy DTL Clio.bat" for Legacy DTL).

Run:  venv\\Scripts\\python -m tools.check_clio            (or double-click "Check Legacy Clio.bat")

Uses the dashboard's own Clio code (same read-only client, same mapping in
mappings/firms.json) and writes clio_check_result.txt with:
  * whether the token broker and Clio answered
  * how many matters, by status
  * the Clio matter custom fields that exist (names and types)
  * for every dashboard column: which Clio field fed it, how often it's filled,
    the most common values for status-type fields, date ranges, amount totals,
    and how many values could not be read
It never writes the broker link, the token, client names or matter numbers.
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import Config  # noqa: E402  (loads .env)
from models.clio.client import ClioApiError, ClioTokenProvider, ReadOnlyClioClient  # noqa: E402
from models.clio.repository import ClioAccountRepository  # noqa: E402
from models.column import ColumnCatalog  # noqa: E402
from models.firm import FirmRegistry  # noqa: E402
from services.clio_mapper import ClioCaseMapper, ClioContextBuilder  # noqa: E402
from services.firm_context import normalize_field_name  # noqa: E402
from services.case_source import with_contact_names  # noqa: E402

PRIVATE_COLUMNS = {"client_name", "matter_number", "bi_claim", "treatment_notes", "credit_reason"}
OUT = ROOT / "clio_check_result.txt"


def main(firm_key: str = "legacy_zentory") -> int:
    lines: list[str] = []
    say = lines.append
    catalog = ColumnCatalog.from_file(Config.COLUMNS_FILE)
    firm = FirmRegistry.from_file(Config.FIRMS_FILE).get(firm_key)
    say(f"Clio check for: {firm.label if firm else firm_key}   ({date.today():%Y-%m-%d})")
    if not firm or firm.source != "clio":
        say("This firm is not set up as a Clio firm in mappings/firms.json.")
        return _finish(lines, 1)
    if not firm.is_configured:
        say(f"Missing credential: {firm.credential_env} is empty in .env")
        return _finish(lines, 1)

    tokens = ClioTokenProvider(firm.clio_token_url)
    client = ReadOnlyClioClient(tokens, base_url=Config.CLIO_API_URL)
    repo = ClioAccountRepository(client)
    try:
        tokens.token()
        say("Token broker: OK")
        who = client.get("/users/who_am_i.json", {"fields": "name"}).get("data") or {}
        say(f"Clio connection: OK (signed in as {who.get('name', '?')})")
        custom_fields = repo.matter_custom_fields()
        fetched = repo.matters()
    except ClioApiError as exc:
        say(f"STOPPED: {exc}")
        return _finish(lines, 1)

    say(f"Matters read: {len(fetched.matters)} (Clio reports {fetched.reported_total}); field list #{fetched.field_set_used}")
    say("By status: " + ", ".join(f"{k or '(blank)'} {v}" for k, v in Counter(m.get("status") for m in fetched.matters).most_common()))

    say("")
    say(f"Matter custom fields in this Clio account ({len(custom_fields)}):")
    for f in sorted(custom_fields, key=lambda f: f.get("name", "").lower()):
        say(f"  - {f.get('name')}  [{f.get('field_type')}]")

    ctx = ClioContextBuilder(catalog).build(firm, custom_fields)
    ctx = with_contact_names(repo, ctx, fetched.matters, firm.label)
    say("")
    say(f"Dropdown options known: {len(ctx.picklist_text)} (Clio stores the option id; the dashboard shows the text)")
    say(f"Contact names looked up: {len(ctx.contact_names)} (Clio stores a contact id; the dashboard shows the name)")
    say("A value Clio gives only as an id with no text is left blank and counted as 'flagged' below.")
    cases = [ClioCaseMapper(catalog).map(m, ctx) for m in fetched.matters]
    existing = {normalize_field_name(f.get("name", "")): f.get("name") for f in custom_fields}

    say("")
    say("Dashboard column  <-  Clio field   |  filled  |  details")
    for column in catalog.columns:
        if column.type == "pipeline" or column.source.kind == "firm":
            continue
        spec = firm.clio_fields.get(column.key)
        if spec is None:
            say(f"  {column.label:<30} (not in the sheet for this firm)")
            continue
        found = next((existing[normalize_field_name(n)] for n in spec.custom if normalize_field_name(n) in existing), None)
        origin = f'custom "{found}"' if found else ""
        if spec.sum:
            origin = "sum of " + " + ".join(spec.sum)
        if spec.standard:
            origin = (origin + " / " if origin else "") + f"standard {spec.standard}"
        if not found and spec.custom and not spec.standard:
            say(f"  {column.label:<30} <- NOT FOUND (looked for: {', '.join(spec.custom)})")
            continue
        values = [c.values.get(column.key) for c in cases]
        filled = sum(1 for v in values if v not in (None, ""))
        bad = sum(1 for c in cases if any(i.endswith(f":{column.key}") for i in c.issues))
        say(f"  {column.label:<30} <- {origin}  |  {filled}/{len(cases)}  |  {_details(column, values, bad)}")
    return _finish(lines, 0)


def _details(column, values, bad) -> str:
    present = [v for v in values if v not in (None, "")]
    note = f"{bad} unreadable" if bad else ""
    if not present or column.key in PRIVATE_COLUMNS:
        return note or "-"
    if column.type == "date":
        return f"{min(present):%m/%d/%Y} to {max(present):%m/%d/%Y}" + (f"; {note}" if note else "")
    if column.type in ("money", "number"):
        return f"total {sum(present):,.0f}, max {max(present):,.0f}" + (f"; {note}" if note else "")
    if column.key == "state":   # unrecognised locations may be street addresses: show codes only
        present = [v for v in present if isinstance(v, str) and len(v) == 2 and v.isupper()]
    top = Counter(str(v) for v in present).most_common(8)
    return "; ".join(f"{v} ({n})" for v, n in top) + (f"; {note}" if note else "")


def _finish(lines: list[str], code: int) -> int:
    text = "\n".join(lines) + "\n"
    OUT.write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved to {OUT.name}")
    return code


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
