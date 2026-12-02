"""Mapping, canonicalisation, filters, summary — on the fixture firms."""

from datetime import date

from werkzeug.datastructures import MultiDict

from services.case_service import CaseService, CategoryCanonicalizer
from services.filter_service import BLANK, CaseFilter, FilterParser, FilterOptionsBuilder
from services.summary_service import SummaryService, SummarySpec
from tests.conftest import ROOT


def _snapshot(source, firms, catalog):
    return CaseService(source, firms, CategoryCanonicalizer(catalog)).snapshot()


def _case(snapshot, cid):
    return next(c for c in snapshot.cases if c.id == cid)


def test_firm_status_and_unconfigured_firm(source, firms, catalog):
    snap = _snapshot(source, firms, catalog)
    assert len(snap.cases) == 4
    assert snap.firm_status["dtl"].ok and snap.firm_status["dtl"].case_count == 3
    cw = snap.firm_status["cw"]
    assert not cw.ok and not cw.configured and "GHL_CW_API_KEY" in cw.error
    assert "case_status_2" in snap.firm_status["zentory"].missing_columns
    assert snap.firms_missing("case_status_2") == ["Zentory"]


def test_mapping_follows_the_sheet(source, firms, catalog):
    snap = _snapshot(source, firms, catalog)
    ana = _case(snap, "c1")
    assert ana.values["client_name"] == "Ana Lopez"
    assert ana.values["matter_number"] == "101"
    assert ana.values["status"] == "Open"                                   # "Status (Open / Closed / Pending)"
    assert ana.values["client_status"] == "Case Management: Negotiation"   # DTL override field
    assert ana.values["intake"] == "Intake One"                            # owner -> user name
    assert ana.values["hospital"] == "Yes"                                  # dropdown wins over duplicate TEXT field
    assert ana.values["case_received_date"] == date(2026, 1, 26)
    assert ana.values["last_visit"] == date(2026, 3, 19)
    assert ana.values["accident_date"] is None and "invalid:accident_date" in ana.issues
    assert ana.values["total_visits"] is None and "implausible:total_visits" in ana.issues
    assert [r.stage for r in ana.values["ppl_hospital"]] == ["Hospital Records Needed"]
    assert [r.stage for r in ana.values["ppl_ems"]] == ["EMS Records Pending"]
    assert ana.values["ppl_welcome_call"] == ()

    ben = _case(snap, "c2")
    assert ben.values["hospital"] == "Yes"                                  # falls back to TEXT when dropdown blank
    assert ben.values["ppl_welcome_call"][0].status == "won"
    assert _case(snap, "c3").values["client_status"] == "Intake: Welcome Call"   # Zentory default field


def test_case_variants_collapse_to_one_spelling(source, firms, catalog):
    snap = _snapshot(source, firms, catalog)
    assert {c.values["case_manager"] for c in snap.cases} == {"Joshua Rasco"}


def test_filters(source, firms, catalog):
    snap = _snapshot(source, firms, catalog)
    parse, apply = FilterParser(catalog).parse, CaseFilter(catalog).apply

    def ids(**params):
        return sorted(c.id for c in apply(snap.cases, parse(MultiDict(params))))

    assert ids() == ["c1", "c2", "c3", "c4"]
    assert ids(**{"f.firm": "Zentory"}) == ["c3"]
    assert ids(**{"f.state": "TX"}) == ["c2", "c3"]
    assert ids(**{"f.status": BLANK}) == ["c4"]
    assert ids(**{"case_received_date.from": "2026-01-01", "case_received_date.to": "2026-02-28"}) == ["c1", "c4"]
    assert ids(**{"settlement_amount.has": "yes"}) == ["c1", "c2"]
    assert ids(**{"f.ppl_ems": "EMS Records Pending"}) == ["c1"]
    assert ids(issue="invalid:accident_date") == ["c1"]
    assert ids(q="ortiz") == ["c2"]
    assert ids(q="201") == ["c3"]
    # unknown / malformed params are ignored rather than erroring
    assert ids(**{"f.nope": "x", "case_received_date.from": "garbage", "issue": "rm:-rf"}) == ["c1", "c2", "c3", "c4"]


def test_options_include_blank(source, firms, catalog):
    snap = _snapshot(source, firms, catalog)
    status = FilterOptionsBuilder(catalog).build(snap.cases)["status"]
    assert [o["value"] for o in status] == ["Closed", "Open", "Pending", BLANK]


