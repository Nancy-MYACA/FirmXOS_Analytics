"""Legacy Zentory (Clio): security of the read-only client, field mapping, and mixing with GHL firms."""

import csv
import io
import traceback
from pathlib import Path

import pytest
import requests

from models.clio.client import ClioApiError, ClioTokenProvider, ReadOnlyClioClient
from models.clio.repository import MatterFetchResult
from models.firm import FirmRegistry
from services.case_service import CaseService, CategoryCanonicalizer
from services.case_source import ClioCaseSource, RoutingCaseSource
from services.clio_mapper import ClioCaseMapper, ClioContextBuilder
from tests.conftest import ROOT

SECRET_LINK = "https://broker.example/clio_tokens/get_token.php?auth=TOPSECRET123&userid=42"


# ── Security ────────────────────────────────────────────────────────────────
def test_clio_client_has_no_write_methods():
    public = {n for n in dir(ReadOnlyClioClient) if not n.startswith("_")}
    assert public == {"get", "get_next"}


def test_broker_link_never_appears_in_errors(monkeypatch):
    def boom(url, timeout):
        raise requests.ConnectionError(f"Max retries exceeded with url: {url}")
    monkeypatch.setattr(requests, "get", boom)
    provider = ClioTokenProvider(SECRET_LINK)
    with pytest.raises(ClioApiError) as info:
        provider.token()
    err = info.value
    shown = "".join(traceback.format_exception(type(err), err, err.__traceback__))
    assert "TOPSECRET123" not in str(err) and "TOPSECRET123" not in shown
    assert "TOPSECRET123" not in repr(provider)


class _Resp:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        return self._body


class _Tokens:
    def __init__(self):
        self.calls = []

    def token(self, force_new=False):
        self.calls.append(force_new)
        return "fresh" if force_new else "old"


def test_paging_links_to_other_hosts_are_refused():
    client = ReadOnlyClioClient(_Tokens())
    with pytest.raises(ClioApiError):
        client.get_next("https://evil.example/api/v4/matters.json?page_token=x")
    with pytest.raises(ClioApiError):
        client.get_next("http://app.clio.com/api/v4/matters.json")   # not https


def test_expired_token_is_refreshed_once(monkeypatch):
    tokens = _Tokens()
    client = ReadOnlyClioClient(tokens)
    seen = []

    def fake_get(url, headers, params, timeout):
        seen.append(headers["Authorization"])
        return _Resp(401) if len(seen) == 1 else _Resp(200, {"data": []})
    monkeypatch.setattr(client._session, "get", fake_get)
    assert client.get("/matters.json") == {"data": []}
    assert seen == ["Bearer old", "Bearer fresh"]


# ── Mapping ─────────────────────────────────────────────────────────────────
CUSTOM_FIELDS = [{"id": i, "name": n} for i, n in enumerate([
    "Client Location", "Accident Date", "File Status", "Referral Source", "Intake Specialist",
    "Case Manager", "BI Claim No", "BI Limits", "Liability", "UM COVERAGE", "Hospital.", "EMS",
    "Initial Visit", "Total Visit", "Last Visit", "Settlement Amount", "Settlement Date",
    "UM Settlement Amount"])]


def cfv(name, value=None, option=None):
    entry = {"field_name": name, "value": value}
    if option is not None:
        entry["picklist_option"] = {"id": 1, "option": option}
    return entry


MATTERS = [
    {"id": 9001, "display_number": "00253-Lopez", "status": "Open", "open_date": "2025-03-14",
     "location": "", "client": {"name": "Maria Lopez"}, "responsible_attorney": {"name": "Anthony Russo"},
     "custom_field_values": [
         cfv("Client Location", "Houston, Texas"), cfv("Accident Date", "2025-02-28"),
         cfv("File Status", None, option="Case Management: Negotiation"),
         cfv("Intake Specialist", {"id": 5, "name": "Karla Mencia"}),
         cfv("Hospital.", True), cfv("Total Visit", 12), cfv("Last Visit", "2025-09-01"),
         cfv("Settlement Amount", 25000.0), cfv("Settlement Date", "2025-11-10"),
         cfv("UM Settlement Amount", "5,000"),
     ]},
    {"id": 9002, "display_number": "00032-Diaz", "status": "Closed", "open_date": "2024-07-01",
     "location": "Miami, FL 33101", "client": {"name": "Ben Diaz"}, "custom_field_values": [
         cfv("Client Location", "somewhere"), cfv("Accident Date", "0024-06-01")]},
]


class FakeClioRepository:
    def matter_custom_fields(self):
        return CUSTOM_FIELDS

    def matters(self):
        return MatterFetchResult(matters=MATTERS, reported_total=len(MATTERS), field_set_used=1)


@pytest.fixture
def legacy_firm():
    registry = FirmRegistry.from_file(ROOT / "mappings" / "firms.json", {"CLIO_LEGACY_ZENTORY": SECRET_LINK})
    return registry.get("legacy_zentory")


