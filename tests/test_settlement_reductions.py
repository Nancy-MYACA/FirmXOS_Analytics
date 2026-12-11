"""Settlement & Reductions tab: month groups, reduction states, matrix, and the 'earliest' date rule."""

from datetime import date
from pathlib import Path

import pytest

from models.case import Case
from models.column import CatalogError, ColumnCatalog
from models.firm import Firm
from services.case_mapper import CaseMapper
from services.firm_context import FirmContextBuilder
from services.presenter import CasePresenter
from services.settlement_reduction_service import (
    SettlementReductionService, SettlementReductionSpec, months_between)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def service(catalog):
    spec = SettlementReductionSpec.from_file(ROOT / "mappings" / "settlement_reductions.json", catalog)
    return SettlementReductionService(catalog, spec, CasePresenter(catalog, "https://app.gohighlevel.com"),
                                      today=lambda: date(2026, 12, 9))


def case(cid, firm="DTL", **values):
    c = Case(id=cid, firm_key=firm.lower(), firm_label=firm, location_id="loc")
    c.values.update({"client_name": f"Client {cid}", "matter_number": cid, **values})
    return c


@pytest.fixture
def november():
    """15 cases settled in Nov 2026: 2 finished reductions in Nov, 10 in Dec, 3 still pending (the boss's example)."""
    out = []
    for n in range(15):
        values = {"settlement_amount": 1000.0 * (n + 1), "settlement_date": date(2026, 11, 3)}
        if n < 2:
            values.update(reduction_complete_date=date(2026, 11, 20), client_status="Reductions Complete - Case Closed")
        elif n < 12:
            values.update(reduction_complete_date=date(2026, 12, 2), client_status="Reductions Completed - Payment Processing")
        else:
            values.update(client_status="Reductions Started - In Negotiations")
        out.append(case(f"n{n}", **values))
    return out


def test_month_group_matches_the_example(service, november):
    report = service.build(november, 2026)
    nov = next(m for m in report["months"] if m["key"] == "2026-11")
    assert nov["cases"] == 15 and nov["amount"] == sum(1000.0 * (n + 1) for n in range(15))
    assert nov["by_complete_month"] == {"2026-11": {"cases": 2, "amount": 3000.0},
                                        "2026-12": {"cases": 10, "amount": sum(1000.0 * (n + 1) for n in range(2, 12))}}
    assert nov["pending"]["cases"] == 3 and nov["same_month"]["cases"] == 2
    assert nov["pct_complete"] == 80.0
    assert report["totals"]["complete"]["cases"] == 12 and report["totals"]["pending"]["cases"] == 3
    assert [c["key"] for c in report["columns"]] == ["2026-11", "2026-12"]
    assert report["completed_in_month"]["2026-12"]["cases"] == 10


def test_status_without_stamp_is_complete_but_undated(service):
    cases = [
        case("a", settlement_amount=500.0, settlement_date=date(2026, 3, 1), client_status="  pending CHECKS to be disbursed "),
        case("b", settlement_amount=700.0, settlement_date=date(2026, 3, 9), client_status="Case Support: Settled - Pending Check/Release"),
    ]
    mar = next(m for m in service.build(cases, 2026)["months"] if m["key"] == "2026-03")
    assert mar["undated"] == {"cases": 1, "amount": 500.0}
    assert mar["pending"] == {"cases": 1, "amount": 700.0}
    assert mar["complete"]["cases"] == 1


def test_um_counts_in_its_own_month_and_year_totals_count_the_case_once(service):
    c = case("u", settlement_amount=10000.0, settlement_date=date(2026, 9, 3),
             um_settlement_amount=5000.0, um_settlement_date=date(2026, 11, 20))
    report = service.build([c], 2026)
    by = {m["key"]: m for m in report["months"]}
    assert by["2026-09"]["amount"] == 10000.0 and by["2026-11"]["amount"] == 5000.0
    assert by["2026-11"]["parts"] == {"Settlement": 0.0, "UM": 5000.0}
    assert report["totals"]["cases"] == 1 and report["totals"]["amount"] == 15000.0


def test_year_defaults_to_current_and_ignores_other_years(service):
    cases = [case("old", settlement_amount=1.0, settlement_date=date(2025, 6, 1)),
             case("new", settlement_amount=2.0, settlement_date=date(2026, 2, 1))]
    report = service.build(cases, None)
    assert report["year"] == 2026 and report["years"] == [2025, 2026]
    assert report["totals"]["cases"] == 1
    assert service.build(cases, 2025)["totals"]["amount"] == 1.0
    assert service.build(cases, 1999)["year"] == 2026   # unknown year -> current


def test_unsettled_cases_are_left_out(service):
    report = service.build([case("x", client_status="Reductions Complete - Case Closed")], 2026)
    assert report["totals"]["cases"] == 0 and report["cases"] == []


