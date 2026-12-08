"""
List search: several Matter #s in the search box (commas, Enter, or a pasted column).
"""

from __future__ import annotations

import pytest
from werkzeug.datastructures import MultiDict

from models.case import Case
from services.filter_service import CaseFilter, FilterParser, matter_keys, parse_search_list

ZENTORY_LIST = """3166
2836
1628
2555
1628
2555
2785"""


def case(cid, firm, matter, name="Client"):
    return Case(cid, firm.lower(), firm, "loc", {"matter_number": matter, "client_name": name, "firm": firm})


CASES = [
    case("z1", "Zentory", "3166", "Ana Lopez"),
    case("z2", "Zentory", "2836"),
    case("z3", "Zentory", "1628"),
    case("z4", "Zentory", "11628"),          # must NOT match 1628
    case("z5", "Zentory", "16280"),          # must NOT match 1628
    case("d1", "DTL", "3166"),               # same number, other firm
    case("d2", "DTL", "2785"),
    case("l1", "Legacy Zentory", "02555-Smith"),   # Clio style: number part matches 2555
]


@pytest.fixture
def parse(catalog):
    parser = FilterParser(catalog)
    return lambda **args: parser.parse(MultiDict(args))


# ── Parsing ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text, expected", [
    ("3166, 2836, 3281", ("3166", "2836", "3281")),
    ("3166;2836", ("3166", "2836")),
    ("3166 2836 3281", ("3166", "2836", "3281")),           # several plain numbers
    ("#3166, #2836", ("3166", "2836")),
    ("3166,", ("3166",)),                                    # Enter after one number = exact match
    ("1628, 2555, 1628, 2555", ("1628", "2555")),             # repeats removed
    ("3166, 03166", ("3166",)),                               # leading zeros are the same matter
])
def test_lists_are_recognised(text, expected):
    assert parse_search_list(text) == expected


@pytest.mark.parametrize("text", ["3166", "Ana Lopez", "ana lopez 3166", ""])
def test_a_single_search_is_not_a_list(text):
    assert parse_search_list(text) == ()


def test_pasted_column_is_a_list_and_can_exceed_the_old_100_character_limit(parse):
    column = "\n".join(str(1000 + i) for i in range(60))      # 300 characters
    criteria = parse(q=column)
    assert len(criteria.matter_list) == 60 and criteria.search == ""


def test_single_search_still_works_as_contains(parse):
    criteria = parse(q="1628")
    assert criteria.search == "1628" and criteria.matter_list == ()
    hits = {c.id for c in CaseFilter(None).apply(CASES, criteria)}
    assert hits == {"z3", "z4", "z5"}                            # "contains", as before


def test_matter_keys_use_the_number_part_exactly():
    assert matter_keys("02555-Smith") == {"02555-smith", "2555"}
    assert matter_keys("2785") == {"2785"}
    assert matter_keys(None) == set()
    assert "1628" not in matter_keys("11628") and "1628" not in matter_keys("16280")


# ── Matching + report ───────────────────────────────────────────────────────
def test_list_matches_each_matter_exactly(parse):
    criteria = parse(q=ZENTORY_LIST)
    hits = {c.id for c in CaseFilter(None).apply(CASES, criteria)}
    assert hits == {"z1", "z2", "z3", "d1", "d2", "l1"}         # not 11628 / 16280


def test_list_works_with_other_filters_and_reports_what_is_missing(catalog, parse):
    case_filter = CaseFilter(catalog)
    criteria = parse(q=ZENTORY_LIST, **{"f.firm": "Zentory"})
    filtered = case_filter.apply(CASES, criteria)
    assert {c.id for c in filtered} == {"z1", "z2", "z3"}
    report = case_filter.list_report(filtered, criteria)
    assert report == {"entered": 5, "found": 3, "missing": ["2555", "2785"], "in_several_firms": []}


def test_report_flags_matters_found_in_several_firms(parse):
    case_filter = CaseFilter(None)
    criteria = parse(q="3166, 2836")
    report = case_filter.list_report(case_filter.apply(CASES, criteria), criteria)
    assert report["found"] == 2 and report["missing"] == []
    assert report["in_several_firms"] == [{"entry": "3166", "firms": ["DTL", "Zentory"]}]


def test_a_name_in_the_list_matches_the_client(parse):
    criteria = parse(q="ana lopez, 2836")
    assert {c.id for c in CaseFilter(None).apply(CASES, criteria)} == {"z1", "z2"}


def test_no_report_without_a_list(parse):
    assert CaseFilter(None).list_report(CASES, parse(q="3166")) is None


# ── Through the API (table, export) ─────────────────────────────────────────
def test_cases_api_returns_the_report(client):
    body = client.get("/api/cases", query_string={"q": "101\n102\n999\n201"}).get_json()
    assert body["total"] == 3
    report = body["search_report"]
    assert report["entered"] == 4 and report["found"] == 3 and report["missing"] == ["999"]


def test_cases_api_has_no_report_for_a_normal_search(client):
    assert client.get("/api/cases", query_string={"q": "101"}).get_json()["search_report"] is None


def test_export_uses_the_list(client):
    csv = client.get("/export/csv", query_string={"q": "101, 102"}).get_data(as_text=True)
    assert len(csv.strip().splitlines()) == 3                     # header + 2 cases
