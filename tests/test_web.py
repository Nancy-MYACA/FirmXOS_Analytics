"""HTTP layer: endpoints, security headers, exports."""

import csv
import io

from openpyxl import load_workbook


def test_page_and_security_headers(client):
    resp = client.get("/")
    assert resp.status_code == 200
    csp = resp.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert b"<script>" not in resp.data            # no inline scripts
    assert b" onclick=" not in resp.data           # no inline handlers
    assert b' style="' not in resp.data             # no inline styles


def test_meta_and_options(client):
    meta = client.get("/api/meta").get_json()
    assert [s["label"] for s in meta["sections"]] == [
        "General", "Responsables", "Limits / Liability", "Treatment", "Credit", "Pipelines", "Settlement / Tender", "Reductions"]
    assert meta["columns"]["credit_due_date"]["mapped"] is False
    assert meta["date_groups"][0]["key"] == "any_settlement_date"
    opts = client.get("/api/options").get_json()
    assert {o["value"] for o in opts["options"]["firm"]} == {"DTL", "Zentory"}


def test_cases_paging_sorting(client):
    data = client.get("/api/cases?sort=matter_number&dir=asc&page_size=25").get_json()
    assert data["total"] == 4
    assert [r["cells"]["matter_number"] for r in data["rows"]] == ["101", "102", "104", "201"]
    assert data["rows"][0]["url"].endswith("/v2/location/locD/contacts/detail/c1")
    filtered = client.get("/api/cases?f.firm=Zentory").get_json()
    assert filtered["total"] == 1


def test_summary_endpoint_respects_filters(client):
    data = client.get("/api/summary?f.state=TX").get_json()
    assert data["summary"]["total"] == 2


def test_detail_and_404(client):
    detail = client.get("/api/cases/dtl/c1").get_json()
    assert detail["firm_label"] == "DTL" and "invalid:accident_date" in detail["issues"]
    assert client.get("/api/cases/dtl/nope").status_code == 404


def test_csv_export_has_every_column_and_neutralises_formulas(client, catalog):
    resp = client.get("/export/csv?f.firm=DTL")
    assert resp.status_code == 200 and "attachment" in resp.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(resp.data.decode("utf-8-sig"))))
    header, body = rows[0], rows[1:]
    assert len(header) == len(catalog.columns) + 4
    assert header[2:5] == ["Matter #", "GHL Contact ID", "Clio Matter ID"] and header[-2:] == ["Source", "Record Link"]
    by_matter = {r[2]: r for r in body}
    assert by_matter["101"][3] and by_matter["101"][4] == ""          # GHL: contact id, no matter id
    assert "BI Claim (Limits / Liability)" in header and "BI Claim (Pipelines)" in header
    assert len(body) == 3
    notes = header.index("Treatment Notes")
    assert body[[r[header.index("Matter #")] for r in body].index("101")][notes].startswith("'=")


def test_xlsx_export(client, catalog):
    resp = client.get("/export/xlsx")
    ws = load_workbook(io.BytesIO(resp.data)).active
    assert ws["A1"].value == "General" and ws["A2"].value == "Firm"
    assert ws.max_row == 2 + 4
    assert ws.max_column == len(catalog.columns) + 4
    assert [ws.cell(2, i).value for i in (3, 4, 5)] == ["Matter #", "GHL Contact ID", "Clio Matter ID"]
    assert all(ws.cell(r, 4).value and ws.cell(r, 5).value is None for r in range(3, ws.max_row + 1))


def test_unknown_export_format(client):
    assert client.get("/export/pdf").status_code == 404


def test_refresh_requires_post(client):
    assert client.get("/api/refresh").status_code == 405
    assert client.post("/api/refresh").status_code == 200


def test_cases_endpoint_sorts_matter_numerically_and_or_filter(client):
    data = client.get("/api/cases?sort=matter_number&dir=desc").get_json()
    assert [r["cells"]["matter_number"] for r in data["rows"]] == ["201", "104", "102", "101"]
    nov = client.get("/api/summary?any_settlement_date.from=2026-11-01&any_settlement_date.to=2026-11-30").get_json()
    assert nov["summary"]["total"] == 3 and nov["summary"]["date_splits"]
    export = client.get("/export/csv?any_settlement_date.from=2026-11-01&any_settlement_date.to=2026-11-30")
    assert export.data.decode("utf-8-sig").count("\n") == 1 + 3


def test_status_endpoint_never_triggers_a_load(app, client):
    # before anything loaded: no status, and no GHL read happened
    assert client.get("/api/status").get_json() == {"status": None}
    client.get("/api/options")
    status = client.get("/api/status").get_json()["status"]
    assert status["refreshing"] is False and {f["firm"] for f in status["firms"]} == {"dtl", "zentory", "cw"}
    assert "refreshing" in client.get("/api/summary").get_json()["status"]
