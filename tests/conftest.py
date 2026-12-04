"""
Shared test fixtures. Tests never call GHL: they use an in-memory GHL
double that serves the same JSON shapes the live API returns.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SECRET_KEY", "x" * 40)
os.environ["LOCAL_DEV_NO_AUTH"] = "1"
os.environ.pop("VERCEL", None)

from models.column import ColumnCatalog  # noqa: E402
from models.firm import Firm, FirmRegistry  # noqa: E402

CUSTOM_FIELDS = [
    {"id": "f_case", "name": "Case Number CRM", "dataType": "NUMERICAL"},
    {"id": "f_state", "name": "State Dropdown (Accident)", "dataType": "SINGLE_OPTIONS"},
    {"id": "f_recv", "name": "Case Received Date", "dataType": "DATE"},
    {"id": "f_acc", "name": "Accident Date", "dataType": "DATE"},
    {"id": "f_status", "name": "Status (Open / Closed / Pending)", "dataType": "SINGLE_OPTIONS"},
    {"id": "f_cs_ghl", "name": "Client Status - GHL", "dataType": "TEXT"},
    {"id": "f_cs", "name": "Client Status", "dataType": "SINGLE_OPTIONS"},
    {"id": "f_cm", "name": "Case Manager", "dataType": "TEXT"},
    {"id": "f_cs2", "name": "Case Status 2", "dataType": "SINGLE_OPTIONS"},
    {"id": "f_hosp_txt", "name": "Hospital", "dataType": "TEXT"},
    {"id": "f_hosp", "name": "Hospital", "dataType": "SINGLE_OPTIONS"},
    {"id": "f_visits", "name": "Total Visit", "dataType": "NUMERICAL"},
    {"id": "f_last", "name": "Last Visit", "dataType": "TEXT"},
    {"id": "f_settle", "name": "Actual Settlement", "dataType": "NUMERICAL"},
    {"id": "f_sdate", "name": "Settlement/Tendered Date (Billing)", "dataType": "DATE"},
    {"id": "f_um", "name": "UM Settlement Amount", "dataType": "MONETORY"},
    {"id": "f_umdate", "name": "UM Settlement Date", "dataType": "DATE"},
    {"id": "f_notes", "name": "Backend Treatment Summary Notes", "dataType": "LARGE_TEXT"},
]

PIPELINES = [
    {"id": "p_wc", "name": "2) Welcome Call Pipeline", "stages": [{"id": "s_wc1", "name": "Welcome Call Done"}]},
    {"id": "p_b3", "name": "v.2 B3) Hospital/EMS Document Collection", "stages": [
        {"id": "s_h1", "name": "Hospital Records Needed"}, {"id": "s_e1", "name": "EMS Records Pending"}]},
    {"id": "p_noise", "name": "AnswerConnect Calls", "stages": [{"id": "s_n1", "name": "New"}]},
]


def contact(cid, first, last, fields, opps=(), owner="u1"):
    return {
        "id": cid, "firstName": first, "lastName": last, "assignedTo": owner,
        "customFields": [{"id": k, "value": v} for k, v in fields.items()],
        "opportunities": list(opps),
    }


CONTACTS = {
    "dtl": [
        contact("c1", "ana", "lopez", {
            "f_case": 101, "f_state": "FL", "f_recv": "2026-01-26T00:00:00.000Z", "f_acc": "0026-04-13T00:00:00.000Z",
            "f_status": "Open", "f_cs_ghl": "Case Management: Negotiation", "f_cm": " JOSHUA RASCO",
            "f_cs2": "Good", "f_hosp": "Yes", "f_hosp_txt": "ignored text", "f_visits": 8779557778,
            "f_last": "03/19/26", "f_settle": 25000, "f_sdate": "2026-11-12T00:00:00.000Z", "f_notes": "=HYPERLINK(\"x\")",
        }, opps=[
            {"pipelineId": "p_b3", "pipelineStageId": "s_h1", "status": "open"},
            {"pipelineId": "p_b3", "pipelineStageId": "s_e1", "status": "open"},
            {"pipelineId": "p_noise", "pipelineStageId": "s_n1", "status": "open"},
        ]),
        contact("c2", "Ben", "Ortiz", {
            "f_case": 102, "f_state": "TX", "f_recv": "2026-03-01T00:00:00.000Z", "f_status": "Closed",
            "f_cs_ghl": "Case Support: Discharged", "f_cm": "Joshua Rasco", "f_cs2": "Bad", "f_hosp_txt": "Yes",
            "f_visits": 4, "f_settle": 10000.5, "f_sdate": "2026-09-03T00:00:00.000Z",
            "f_um": 5000, "f_umdate": "2026-11-20T00:00:00.000Z",
        }, opps=[{"pipelineId": "p_wc", "pipelineStageId": "s_wc1", "status": "won"}], owner="u2"),
        contact("c4", "Cy", "Diaz", {"f_case": 104, "f_recv": "2026-02-10T00:00:00.000Z", "f_cm": "Joshua Rasco",
                                     "f_sdate": "2026-11-02T00:00:00.000Z", "f_um": 3000, "f_umdate": "2026-11-02T00:00:00.000Z"}),
    ],
    "zentory": [
        contact("c3", "Dee", "Fox", {
            "f_case": 201, "f_state": "TX", "f_recv": "2025-12-01T00:00:00.000Z", "f_status": "Pending",
            "f_cs": "Intake: Welcome Call", "f_cm": "Joshua Rasco",
        }),
    ],
}

USERS = {"u1": "Intake One", "u2": "Intake Two"}


class FakeGhlRepository:
    """Same interface as GhlLocationRepository, backed by the fixtures above."""

    def __init__(self, firm_key, custom_fields):
        self._firm_key = firm_key
        self._custom_fields = custom_fields

    def custom_fields(self):
        return self._custom_fields

    def users(self):
        return USERS

    def pipelines(self):
        return PIPELINES

    def contacts_with_tag(self, tag):
        from models.ghl.repository import ContactFetchResult
        rows = CONTACTS.get(self._firm_key, [])
        return ContactFetchResult(contacts=rows, reported_total=len(rows))

    def opportunities(self, pipeline_id):
        """Pipeline & Stage tab: the opportunities in one pipeline, built from the contacts' own."""
        out = []
        for c in CONTACTS.get(self._firm_key, []):
            for n, o in enumerate(c.get("opportunities") or []):
                if o["pipelineId"] == pipeline_id:
                    out.append({**o, "id": f"{c['id']}-{pipeline_id}-{n}", "contactId": c["id"],
                                "createdAt": "2026-10-01T12:00:00.000Z", "lastStageChangeAt": "2026-11-20T12:00:00.000Z"})
        return out


@pytest.fixture
def catalog():
    return ColumnCatalog.from_file(ROOT / "mappings" / "columns.json")


@pytest.fixture
def firms():
    return FirmRegistry([
        Firm("dtl", "DTL", "DTL", "application submitted via api", "locD", "key",
             {"client_status": ("Client Status - GHL",)}),
        Firm("zentory", "Zentory", "ZENTORY", "form submitted", "locZ", "key"),
        Firm("cw", "CW", "CW", "application submitted via api"),   # not configured
    ])


def fake_ghl_repository(firm):
    # Zentory has no Case Status 2 field in GHL — mirrors the live setup.
    fields = [f for f in CUSTOM_FIELDS if not (firm.key == "zentory" and f["id"] == "f_cs2")]
    return FakeGhlRepository(firm.key, fields)


@pytest.fixture
def source(catalog):
    from services.case_mapper import CaseMapper
    from services.case_source import GhlCaseSource
    from services.firm_context import FirmContextBuilder

    return GhlCaseSource(fake_ghl_repository, FirmContextBuilder(catalog), CaseMapper(catalog))


@pytest.fixture
def app(source, firms):
    from app import create_app
    flask_app = create_app("development", case_source=source, firms=firms, ghl_repository_for=fake_ghl_repository)
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()