@pytest.fixture
def clio_source(catalog):
    return ClioCaseSource(lambda firm: FakeClioRepository(), ClioContextBuilder(catalog), ClioCaseMapper(catalog))


def test_legacy_zentory_mapping_follows_the_sheet(clio_source, legacy_firm):
    result = clio_source.load_firm(legacy_firm)
    assert result.status.ok and result.status.case_count == 2
    a, b = sorted(result.cases, key=lambda c: c.id)
    v = a.values
    assert (a.source, a.id, v["firm"]) == ("clio", "9001", "Legacy Zentory")
    assert v["client_name"] == "Maria Lopez" and v["matter_number"] == "00253-Lopez"
    assert v["state"] == "TX"                                  # "Houston, Texas" standardised
    assert str(v["case_received_date"]) == "2025-03-14"        # Open Date
    assert v["status"] == "Open" and v["attorney"] == "Anthony Russo"
    assert v["client_status"] == "Case Management: Negotiation"  # picklist option text
    assert v["intake"] == "Karla Mencia"                        # contact-type custom field
    assert v["hospital"] == "Yes" and v["total_visits"] == 12   # "Hospital." name matched
    assert v["settlement_amount"] == 25000 and v["um_settlement_amount"] == 5000
    assert v["ppl_welcome_call"] == ()                          # no pipelines in Clio
    # free-text location that isn't a state is kept and flagged; bad year flagged, not guessed
    assert b.values["state"] == "somewhere" and "invalid:state" in b.issues
    assert b.values["accident_date"] is None and "invalid:accident_date" in b.issues


def test_missing_columns_for_clio_firm(clio_source, legacy_firm):
    missing = set(clio_source.load_firm(legacy_firm).status.missing_columns)
    assert {"ppl_welcome_call", "case_status_2", "um_coverage", "credit_status"} <= missing   # not in the sheet
    assert "client_status" not in missing and "state" not in missing


def test_clio_firm_without_credential_is_not_configured(clio_source):
    firm = FirmRegistry.from_file(ROOT / "mappings" / "firms.json", {}).get("legacy_zentory")
    status = clio_source.load_firm(firm).status
    assert not status.configured and "CLIO_LEGACY_ZENTORY" in status.error


# ── Together with GHL firms ─────────────────────────────────────────────────
@pytest.fixture
def mixed_client(source, firms, legacy_firm, clio_source):
    from app import create_app
    all_firms = FirmRegistry(list(firms.all) + [legacy_firm])
    routing = RoutingCaseSource({"ghl": source, "clio": clio_source})
    flask_app = create_app("development", case_source=routing, firms=all_firms)
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    return flask_app.test_client()


def test_legacy_zentory_shows_alongside_ghl_firms(mixed_client):
    data = mixed_client.get("/api/cases?page_size=25&sort=matter_number&dir=asc").get_json()
    assert data["total"] == 4 + 2
    clio_rows = [r for r in data["rows"] if r["firm"] == "legacy_zentory"]
    assert {r["url"] for r in clio_rows} == {"https://app.clio.com/nc/#/matters/9001", "https://app.clio.com/nc/#/matters/9002"}
    only = mixed_client.get("/api/summary?f.firm=Legacy%20Zentory").get_json()["summary"]
    assert only["total"] == 2
    tx = mixed_client.get("/api/cases?f.state=TX").get_json()
    assert {r["firm"] for r in tx["rows"]} == {"dtl", "zentory", "legacy_zentory"}   # one State filter for both systems
    detail = mixed_client.get("/api/cases/legacy_zentory/9001").get_json()
    assert detail["source_label"] == "Clio"


def test_export_says_where_each_record_lives(mixed_client):
    text = mixed_client.get("/export/csv").data.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert {r["Source"] for r in rows} == {"GHL", "Clio"}
    assert "TOPSECRET123" not in text


# --- Contact-type fields: Clio stores a contact id, the dashboard must show the name ---

CONTACT_FIELDS = [dict(f, field_type="contact") if f["name"] == "Case Manager" else f for f in CUSTOM_FIELDS]


class ContactIdRepository(FakeClioRepository):
    """Case Manager is a Contact field: one id Clio can name, one it can't."""

    def __init__(self, names=None, fail=False):
        self.names = {"2240872418": "Luis Tinoco"} if names is None else names
        self.fail = fail
        self.asked = None

    def matter_custom_fields(self):
        return CONTACT_FIELDS

    def matters(self):
        matters = [
            {"id": 1, "client": {"name": "A"}, "custom_field_values": [
                {"field_name": "Case Manager", "field_type": "contact", "value": 2240872418}]},
            {"id": 2, "client": {"name": "B"}, "custom_field_values": [
                {"field_name": "Case Manager", "value": "2369003903"}]},   # no field_type: known from the definitions
            {"id": 3, "client": {"name": "C"}, "custom_field_values": []},
        ]
        return MatterFetchResult(matters=matters, reported_total=3, field_set_used=1)

    def contact_names(self, ids):
        self.asked = set(ids)
        if self.fail:
            raise ClioApiError(500, "Clio returned an error (500).")
        return {k: v for k, v in self.names.items() if k in ids}