def test_quality_flags(service):
    cases = [case("q1", settlement_date=date(2026, 5, 1), client_status="Reductions: Rejected",
                  reduction_complete_date=date(2026, 4, 1)),
             case("q2", settlement_amount=900.0)]
    labels = {q["label"]: q["count"] for q in service.build(cases, 2026)["quality"]}
    assert any("no amount" in k for k in labels)
    assert any("before the settlement date" in k for k in labels)
    assert any("not a complete status" in k for k in labels)
    assert any("no settlement / UM date" in k for k in labels)


def test_months_between_crosses_years():
    assert months_between("2026-11", "2027-02") == ["2026-11", "2026-12", "2027-01", "2027-02"]


def test_spec_rejects_unknown_columns(catalog, tmp_path):
    bad = tmp_path / "s.json"
    bad.write_text('{"status_column": "client_status", "complete_date_column": "nope", "parts": '
                   '[{"column": "settlement_amount", "date": "settlement_date"}]}', encoding="utf-8")
    with pytest.raises(CatalogError):
        SettlementReductionSpec.from_file(bad, catalog)


# ── "earliest" combine: Reduction Complete Date ────────────────────────────
def test_reduction_complete_date_is_the_earliest_stamp(catalog):
    fields = [
        {"id": "rc_closed", "name": "Reductions Complete - Case Closed", "dataType": "DATE"},
        {"id": "rc_pay", "name": "Reductions Completed - Payment Processing", "dataType": "DATE"},
        {"id": "rc_sig", "name": "Reductions Complete - Pending Client Signature", "dataType": "DATE"},
    ]
    firm = Firm("dtl", "DTL", "DTL", "tag", "loc", "key")
    ctx = FirmContextBuilder(catalog).build(firm, fields, {}, [])
    assert set(ctx.field_ids["reduction_complete_date"]) == {"rc_closed", "rc_pay", "rc_sig"}
    contact = {"id": "c", "customFields": [
        {"id": "rc_closed", "value": "2026-12-01T00:00:00.000Z"},
        {"id": "rc_pay", "value": "2026-10-15T00:00:00.000Z"},
        {"id": "rc_sig", "value": "not a date"},
    ]}
    mapped = CaseMapper(catalog).map(contact, ctx)
    assert mapped.get("reduction_complete_date") == date(2026, 10, 15)
    assert not any(i.endswith(":reduction_complete_date") for i in mapped.issues)

    only_bad = CaseMapper(catalog).map({"id": "d", "customFields": [{"id": "rc_sig", "value": "nope"}]}, ctx)
    assert only_bad.get("reduction_complete_date") is None
    assert "invalid:reduction_complete_date" in only_bad.issues


def test_combine_is_only_allowed_on_date_fields():
    raw = {"sections": [{"key": "s", "label": "S", "columns": [
        {"key": "x", "label": "X", "type": "text", "source": {"kind": "field", "fields": ["A", "B"], "combine": "earliest"}}]}]}
    with pytest.raises(CatalogError):
        ColumnCatalog.from_dict(raw)


def test_page_and_api(client):
    assert client.get("/settlement-reductions").status_code == 200
    body = client.get("/api/settlement-reductions?year=2026").get_json()
    report = body["report"]
    nov = next(m for m in report["months"] if m["key"] == "2026-11")
    # fixtures: c1 Settlement 25,000 (Nov 12), c2 UM 5,000 (Nov 20), c4 UM 3,000 (Nov 2, no settlement amount)
    assert nov["cases"] == 3 and nov["amount"] == 33000.0
    only_zentory = client.get("/api/settlement-reductions?year=2026&f.firm=Zentory").get_json()["report"]
    assert only_zentory["totals"]["cases"] == 0


def test_case_manager_and_state_filters(client):
    body = client.get("/api/settlement-reductions?year=2026").get_json()
    facets = {f["key"]: f for f in body["filters"]}
    assert set(facets) == {"case_manager", "state"}
    assert facets["case_manager"]["options"][0] == {"value": "Joshua Rasco", "label": "Joshua Rasco", "count": 3}
    states = {o["value"]: o["count"] for o in facets["state"]["options"]}
    assert states == {"FL": 1, "TX": 1, "__blank__": 1}

    one = client.get("/api/settlement-reductions?year=2026&f.state=FL").get_json()
    assert one["report"]["totals"]["cases"] == 1
    # the State list itself is not narrowed by the State pick (pick one or many)
    assert {o["value"] for o in {f["key"]: f for f in one["filters"]}["state"]["options"]} == {"FL", "TX", "__blank__"}
    assert {f["key"]: f for f in one["filters"]}["state"]["selected"] == ["FL"]

    many = client.get("/api/settlement-reductions?year=2026&f.state=FL&f.state=TX").get_json()
    assert many["report"]["totals"]["cases"] == 2
    assert many["report"]["year"] == 2026

    none = client.get("/api/settlement-reductions?year=2026&f.case_manager=Nobody").get_json()
    assert none["report"]["totals"]["cases"] == 0 and none["report"]["year"] == 2026   # year doesn't jump


