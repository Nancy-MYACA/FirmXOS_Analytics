"""Legacy DTL (Clio): its Mapping.xlsx row, the Hospital/EMS Yes/No and state clean-ups,
retired dropdown options, Total = Settlement + UM, and the field-by-field Clio fallback."""

import pytest

from models.clio.client import ClioApiError
from models.clio.repository import ClioAccountRepository, MatterFetchResult
from models.firm import FirmRegistry
from services.case_source import ClioCaseSource
from services.clio_mapper import ClioCaseMapper, ClioContextBuilder
from services.us_states import to_state_code
from services.yes_no import to_yes_no
from tests.conftest import ROOT

LINK = "https://broker.example/get_token.php?auth=SECRET&userid=1"


@pytest.fixture
def registry():
    return FirmRegistry.from_file(ROOT / "mappings" / "firms.json",
                                  {"CLIO_LEGACY_DTL": LINK, "CLIO_LEGACY_ZENTORY": LINK})


@pytest.fixture
def dtl_firm(registry):
    return registry.get("legacy_dtl")


def test_legacy_dtl_is_a_clio_firm_read_from_its_own_key(registry, dtl_firm):
    assert dtl_firm.source == "clio" and dtl_firm.label == "Legacy DTL"
    assert dtl_firm.credential_env == "CLIO_LEGACY_DTL" and dtl_firm.is_configured
    assert [f.key for f in registry.all][-2:] == ["legacy_zentory", "legacy_dtl"]
    missing = FirmRegistry.from_file(ROOT / "mappings" / "firms.json", {}).get("legacy_dtl")
    assert not missing.is_configured and "CLIO_LEGACY_DTL" in missing.missing_settings_hint
    assert "_note" not in dtl_firm.clio_retired_options and dtl_firm.clio_retired_options["8572730"] == "Yamile"


CUSTOM_FIELDS = [{"id": i, "name": n, "field_type": t} for i, (n, t) in enumerate([
    ("Date of Loss", "date"), ("Client Status", "picklist"), ("Referred by", "text_line"),
    ("Intake", "picklist"), ("Case Manager", "picklist"), ("BI- Def Claim #", "text_line"),
    ("BI- Def Limits", "text_line"), ("Liability", "text_line"), ("Med Pay/UM/WL/Rental", "text_line"),
    ("Hospital/DOS", "text_line"), ("EMS", "text_area"), ("Total Visits", "numeric"),
    ("NEW Treatment Status", "picklist"), ("BI Settlement Amount", "currency"),
    ("BI Settlement Date", "date"), ("UM Settlement Amount", "currency"), ("UM Settlement Date", "date"),
    ("Reductions", "picklist")])]
CUSTOM_FIELDS[1]["picklist_options"] = [{"id": 111, "option": "Reductions Complete - Case Closed"}]


def v(name, value):
    return {"field_name": name, "value": value}


MATTERS = [
    {"id": 1, "display_number": "00009-Mendez", "status": "Closed", "open_date": "2021-03-01",
     "location": "Miami", "client": {"name": "Ana Mendez"}, "responsible_attorney": {"name": "Vanessa Dream"},
     "custom_field_values": [
         v("Date of Loss", "2021-02-20"), v("Client Status", 111), v("Referred by", "Google"),
         v("Intake", 8572730), v("Hospital/DOS", "Mercy Hospital"), v("EMS", "N/A"),
         v("BI Settlement Amount", 25000.0), v("BI Settlement Date", "2022-01-05"),
         v("UM Settlement Amount", 10000.0), v("UM Settlement Date", "2022-02-01"),
         v("Reductions", 8991799), v("Med Pay/UM/WL/Rental", "NO UM / NO MP"),
     ]},
    {"id": 2, "display_number": "00013-Beltran", "status": "Open", "open_date": "2025-06-01",
     "location": "NE 2 Ave & NE 40 ST", "client": {"name": "Luis Beltran"},
     "custom_field_values": [v("Hospital/DOS", "Pending"), v("EMS", "Yes - not transported"),
                             v("Intake", 99999999)]},
]


class Repo:
    def matter_custom_fields(self):
        return CUSTOM_FIELDS

    def matters(self):
        return MatterFetchResult(matters=MATTERS, reported_total=2, field_set_used=1)

    def contact_names(self, ids):
        return {}


def _cases(catalog, firm):
    source = ClioCaseSource(lambda f: Repo(), ClioContextBuilder(catalog), ClioCaseMapper(catalog))
    result = source.load_firm(firm)
    assert result.status.ok, result.status.error
    return result, {c.id: c for c in result.cases}