def test_summary_numbers_reconcile(source, firms, catalog):
    snap = _snapshot(source, firms, catalog)
    spec = SummarySpec.from_file(ROOT / "mappings" / "summary.json", catalog)
    summary = SummaryService(catalog, spec).build(list(snap.cases), snap)

    assert summary["total"] == 4
    card = lambda col: next(c for c in summary["cards"] if c["column"] == col)  # noqa: E731
    status = {i["value"]: i["count"] for i in card("status")["items"]}
    assert status == {"Open": 1, "Pending": 1, "Closed": 1, BLANK: 1}
    assert sum(status.values()) == summary["total"]

    good_bad = {i["value"]: i["count"] for i in card("case_status_2")["items"]}
    assert good_bad["Good"] == 1 and good_bad["Bad"] == 1
    assert card("case_status_2")["missing_in"] == ["Zentory"]

    settle = next(m for m in summary["money"] if m["column"] == "settlement_amount")
    assert settle["total"] == 35000.5 and settle["count"] == 2

    client_status = next(c for c in summary["cards"] if c["column"] == "client_status")
    assert client_status["wide"] is True
    # every real value, by count, then (Blank) last — no grouping
    assert [(i["label"], i["count"]) for i in client_status["items"]] == [
        ("Case Management: Negotiation", 1), ("Case Support: Discharged", 1), ("Intake: Welcome Call", 1), ("(Blank)", 1)]
    assert client_status["items"][-1]["tone"] == "bad"

    quality = {q["label"]: q for q in summary["quality"]}
    # Case Status 2 blanks are only counted where the field exists (DTL), and the click filter says so.
    cs2 = quality["Missing Case Status 2"]
    assert cs2["count"] == 1 and cs2["params"]["f.firm"] == ["DTL"] and cs2["missing_in"] == ["Zentory"]
    assert quality["Unreadable / impossible Accident Date"]["count"] == 1
    assert quality["Implausible Total Visits"]["count"] == 1


def test_any_settlement_date_or_filter_and_dated_money(source, firms, catalog):
    """Nov 2026: c1 settled (main only), c2 UM only (main was Sept), c4 both."""
    snap = _snapshot(source, firms, catalog)
    criteria = FilterParser(catalog).parse(MultiDict({
        "any_settlement_date.from": "2026-11-01", "any_settlement_date.to": "2026-11-30"}))
    cases = CaseFilter(catalog).apply(snap.cases, criteria)
    assert sorted(c.id for c in cases) == ["c1", "c2", "c4"]

    spec = SummarySpec.from_file(ROOT / "mappings" / "summary.json", catalog)
    summary = SummaryService(catalog, spec).build(cases, snap, criteria)
    money = {m["column"]: m for m in summary["money"]}
    # c2's $10,000.50 main settlement is from September, so it must NOT be in November's total.
    assert money["settlement_amount"]["total"] == 25000 and money["settlement_amount"]["dated_by"] == "Settlement Date"
    assert money["um_settlement_amount"]["total"] == 8000
    assert money["settlement_amount"]["window_from"] == "2026-11-01"
    # Total = in-range settlement (c1 25,000) + in-range UM (c2 5,000 + c4 3,000); c2's Sept settlement excluded.
    assert money["total_settlement_amount"]["total"] == 33000
    assert money["total_settlement_amount"]["combined_from"] == ["Settlement Amount", "UM Amount"]
    split = {i["label"]: i["count"] for i in summary["date_splits"][0]["items"]}
    assert split == {"Settlement only": 1, "UM only": 1, "Both": 1}


def test_without_date_filter_money_counts_everything(source, firms, catalog):
    snap = _snapshot(source, firms, catalog)
    spec = SummarySpec.from_file(ROOT / "mappings" / "summary.json", catalog)
    summary = SummaryService(catalog, spec).build(list(snap.cases), snap)
    money = {m["column"]: m for m in summary["money"]}
    assert money["settlement_amount"]["total"] == 35000.5 and money["settlement_amount"]["dated_by"] is None
    assert summary["date_splits"] == []


def test_matter_number_sorts_by_number_not_first_digit(catalog):
    from services.table_service import sort_key_for
    column = catalog.get("matter_number")
    values = ["253", "32", "1001", "9", "100"]
    assert sorted(values, key=lambda v: sort_key_for(column, v)) == ["9", "32", "100", "253", "1001"]
    names = ["Case 10", "case 9", "Case 100"]
    assert sorted(names, key=lambda v: sort_key_for(catalog.get("client_name"), v)) == ["case 9", "Case 10", "Case 100"]