def test_drill_rows_carry_case_manager_and_state(service):
    c = case("z", settlement_amount=1.0, settlement_date=date(2026, 5, 1), case_manager="Ana", state="FL")
    row = service.build([c], 2026)["cases"][0]
    assert row["case_manager"] == "Ana" and row["accident_state"] == "FL" and row["state"] == "pending"


def test_drill_rows_match_the_counts(client):
    """Regression: every number on the tab must list exactly that many rows (the Accident State
    once overwrote the row's reduction state, so every list came back empty)."""
    report = client.get("/api/settlement-reductions?year=2026").get_json()["report"]
    for m in report["months"]:
        for state in ("dated", "undated", "pending"):
            rows = [r for r in report["cases"] if r["month"] == m["key"] and r["state"] == state]
            assert len(rows) == m[state]["cases"]


def test_export_xlsx_and_csv(client):
    import io
    from openpyxl import load_workbook

    resp = client.get("/export/settlement-reductions/xlsx?year=2026&sel.month=2026-11&sel.rstate=pending")
    assert resp.status_code == 200 and "attachment" in resp.headers["Content-Disposition"]
    wb = load_workbook(io.BytesIO(resp.data))
    ws = wb["Cases"]
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][:5] == ("Firm", "Client", "Matter #", "GHL Contact ID", "Clio Matter ID")
    body = rows[1:-1]   # last row is the total
    assert {r[3] for r in body} == {"c1", "c2", "c4"} and {r[4] for r in body} == {None}
    assert len(body) == 3 and {r[5] for r in body} == {"Nov 2026"} and {r[10] for r in body} == {"Reduction pending"}
    assert rows[-1][9] == 33000.0 and rows[0][9] == "Settled Amount"
    about = dict((r[0], r[1]) for r in wb["About this export"].iter_rows(values_only=True) if r[0])
    assert about["Showing"] == "settled in Nov 2026, reduction pending"

    csv_resp = client.get("/export/settlement-reductions/csv?year=2026&f.state=FL")
    text = csv_resp.data.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("Firm,Client,Matter #,GHL Contact ID,Clio Matter ID")
    assert len(text.strip().splitlines()) == 2
    assert client.get("/export/settlement-reductions/pdf").status_code == 404


def test_export_neutralises_formulas(service):
    from services.settlement_export import SettlementExporter
    c = case("f", settlement_amount=1.0, settlement_date=date(2026, 5, 1), client_status="=HYPERLINK(\"x\")")
    rows = service.build([c], 2026)["cases"]
    out = SettlementExporter().render("csv", rows, []).decode("utf-8-sig")
    assert "'=HYPERLINK" in out


# ── KPI-card lists: one row per case, "complete" = with or without a date ────────
def test_kpi_selection_merges_each_case_into_one_row():
    from services.settlement_export import Selection, merge_per_case

    rows = [
        {"firm": "DTL", "id": "1", "month": "2026-05", "settled_on": "2026-05-10", "amount": 2000.0,
         "parts": {"UM": 2000.0}, "state": "pending", "complete_month": None, "status": "X"},
        {"firm": "DTL", "id": "1", "month": "2026-03", "settled_on": "2026-03-02", "amount": 10000.0,
         "parts": {"Settlement": 10000.0}, "state": "pending", "complete_month": None, "status": "X"},
        {"firm": "Zentory", "id": "1", "month": "2026-03", "settled_on": "2026-03-09", "amount": 500.0,
         "parts": {"Settlement": 500.0}, "state": "undated", "complete_month": None, "status": "Y"},
        {"firm": "DTL", "id": "2", "month": "2026-04", "settled_on": "2026-04-01", "amount": 700.0,
         "parts": {"Settlement": 700.0}, "state": "dated", "complete_month": "2026-04", "status": "Z"},
    ]
    pending = Selection.from_args({"sel.rstate": "pending", "sel.once": "1"}).apply(rows)
    assert len(pending) == 1 and pending[0]["amount"] == 12000.0
    assert pending[0]["parts"] == {"UM": 2000.0, "Settlement": 10000.0}
    assert pending[0]["month"] == "2026-03" and pending[0]["settled_on"] == "2026-03-02"
    assert rows[0]["amount"] == 2000.0                     # the report's rows are not changed
    complete = Selection.from_args({"sel.rstate": "complete", "sel.once": "1"}).apply(rows)
    assert sorted((r["firm"], r["state"]) for r in complete) == [("DTL", "dated"), ("Zentory", "undated")]
    per_month = Selection.from_args({"sel.rstate": "pending"}).apply(rows)
    assert len(per_month) == 2                              # chart/table cells keep one row per month
    assert len(merge_per_case(rows)) == 3
    assert "one row per case" in Selection.from_args({"sel.once": "1"}).describe()
    assert Selection.from_args({"sel.rstate": "bogus"}).rstate == ""
