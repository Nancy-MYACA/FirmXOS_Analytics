"""
services/intake/new_leads_service.py — New Leads tab: the rules from
FirmXos Data Tracking/scripts/generate_new_leads_report.py, fed live by GHL.
(Moved from the standalone FirmXos_NewLeads app, rules unchanged.)

WHAT COUNTS AS A NEW LEAD
  A contact carrying its firm's required tag, dated by its "Case Received
  Date" custom field (case_received_date), not by dateAdded.
REFERRAL SOURCE
  Field per firm from referral_source_aliases.json (DTL -> the curated
  Referral Source - Converted, taken as-is; others -> raw Referral Source,
  fully cleaned). A blank curated value falls back to the raw field.
ACCIDENT STATE
  state_dropdown_accident, falling back to the contact's address state.
SPLIT-OUT FIRMS
  e.g. LAMBO: moved out of DTL into its own tab; All Firms total unchanged.
DELETED / UNTAGGED CONTACTS
  Not an issue any more: GHL only returns live, tagged contacts, so the old
  removed_from_ghl_at filter is no longer needed.
"""
from __future__ import annotations

import calendar
import logging
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Callable, Dict, List, Optional, Tuple, Union

from models.firm import Firm
from models.intake.ghl_reports_repository import ContactSource
from models.intake.referral_config import ReferralConfig
from models.intake.referral_config_repository import ReferralConfigRepository
from services.intake.cache import CacheEntry, TTLCache
from services.intake.date_parsing import parse_received
from services.intake.firm_checks import firm_config_warnings
from services.intake.referral_normalizer import BLANK, UNKNOWN, ReferralNormalizer, clean_state
from services.intake.report_tables import BarTable, MatrixTable, build_bar_table, build_matrix_table

log = logging.getLogger(__name__)

TOP_N_REFERRAL = 20
TOP_N_STATE = 15
TOP_N_FIRMS = 50
MONTH_ABBR = [calendar.month_abbr[m] for m in range(1, 13)]
FIELD_LABELS = {
    "referral_source": "Referral Source",
    "referral_source_converted": "Referral Source - Converted",
}

# (received, referral, accident_state, contact_state, referral_raw)
LeadRow = Tuple[str, str, str, Optional[str], str]


# -- aggregation ---------------------------------------------------------------
class LeadAggregate:
    """Counts for one firm (or the all-firms roll-up) in the current year."""

    def __init__(self, label: str):
        self.label = label
        self.by_month = defaultdict(int)
        self.by_day = defaultdict(int)
        self.by_date = defaultdict(int)      # every parsed date, so "yesterday" works on Jan 1
        self.ref_month = defaultdict(lambda: defaultdict(int))
        self.ref_day = defaultdict(lambda: defaultdict(int))
        self.state_month = defaultdict(lambda: defaultdict(int))
        self.state_day = defaultdict(lambda: defaultdict(int))
        self.total_year = 0
        self.total_month = 0
        self.skipped_no_date = 0
        self.rows_seen = 0
        self.other_years = 0
        self.fallback_used = 0

    def add(self, d: date, ref: str, st: str, cur_month: int) -> None:
        self.by_month[d.month] += 1
        self.ref_month[ref][d.month] += 1
        self.state_month[st][d.month] += 1
        self.total_year += 1
        if d.month == cur_month:
            self.by_day[d.day] += 1
            self.ref_day[ref][d.day] += 1
            self.state_day[st][d.day] += 1
            self.total_month += 1


# -- view models ---------------------------------------------------------------
@dataclass(frozen=True)
class Kpis:
    total_year: int
    year: int
    through_label: str
    month_total: int
    month_name: str
    prev_month_label: str
    prev_month_total: int
    yesterday_total: int
    yesterday_label: str
    avg_per_day: float
    days_elapsed: int


@dataclass(frozen=True)
class SourceNote:
    field_label: str = ""
    curated: bool = False
    fallback_count: int = 0
    per_firm: Tuple[Tuple[str, str], ...] = ()     # All Firms tab: (firm, field)


@dataclass(frozen=True)
class LeadsPane:
    pane_id: str
    label: str
    is_combined: bool
    kpis: Kpis
    by_month: Union[BarTable, MatrixTable, None]
    by_day: Union[BarTable, MatrixTable, None]
    combined_month: Optional[BarTable]
    combined_day: Optional[BarTable]
    ref_month: Optional[MatrixTable]
    ref_day: Optional[MatrixTable]
    state_month: Optional[MatrixTable]
    state_day: Optional[MatrixTable]
    source_note: SourceNote


@dataclass(frozen=True)
class DataQuality:
    no_date: int
    ref_blank: int
    state_blank: int
    unknown: int
    variants: Tuple[Tuple[str, int, str], ...]
    variants_total: int

    @property
    def has_items(self) -> bool:
        return bool(self.no_date or self.ref_blank or self.state_blank
                    or self.unknown or self.variants)


