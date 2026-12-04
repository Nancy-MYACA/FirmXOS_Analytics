"""
Tests for the New Leads and Pipeline & Stage tabs (moved from FirmXos_NewLeads).

The rule tests are the old app's tests/test_rules.py, unchanged in substance;
the rest cover the move: GHL access through the dashboard's repository, the
non-blocking cache, and the pages inside the dashboard.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from models.firm import Firm
from models.intake import Contact, ReferralConfig, SplitFirm, TaggedContacts
from models.intake.ghl_reports_repository import GhlReportsRepository, to_snake_key
from services.intake.cache import TTLCache
from services.intake.clio_status import NullClioStatusProvider
from services.intake.date_parsing import parse_received
from services.intake.firm_checks import firm_config_warnings
from services.intake.new_leads_service import NewLeadsService
from services.intake.pipeline_stage_service import PipelineStageService
from services.intake.referral_normalizer import BLANK, ReferralNormalizer, clean_state
from tests.conftest import fake_ghl_repository


# ── Rules (from the old app, unchanged) ──────────────────────────────────────
class TestReferralRules:
    n = ReferralNormalizer({"LONGORNS": "LONGHORNS"})

    def test_raw_cleanup(self):
        assert self.n.clean("  dtl/ impacta as-fl ") == "IMPACTA AS"
        assert self.n.clean("ZEN/longorns") == "LONGHORNS"
        assert self.n.clean("DTL/BOURBON/AURA") == "BOURBON/AURA"
        assert self.n.clean("CW-SOMETHING") == "CW-SOMETHING"
        assert self.n.clean("") == BLANK
        assert self.n.clean("lorem ipsum") == "UNKNOWN"

    def test_curated_kept_intact(self):
        assert self.n.clean("dtl/injury 360", curated=True) == "DTL/INJURY 360"

    def test_state_fallback(self):
        assert clean_state("", "ny") == "NY"
        assert clean_state("GA", "NY") == "GA"
        assert clean_state(None, None) == BLANK


def test_received_date_has_no_tz_shift():
    assert parse_received("2026-09-08T00:00:00.000Z") == date(2026, 9, 8)
    assert parse_received("9/8/2026") == date(2026, 9, 8)
    assert parse_received("not a date") is None


def test_snake_key_matches_fetch_field_map():
    assert to_snake_key("Case Received Date") == "case_received_date"
    assert to_snake_key("Referral Source - Converted") == "referral_source_converted"


def test_firm_warnings_use_the_dashboard_setting_names():
    a = Firm("zentory", "Zentory", "ZENTORY", "form submitted", "LOC1", "k")
    b = Firm("zenxos", "ZenXOS", "ZENXOS", "x", "LOC1", "k")
    c = Firm("cw", "CW", "CW", "x")
    warnings = firm_config_warnings([a, b, c])
    assert any("same GHL sub-account" in w for w in warnings)
    assert any("CW is skipped" in w and "GHL_CW_API_KEY" in w for w in warnings)


# ── New Leads aggregation (old app's fakes, dashboard Firm model) ────────────
KEYS = {"case_received_date": ("f1",), "referral_source": ("f2",),
        "referral_source_converted": ("f3",), "state_dropdown_accident": ("f4",)}


def lead(cid, received, raw="", converted="", accident="", state=None):
    return Contact(cid, "", "", cid, state, None, frozenset({"tag"}),
                   {"f1": received, "f2": raw, "f3": converted, "f4": accident}, KEYS)


FIRMS = [Firm("dtl", "DTL", "DTL", "tag", "L1", "k"), Firm("zentory", "Zentory", "ZENTORY", "tag", "L2", "k")]


class FakeContacts:
    def tagged_contacts(self, firm, fresh=False):
        if firm.key == "dtl":
            return TaggedContacts((
                lead("a", "2026-11-10T00:00:00.000Z", converted="LAMBO"),
                lead("b", "2026-11-01T00:00:00.000Z", raw="DTL/HAWKS GA", converted=""),
                lead("c", "2026-03-05T00:00:00.000Z", converted="ELITE", accident="NJ"),
                lead("d", "", converted="ELITE"),                          # no date -> skipped
                lead("e", "2025-12-31T00:00:00.000Z", converted="ELITE"),  # other year
            ), 5)
        return TaggedContacts((lead("z", "2026-11-10T00:00:00.000Z", raw="ZEN/AV", state="ny"),), 1)


class FakeReferral:
    def load(self):
        return ReferralConfig(
            aliases={}, field_by_firm={"dtl": "referral_source_converted"},
            curated_fields=frozenset({"referral_source_converted"}),
            split_firms=(SplitFirm("lambo", "Lambo", "dtl", frozenset({"LAMBO"})),))


@pytest.fixture
def leads_report():
    tz = ZoneInfo("America/New_York")
    svc = NewLeadsService(lambda: FIRMS, FakeContacts(), FakeReferral(), TTLCache(0), tz,
                          "America/New_York", now=lambda: datetime(2026, 11, 11, 9, 0, tzinfo=tz))
    return svc.build()


def test_tabs_and_split_firm(leads_report):
    panes = {p.label: p for p in leads_report.panes}
    assert list(panes) == ["All Firms", "DTL", "Lambo", "Zentory"]
    assert panes["Lambo"].kpis.total_year == 1
    assert panes["DTL"].kpis.total_year == 2
    assert panes["All Firms"].kpis.total_year == 4


def test_kpis(leads_report):
    k = leads_report.panes[0].kpis
    assert (k.month_total, k.yesterday_total) == (3, 2)


def test_curated_fallback_to_raw(leads_report):
    dtl = next(p for p in leads_report.panes if p.label == "DTL")
    assert dtl.source_note.fallback_count == 1
    assert "HAWKS" in [r.label for r in dtl.ref_month.rows]


def test_data_quality(leads_report):
    assert leads_report.data_quality.no_date == 1


def test_the_real_referral_file_still_splits_lambo_out_of_dtl():
    from config import Config
    from models.intake.referral_config_repository import ReferralConfigRepository

    cfg = ReferralConfigRepository(Config.REFERRAL_ALIASES_FILE).load()
    assert not cfg.load_error
    assert cfg.field_for("dtl") == "referral_source_converted"     # keyed by the dashboard's firm key
    assert cfg.field_for("zentory") == "referral_source"
    assert [(s.slug, s.from_firm) for s in cfg.split_firms] == [("lambo", "dtl")]


# ── GHL access through the dashboard's repository ───────────────────────────
DTL = Firm("dtl", "DTL", "DTL", "application submitted via api", "locD", "key")


def test_contacts_come_through_the_dashboard_repository():
    tagged = GhlReportsRepository(fake_ghl_repository).tagged_contacts(DTL)
    assert [c.id for c in tagged.contacts] == ["c1", "c2", "c4"] and tagged.ghl_total == 3
    c1 = tagged.contacts[0]
    assert c1.field("case_received_date") == "2026-01-26T00:00:00.000Z"
    assert c1.field("client_status_ghl", "client_status") == "Case Management: Negotiation"
    assert c1.display_name == "ana lopez"


def test_exact_tag_is_rechecked_when_ghl_sends_tags():
    class Repo:
        def custom_fields(self):
            return []

        def contacts_with_tag(self, tag):
            from models.ghl.repository import ContactFetchResult
            return ContactFetchResult([{"id": "a", "tags": ["Application Submitted via API"]},
                                       {"id": "b", "tags": ["application submitted via api - old"]}], 2)

    assert [c.id for c in GhlReportsRepository(lambda f: Repo()).tagged_contacts(DTL).contacts] == ["a"]


def test_pipeline_report_counts_cases_not_opportunities():
    reports = GhlReportsRepository(fake_ghl_repository)
    svc = PipelineStageService(lambda: [DTL], reports, reports, NullClioStatusProvider(), TTLCache(0))
    data = svc.build()
    assert [a["cases"] for a in data["accounts"]] == [3]
    assert len(data["cases"]) == 3 and len(data["opps"]) == 4       # c1 has 3 entries, c2 one, c4 none
    assert data["accounts"][0]["tag"] == "application submitted via api"
    assert not data["clioAvailable"] and "GHL only" in data["clioNote"]


def test_opportunity_paging_is_read_only_and_follows_the_cursor():
    from models.ghl.repository import GhlLocationRepository

    calls = []

    class Client:
        def get(self, path, params=None):
            calls.append((path, dict(params)))
            start = 0 if "startAfterId" not in params else int(params["startAfterId"])
            batch = [{"id": str(i)} for i in range(start, min(start + 100, 250))]
            last = batch[-1]["id"] if batch else None
            return {"opportunities": batch, "meta": {"total": 250, "startAfterId": last and str(int(last) + 1),
                                                      "startAfter": 1}}

        def search(self, *a, **k):
            raise AssertionError("opportunities must not POST")

    opps = GhlLocationRepository(Client(), "loc").opportunities("p1", pause_seconds=0)
    assert len(opps) == 250 and len(calls) == 3
    assert all(path == "/opportunities/search" for path, _ in calls)


def test_opportunities_endpoint_passes_the_read_only_guard():
    from models.ghl.client import ReadOnlyGhlClient, ReadOnlyViolation

    client = ReadOnlyGhlClient("key", "https://example.invalid", "2021-07-28")
    with pytest.raises(ReadOnlyViolation):
        client.search("/opportunities/search", {})      # a POST there is refused before any request


# ── Cache: throttled refresh + stale-while-revalidate ───────────────────────
class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_refresh_is_throttled():
    clock, calls = Clock(), []
    cache = TTLCache(900, min_refresh_seconds=60, clock=clock)
    make = lambda: calls.append(1) or len(calls)  # noqa: E731
    cache.get_or_compute("k", make)
    clock.t = 10
    assert cache.get_or_compute("k", make, force=True).value == 1
    clock.t = 100
    assert cache.get_or_compute("k", make, force=True).value == 2


def test_expired_report_is_served_at_once_while_it_rebuilds():
    clock, jobs = Clock(), []
    cache = TTLCache(900, min_refresh_seconds=60, clock=clock, run_in_background=jobs.append)
    cache.get_or_compute("r", lambda: "v1", background=lambda: "v2")
    clock.t = 1000                                           # expired
    entry = cache.get_or_compute("r", lambda: "never waited for", background=lambda: "v2")
    assert entry.value == "v1" and entry.refreshing and len(jobs) == 1
    again = cache.get_or_compute("r", lambda: "x", background=lambda: "v2")
    assert again.value == "v1" and again.refreshing and len(jobs) == 1   # only one rebuild at a time
    jobs[0]()                                                # the background rebuild finishes
    fresh = cache.get_or_compute("r", lambda: "x", background=lambda: "v3")
    assert fresh.value == "v2" and not fresh.refreshing


def test_failed_background_rebuild_keeps_the_old_report():
    clock, jobs = Clock(), []
    cache = TTLCache(900, clock=clock, run_in_background=jobs.append)
    cache.get_or_compute("r", lambda: "v1", background=lambda: "v1")
    clock.t = 1000

    def boom():
        raise RuntimeError("GHL down")

    cache.get_or_compute("r", lambda: "x", background=boom)
    jobs[0]()
    assert cache.peek("r").value == "v1"
    entry = cache.get_or_compute("r", lambda: "x", background=lambda: "v2")   # lock released: retries
    assert entry.value == "v1" and len(jobs) == 2


# ── Pages inside the dashboard ──────────────────────────────────────────────
def test_left_menu_has_the_new_tabs(client):
    html = client.get("/").get_data(as_text=True)
    assert 'href="/new-leads"' in html and 'href="/pipeline-stages"' in html


@pytest.mark.parametrize("path, title", [("/new-leads", "New Leads"), ("/pipeline-stages", "Pipeline &amp; Stage")])
def test_tab_pages_render_in_the_dashboard_shell(client, path, title):
    resp = client.get(path)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and title in html
    assert re.search(r'href="%s" class="nav-link active"' % path, html)
    assert "script-src 'self'" in resp.headers["Content-Security-Policy"]
    assert not re.search(r"<script>(?!\s*</script>)|\sstyle=\"", html)    # no inline script/style (CSP)


def test_new_leads_fragment(client):
    resp = client.get("/api/intake/new-leads")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and 'class="nl-report"' in html
    assert "All Firms" in html and "DTL" in html
    assert "CW is skipped" in html                    # CW has no key in the test firms
    assert resp.headers["Cache-Control"] == "no-store"


def test_pipeline_stages_json(client):
    resp = client.get("/api/intake/pipeline-stages")
    body = resp.get_json()
    assert resp.status_code == 200
    assert [a["label"] for a in body["accounts"]] == ["DTL", "Zentory"]
    assert body["fetchedAt"] and body["refreshing"] is False
    assert len(body["cases"]) == 4


def test_tabs_require_login(app):
    app.config["AUTH_DISABLED"] = False
    c = app.test_client()
    assert c.get("/api/intake/pipeline-stages").status_code == 401
    assert c.get("/api/intake/new-leads").status_code == 401
    assert c.get("/new-leads").status_code == 302
