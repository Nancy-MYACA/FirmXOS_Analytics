"""
services/intake/pipeline_stage_service.py — Pipeline & Stage tab: the rules from
FirmXos Data Tracking/scripts/generate_pipeline_stage_report.py, fed live by GHL.
(Moved from the standalone FirmXos_NewLeads app, rules unchanged.)

ONE ROW PER CASE. A case = a GHL contact carrying the firm's required tag.
Contacts without the tag are excluded, and so are their opportunities.
For every case: every pipeline it is in, its stage there, opportunity status,
days on the pipeline (now - createdAt), days in the stage (now -
lastStageChangeAt, falling back to createdAt). Cases in no pipeline are kept.

The payload is compact (index lists instead of repeated strings) and has the
same shape the original report's JavaScript used, so the browser code ports 1:1.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Protocol, Tuple

from models.firm import Firm
from models.intake.contact import TaggedContacts
from models.intake.ghl_reports_repository import ContactSource
from models.intake.pipeline import Opportunity, Pipeline
from services.intake.cache import CacheEntry, TTLCache
from services.intake.clio_status import ClioStatusProvider
from services.intake.date_parsing import parse_timestamp
from services.intake.firm_checks import firm_config_warnings


class PipelineSource(Protocol):
    def pipelines(self, firm: Firm) -> List[Pipeline]: ...

    def opportunities(self, firm: Firm, pipeline: Pipeline) -> List[Opportunity]: ...

log = logging.getLogger(__name__)

STATUS_CODES = {"open": 0, "won": 1, "lost": 2, "abandoned": 3}
OPP_WORKERS_PER_FIRM = 5           # ~1 s per call; 8 tripped GHL 429s on DTL (limit ~10 req/s, shared with n8n)
FIELD_KEYS = {
    "num": ("case_number_crm",),
    "mid": ("clio_matter_id",),
    "ghlcs": ("client_status_ghl", "client_status"),
    "cm": ("case_manager",),
}


@dataclass(frozen=True)
class _FirmData:
    tagged: TaggedContacts
    pipelines: List[Pipeline]
    opportunities: List[Tuple[List[Opportunity], Optional[Exception]]]


class _Interner:
    """Stores each distinct string once; rows refer to it by index."""

    def __init__(self, *names: str):
        self.lists: Dict[str, list] = {n: [] for n in names}
        self._index: Dict[tuple, int] = {}

    def ix(self, name: str, value) -> int:
        key = (name, value)
        if key not in self._index:
            self._index[key] = len(self.lists[name])
            self.lists[name].append(value)
        return self._index[key]


def _days(now: datetime, t: Optional[datetime]) -> Optional[float]:
    return round((now - t).total_seconds() / 86400, 1) if t else None


class PipelineStageService:
    CACHE_KEY = "pipeline_stages"

    def __init__(self, firms: Callable[[], List[Firm]], contacts: ContactSource,
                 pipelines: PipelineSource, clio: ClioStatusProvider,
                 cache: TTLCache, now: Optional[Callable[[], datetime]] = None):
        self._firms = firms
        self._contacts = contacts
        self._pipelines = pipelines
        self._clio = clio
        self._cache = cache
        self._now = now or (lambda: datetime.now(timezone.utc))

    def get_report(self, force: bool = False) -> CacheEntry:
        return self._cache.get_or_compute(
            self.CACHE_KEY, lambda: self.build(fresh=force), force=force,
            background=lambda: self.build(fresh=True))

    def _fetch_firm(self, firm: Firm, fresh: bool):
        try:
            tagged = self._contacts.tagged_contacts(firm, fresh=fresh)
            pipelines = self._pipelines.pipelines(firm)

            def opps(p: Pipeline):
                try:
                    return self._pipelines.opportunities(firm, p), None
                except Exception as exc:   # one bad pipeline doesn't sink the firm
                    log.exception("Pipeline report: %s / %s failed", firm.label, p.name)
                    return [], exc

            with ThreadPoolExecutor(max_workers=OPP_WORKERS_PER_FIRM) as pool:
                fetched = list(pool.map(opps, pipelines))
            return _FirmData(tagged, pipelines, fetched)
        except Exception as exc:
            log.exception("Pipeline report: %s fetch failed", firm.label)
            return exc

    def build(self, fresh: bool = False) -> dict:
        now = self._now()
        firms = self._firms()
        warnings = firm_config_warnings(firms)
        clio, clio_note = self._clio.statuses()
        configured = [f for f in firms if f.is_configured]

        prefetched: Dict[str, object] = {}
        if configured:
            with ThreadPoolExecutor(max_workers=len(configured)) as pool:
                prefetched = dict(zip([f.key for f in configured],
                                      pool.map(lambda f: self._fetch_firm(f, fresh), configured)))

        names = _Interner("pipelines", "stages", "cs", "mstage", "ghlcs", "cm")
        cases: list = []
        opps_out: list = []
        accounts: list = []
        stage_orders: Dict[int, List[int]] = {}

        for firm in configured:
            ai = len(accounts)
            info = {"label": firm.label, "loc": firm.location_id, "tag": firm.case_tag,
                    "ok": True, "error": "", "cases": 0, "ghl_total": None,
                    "pipelines": 0, "opps": 0, "skipped_opps": 0}
            accounts.append(info)
            res = prefetched.get(firm.key)
            if isinstance(res, Exception) or res is None:
                info.update(ok=False, error="Could not pull from GHL: %s" % res)
                continue

            info.update(cases=len(res.tagged.contacts), ghl_total=res.tagged.ghl_total,
                        pipelines=len(res.pipelines))
            clio_map = clio.get(firm.key, {})
            case_ix: Dict[str, int] = {}
            for c in res.tagged.contacts:
                mid = c.field(*FIELD_KEYS["mid"])
                cs, clio_st, mstage = clio_map.get(mid, ("", "", ""))
                added = parse_timestamp(c.date_added)
                case_ix[c.id] = len(cases)
                cases.append([ai, c.display_name, c.field(*FIELD_KEYS["num"]),
                              added.strftime("%Y-%m-%d") if added else "",
                              names.ix("cs", cs), clio_st, names.ix("mstage", mstage),
                              names.ix("ghlcs", c.field(*FIELD_KEYS["ghlcs"])),
                              names.ix("cm", c.field(*FIELD_KEYS["cm"])), c.id, mid])

            for p, (opps, err) in zip(res.pipelines, res.opportunities):
                pi = names.ix("pipelines", "%s|%s" % (firm.label, p.name))
                stage_ix = {s.id: names.ix("stages", s.name) for s in p.stages}
                stage_orders[pi] = list(stage_ix.values())
                if err:
                    info["error"] = "failed pipeline: " + p.name
                    continue
                for o in opps:
                    ci = case_ix.get(o.contact_id or "")
                    if ci is None:                 # contact without the tag -> not a case
                        info["skipped_opps"] += 1
                        continue
                    created = parse_timestamp(o.created_at)
                    stage_at = parse_timestamp(o.last_stage_change_at) or created
                    si = stage_ix.get(o.stage_id)
                    if si is None:
                        si = names.ix("stages", "(unknown stage)")
                    opps_out.append([ci, pi, si, STATUS_CODES.get(o.status, 4),
                                     _days(now, created), _days(now, stage_at),
                                     stage_at.strftime("%Y-%m-%d") if stage_at else "",
                                     created.strftime("%Y-%m-%d") if created else ""])
                    info["opps"] += 1
            log.info("Pipeline report: %s -> %d cases, %d pipeline entries (%d untagged skipped)",
                     firm.label, info["cases"], info["opps"], info["skipped_opps"])

        return dict(names.lists,
                    accounts=accounts, stageOrder=stage_orders, cases=cases, opps=opps_out,
                    clioAvailable=bool(clio), clioNote=clio_note, warnings=warnings)