@dataclass(frozen=True)
class NewLeadsReport:
    today: date
    generated_at: datetime
    timezone_name: str
    firm_labels: Tuple[str, ...]
    month_name: str
    panes: Tuple[LeadsPane, ...]
    data_quality: DataQuality
    warnings: Tuple[str, ...]
    errors: Tuple[str, ...]
    top_n_referral: int = TOP_N_REFERRAL
    top_n_state: int = TOP_N_STATE


@dataclass(frozen=True)
class _Account:
    slug: str
    label: str
    firm: Optional[Firm]            # None = split-out firm, filled from its parent


# -- service -------------------------------------------------------------------
class NewLeadsService:
    CACHE_KEY = "new_leads"

    def __init__(self, firms: Callable[[], List[Firm]], contacts: ContactSource,
                 referral_configs: ReferralConfigRepository, cache: TTLCache,
                 tz: tzinfo, timezone_name: str,
                 now: Optional[Callable[[], datetime]] = None):
        self._firms = firms
        self._contacts = contacts
        self._referral_configs = referral_configs
        self._cache = cache
        self._tz = tz
        self._tz_name = timezone_name
        self._now = now or (lambda: datetime.now(self._tz))

    def get_report(self, force: bool = False) -> CacheEntry:
        return self._cache.get_or_compute(
            self.CACHE_KEY, lambda: self.build(fresh=force), force=force,
            background=lambda: self.build(fresh=True))

    # Public so it can be run directly in tests without the cache.
    def build(self, fresh: bool = False) -> NewLeadsReport:
        now = self._now()
        today = now.date()
        config = self._referral_configs.load()
        normalizer = ReferralNormalizer(config.aliases)
        firms = self._firms()

        warnings = firm_config_warnings(firms)
        if config.load_error:
            warnings.append(config.load_error)
        configured = [f for f in firms if f.is_configured]
        rows_by_firm, errors = self._fetch_rows(configured, config, fresh)

        accounts = self._accounts(configured, config)
        combined, aggs = self._aggregate(accounts, rows_by_firm, config, normalizer, today)
        panes = self._panes(accounts, combined, aggs, config, today)

        source_counts = {k: sum(v.values()) for k, v in combined.ref_month.items()}
        variants = normalizer.probable_variants(source_counts)
        dq = DataQuality(
            no_date=sum(a.skipped_no_date for a in aggs.values()),
            ref_blank=sum(combined.ref_month.get(BLANK, {}).values()),
            state_blank=sum(combined.state_month.get(BLANK, {}).values()),
            unknown=sum(combined.ref_month.get(UNKNOWN, {}).values()),
            variants=tuple(variants[:20]),
            variants_total=len(variants),
        )
        return NewLeadsReport(
            today=today, generated_at=now, timezone_name=self._tz_name,
            firm_labels=tuple(a.label for a in accounts),
            month_name=calendar.month_name[today.month],
            panes=tuple(panes), data_quality=dq,
            warnings=tuple(warnings), errors=tuple(errors))

    # -- steps -------------------------------------------------------------
    def _fetch_rows(self, firms: List[Firm], config: ReferralConfig, fresh: bool):
        def fetch(firm: Firm):
            try:
                tagged = self._contacts.tagged_contacts(firm, fresh=fresh)
            except Exception as exc:           # fail soft: one firm down != report down
                log.exception("New leads: %s fetch failed", firm.label)
                return firm, None, "%s: could not pull contacts from GHL (%s)" % (firm.label, exc)
            field = config.field_for(firm.key)
            rows = [(c.field("case_received_date"), c.field(field),
                     c.field("state_dropdown_accident"), c.state,
                     c.field("referral_source"))
                    for c in tagged.contacts]
            log.info("New leads: %s -> %d tagged contacts (GHL total %s)",
                     firm.label, len(rows), tagged.ghl_total)
            return firm, rows, None

        rows_by_firm: Dict[str, List[LeadRow]] = {}
        errors: List[str] = []
        if not firms:
            return rows_by_firm, errors
        with ThreadPoolExecutor(max_workers=len(firms)) as pool:
            for firm, rows, error in pool.map(fetch, firms):
                rows_by_firm[firm.key] = rows or []
                if error:
                    errors.append(error)
        return rows_by_firm, errors

    @staticmethod
    def _accounts(firms: List[Firm], config: ReferralConfig) -> List[_Account]:
        """Real firms, each followed by any split-out firm carved out of it."""
        real = {f.key for f in firms}
        out = []
        for f in firms:
            out.append(_Account(f.key, f.label, f))
            for sp in config.split_firms:
                if sp.from_firm == f.key and sp.slug not in real:
                    out.append(_Account(sp.slug, sp.label, None))
        return out

    @staticmethod
    def _aggregate(accounts, rows_by_firm, config: ReferralConfig,
                   normalizer: ReferralNormalizer, today: date):
        aggs = {a.slug: LeadAggregate(a.label) for a in accounts}
        combined = LeadAggregate("All Firms")
        routes: Dict[str, Dict[str, str]] = defaultdict(dict)   # parent -> {source: split slug}
        for sp in config.split_firms:
            if sp.slug in aggs:
                for src in sp.sources:
                    routes[sp.from_firm][src] = sp.slug

        for acct in accounts:
            if acct.firm is None:
                continue
            is_curated = config.field_for(acct.slug) in config.curated_fields
            firm_routes = routes.get(acct.slug, {})
            for received_raw, ref_raw, accident, contact_state, raw_fallback in rows_by_firm.get(acct.slug, []):
                # Referral first: it decides which firm the lead belongs to.
                ref = normalizer.clean(ref_raw, curated=is_curated)
                used_fallback = False
                if is_curated and ref == BLANK:
                    fb = normalizer.clean(raw_fallback, curated=False)
                    if fb != BLANK:
                        ref, used_fallback = fb, True
                agg = aggs[firm_routes.get(ref, acct.slug)]
                agg.rows_seen += 1
                combined.rows_seen += 1
                received = parse_received(received_raw)
                if received is None:
                    agg.skipped_no_date += 1
                    combined.skipped_no_date += 1
                    continue
                agg.by_date[received] += 1
                combined.by_date[received] += 1
                if received.year != today.year:
                    agg.other_years += 1
                    combined.other_years += 1
                    continue
                if used_fallback:
                    agg.fallback_used += 1
                st = clean_state(accident, contact_state)
                agg.add(received, ref, st, today.month)
                combined.add(received, ref, st, today.month)
        return combined, aggs

    def _panes(self, accounts, combined, aggs, config: ReferralConfig, today: date):
        month_keys = list(range(1, today.month + 1))
        month_labels = [MONTH_ABBR[m - 1] for m in month_keys]
        day_keys = list(range(1, today.day + 1))
        day_labels = [str(d) for d in day_keys]
        cols = (month_keys, month_labels, day_keys, day_labels)

        parent_of = {sp.slug: sp.from_firm for sp in config.split_firms}

        def field_of(slug):
            return config.field_for(parent_of.get(slug, slug))

        per_firm_month = {a.label: dict(aggs[a.slug].by_month) for a in accounts}
        per_firm_day = {a.label: dict(aggs[a.slug].by_day) for a in accounts}
        all_note = SourceNote(per_firm=tuple(
            (a.label, FIELD_LABELS.get(field_of(a.slug), field_of(a.slug))) for a in accounts))

        panes = [self._pane("pane-all", "All Firms", combined, today, cols, all_note,
                            per_firm_month, per_firm_day)]
        for a in accounts:
            field = field_of(a.slug)
            note = SourceNote(field_label=FIELD_LABELS.get(field, field),
                              curated=field in config.curated_fields,
                              fallback_count=aggs[a.slug].fallback_used)
            panes.append(self._pane("pane-" + a.slug, a.label, aggs[a.slug], today, cols, note))
        return panes

    @staticmethod
    def _pane(pane_id, label, agg: LeadAggregate, today: date, cols, note: SourceNote,
              per_firm_month=None, per_firm_day=None) -> LeadsPane:
        month_keys, month_labels, day_keys, day_labels = cols
        prev_month = today.month - 1
        yesterday = today - timedelta(days=1)
        kpis = Kpis(
            total_year=agg.total_year, year=today.year,
            through_label=today.strftime("%b %d"),
            month_total=agg.total_month, month_name=calendar.month_name[today.month],
            prev_month_label=calendar.month_abbr[prev_month] if prev_month >= 1 else "",
            prev_month_total=agg.by_month.get(prev_month, 0) if prev_month >= 1 else 0,
            yesterday_total=agg.by_date.get(yesterday, 0),
            yesterday_label=yesterday.strftime("%a %b %d"),
            avg_per_day=(agg.total_month / float(today.day)) if today.day else 0.0,
            days_elapsed=today.day,
        )
        combined = per_firm_month is not None

        def matrix(src, keys, labels, row_label, top_n):
            return build_matrix_table({k: dict(v) for k, v in src.items()},
                                      keys, labels, row_label, top_n)

        return LeadsPane(
            pane_id=pane_id, label=label, is_combined=combined, kpis=kpis,
            by_month=(build_matrix_table(per_firm_month, month_keys, month_labels, "Firm", TOP_N_FIRMS)
                      if combined else build_bar_table(agg.by_month, month_keys, month_labels, "Month")),
            by_day=(build_matrix_table(per_firm_day, day_keys, day_labels, "Firm", TOP_N_FIRMS)
                    if combined else build_bar_table(agg.by_day, day_keys, day_labels, "Day")),
            combined_month=build_bar_table(agg.by_month, month_keys, month_labels, "Month") if combined else None,
            combined_day=build_bar_table(agg.by_day, day_keys, day_labels, "Day") if combined else None,
            ref_month=matrix(agg.ref_month, month_keys, month_labels, "Referral Source", TOP_N_REFERRAL),
            ref_day=matrix(agg.ref_day, day_keys, day_labels, "Referral Source", TOP_N_REFERRAL),
            state_month=matrix(agg.state_month, month_keys, month_labels, "State", TOP_N_STATE),
            state_day=matrix(agg.state_day, day_keys, day_labels, "State", TOP_N_STATE),
            source_note=note,
        )