def _load(catalog, legacy_firm, repo):
    source = ClioCaseSource(lambda firm: repo, ClioContextBuilder(catalog), ClioCaseMapper(catalog))
    result = source.load_firm(legacy_firm)
    return result, {c.id: c for c in result.cases}


def test_contact_field_ids_become_names(catalog, legacy_firm):
    repo = ContactIdRepository()
    result, cases = _load(catalog, legacy_firm, repo)
    assert repo.asked == {"2240872418", "2369003903"}          # looked up once, as a set
    assert cases["1"].values["case_manager"] == "Luis Tinoco"
    # an id Clio can't name is never shown as a number: blank + flagged
    assert cases["2"].values["case_manager"] is None and "invalid:case_manager" in cases["2"].issues
    assert cases["3"].values["case_manager"] is None and not cases["3"].issues & {"invalid:case_manager"}


def test_contact_lookup_failure_still_loads_matters(catalog, legacy_firm):
    result, cases = _load(catalog, legacy_firm, ContactIdRepository(fail=True))
    assert result.status.ok and len(cases) == 3
    assert all(not str(c.values["case_manager"] or "").isdigit() or c.values["case_manager"] is None
               for c in cases.values())


def test_repository_resolves_contacts_in_batches_and_falls_back(monkeypatch):
    from models.clio.repository import ClioAccountRepository

    calls = []

    class Client:
        def get(self, path, params=None):
            calls.append(path)
            if path == "/contacts.json":
                raise ClioApiError(400, "bad request")
            contact_id = path.split("/")[2].split(".")[0]
            if contact_id == "404":
                raise ClioApiError(404, "not found")
            return {"data": {"id": int(contact_id), "name": f"Person {contact_id}"}}

    names = ClioAccountRepository(Client()).contact_names(["7", 8, "404", "not-a-number"])
    assert names == {"7": "Person 7", "8": "Person 8"}
    assert calls[0] == "/contacts.json" and "/contacts/not-a-number.json" not in calls


# --- Picklist (dropdown) fields: Clio stores the option id, the dashboard must show the text ---

PICKLIST_FIELDS = [
    dict(f, field_type="picklist", picklist_options=[
        {"id": 11929163, "option": "Case Management: Treatment"},
        {"id": 9634928, "option": "Litigation", "deleted_at": "2025-01-01T00:00:00Z"},   # old option still named
    ]) if f["name"] == "File Status" else f
    for f in CUSTOM_FIELDS
]


class PicklistIdRepository(FakeClioRepository):
    def matter_custom_fields(self):
        return PICKLIST_FIELDS

    def matters(self):
        status = lambda value, **extra: {"field_name": "File Status", "value": value, **extra}  # noqa: E731
        matters = [
            {"id": 1, "custom_field_values": [status(11929163, field_type="picklist")]},
            {"id": 2, "custom_field_values": [status("9634928")]},                         # type from definitions
            {"id": 3, "custom_field_values": [status(None, picklist_option={"id": 11929163})]},  # option w/o text
            {"id": 4, "custom_field_values": [status(77777777)]},                          # unknown option id
            {"id": 5, "custom_field_values": [status(1, picklist_option={"id": 1, "option": "Intake"})]},
        ]
        return MatterFetchResult(matters=matters, reported_total=5, field_set_used=1)

    def contact_names(self, ids):
        return {}


def test_picklist_ids_become_option_text(catalog, legacy_firm):
    _, cases = _load(catalog, legacy_firm, PicklistIdRepository())
    status = {k: c.values["client_status"] for k, c in cases.items()}
    assert status == {"1": "Case Management: Treatment", "2": "Litigation",
                      "3": "Case Management: Treatment", "4": None, "5": "Intake"}
    assert "invalid:client_status" in cases["4"].issues


def test_no_clio_category_value_is_ever_a_bare_id(catalog, legacy_firm):
    for repo in (PicklistIdRepository(), ContactIdRepository(names={})):
        _, cases = _load(catalog, legacy_firm, repo)
        for case in cases.values():
            for column in catalog.columns:
                if column.type == "category":
                    value = case.values.get(column.key)
                    assert not (isinstance(value, str) and value.isdigit()), (column.key, value)


def test_custom_field_definitions_fall_back_without_options():
    from models.clio.repository import ClioAccountRepository

    seen = []

    class Client:
        def get(self, path, params=None):
            seen.append(params["fields"])
            if "picklist_options" in params["fields"]:
                raise ClioApiError(400, "bad request")
            return {"data": [{"id": 1, "name": "File Status", "field_type": "picklist"}], "meta": {}}

    fields = ClioAccountRepository(Client()).matter_custom_fields()
    assert fields[0]["name"] == "File Status" and len(seen) == 2