def test_legacy_dtl_mapping_follows_its_sheet_row(catalog, dtl_firm):
    result, cases = _cases(catalog, dtl_firm)
    one = cases["1"].values
    assert one["firm"] == "Legacy DTL" and one["client_name"] == "Ana Mendez"
    assert one["matter_number"] == "00009-Mendez" and one["state"] == "FL"
    assert str(one["accident_date"]) == "2021-02-20" and one["status"] == "Closed"
    assert one["client_status"] == "Reductions Complete - Case Closed"
    assert one["referral_source"] == "Google" and one["attorney"] == "Vanessa Dream"
    assert one["intake"] == "Yamile" and one["reduction_specialist"] == "Mary P."   # retired options
    assert one["hospital"] == "Yes" and one["ems"] == "No"
    assert one["um_limit"] == "NO UM / NO MP"
    assert one["settlement_amount"] == 25000 and one["um_settlement_amount"] == 10000
    assert one["total_settlement_amount"] == 35000
    assert "total_settlement_amount" not in result.status.missing_columns
    assert all(not str(k).startswith("ppl_") or one[k] == () for k in one)


def test_unknown_values_are_flagged_not_guessed(catalog, dtl_firm):
    _, cases = _cases(catalog, dtl_firm)
    two = cases["2"]
    assert two.values["hospital"] == "Pending" and two.values["ems"] == "Yes"
    assert two.values["intake"] is None and "invalid:intake" in two.issues
    assert two.values["state"] == "NE 2 Ave & NE 40 ST" and "invalid:state" in two.issues
    assert two.values["total_settlement_amount"] is None


def test_legacy_zentory_total_is_settlement_plus_um(catalog, registry):
    firm = registry.get("legacy_zentory")
    assert firm.clio_fields["total_settlement_amount"].sum == ("settlement_amount", "um_settlement_amount")


@pytest.mark.parametrize("text,expected", [
    ("No", "No"), ("NONE", "No"), ("n/a", "No"), ("NA", "No"), ("NO HOSPITAL", "No"),
    ("EMS NO - HOSPITAL NO", "No"), ("No.", "No"), ("Mercy Hospital", "Yes"), ("YES", "Yes"),
    ("Yes/ Advent Health", "Yes"), ("Yes - not transported", "Yes"), ("North Shore Medical", "Yes"),
    ("Pending", "Pending"), ("TBD", "Pending"), ("UNK", "Unknown"), ("", None), (None, None),
])
def test_hospital_ems_yes_no(text, expected):
    assert to_yes_no(text)[0] == expected


@pytest.mark.parametrize("text,expected", [
    ("Miami", "FL"), ("S FLA: Miami-Dade, Broward &amp; W Palm", "FL"), ("Dekalb County", "GA"),
    ("Chicago", "IL"), ("Osceola co", "FL"), ("Hartford, CT", "CT"), ("Denver, CO", "CO"),
    ("Houston, Texas", "TX"), ("Kansas City, MO", "MO"), ("Miami FL 33101", "FL"), ("NE", "NE"),
    ("NE FLA: Jacksonville and surrounding counties", "FL"),
])
def test_state_from_city_or_region(text, expected):
    assert to_state_code(text) == (expected, True)


@pytest.mark.parametrize("text", ["NE 2 Ave & NE 40 ST", "W 49 St. & 17 Ct.", "NW 7th Street"])
def test_street_addresses_are_not_states(text):
    assert to_state_code(text)[1] is False


def test_repository_keeps_every_field_clio_accepts():
    asked = []

    class Client:
        def get(self, path, params=None):
            fields = params["fields"]
            asked.append(fields)
            if "group" in fields or "picklist_option" in fields or "responsible_staff" in fields:
                raise ClioApiError(400, "bad request")
            if params.get("limit") == 1:
                return {"data": []}
            return {"data": [{"id": 1}], "meta": {"records": 1}}

        def get_next(self, url):  # pragma: no cover
            raise AssertionError

    # The full list is refused because it holds responsible_staff and picklist_option.
    result = ClioAccountRepository(Client()).matters()
    used = asked[-1]
    assert result.field_set_used == 2 and len(result.matters) == 1
    assert "responsible_attorney{name}" in used and "number" in used and "custom_field_values{" in used
    assert "responsible_staff" not in used and "picklist_option" not in used


def test_repository_non_400_errors_are_not_swallowed():
    class Client:
        def get(self, path, params=None):
            raise ClioApiError(503, "down")

    with pytest.raises(ClioApiError):
        ClioAccountRepository(Client()).matters()


def test_exports_give_ghl_contact_id_or_clio_matter_id():
    from services.export_service import record_ids
    assert record_ids("ghl", "aBc123XyZ") == ("aBc123XyZ", None)
    assert record_ids("clio", "1151496034") == (None, 1151496034)     # a number, like Clio's own export
    assert record_ids("clio", "") == (None, None)


def test_settlement_export_row_for_a_clio_matter():
    from services.settlement_export import HEADERS, row_values
    row = {"id": "1151496034", "source": "clio", "firm": "Legacy DTL", "name": "Ana", "matter": "00009-Mendez",
           "month": "2026-03", "settled_on": "2026-03-02", "amount": 100.0, "parts": {"Settlement": 100.0},
           "state": "pending", "completed_on": None, "complete_month": None, "status": "", "case_manager": "",
           "accident_state": "FL", "specialist": "", "url": "https://app.clio.com/nc/#/matters/1151496034"}
    values = dict(zip(HEADERS, row_values(row)))
    assert values["GHL Contact ID"] is None and values["Clio Matter ID"] == 1151496034
