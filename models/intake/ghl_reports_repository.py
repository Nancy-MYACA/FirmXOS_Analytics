"""
models/intake/ghl_reports_repository.py — What the New Leads and Pipeline & Stage
tabs read from GHL, mapped to plain models.

All HTTP goes through the dashboard's GhlLocationRepository (one per firm, built
by the same factory Cases Overview uses), so these tabs inherit its guarantees:
read-only client, page size 100 (DTL's 500-contact pages get cut off), parallel
pages, retries on 429/5xx and on cut-off responses.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Callable, Dict, List, Protocol

from models.firm import Firm
from models.ghl.repository import GhlLocationRepository
from models.intake.contact import Contact, TaggedContacts
from models.intake.pipeline import Opportunity, Pipeline, Stage

log = logging.getLogger(__name__)

RepositoryFactory = Callable[[Firm], GhlLocationRepository]


def to_snake_key(name: str) -> str:
    """'Case Received Date' -> 'case_received_date'.

    Copied from FirmXos Data Tracking/scripts/fetch_field_map.py, so a field has
    exactly the name it had in Supabase's custom_data.
    """
    snake = (
        name.lower()
        .replace(" ", "_").replace("-", "_").replace("/", "_")
        .replace("(", "").replace(")", "").replace(".", "")
        .replace("'", "").replace(",", "")
    )
    while "__" in snake:
        snake = snake.replace("__", "_")
    return snake


class ContactSource(Protocol):
    """What the report services depend on (this repository or its cache)."""

    def tagged_contacts(self, firm: Firm, fresh: bool = False) -> TaggedContacts: ...


class GhlReportsRepository:
    def __init__(self, repository_for: RepositoryFactory):
        self._repository_for = repository_for

    # ── Contacts (= cases / leads) ──────────────────────────────────────────
    def tagged_contacts(self, firm: Firm, fresh: bool = False) -> TaggedContacts:
        """Every contact carrying the firm's case tag. `fresh` exists for parity with the cache."""
        repo = self._repository_for(firm)
        key_to_ids: Dict[str, List[str]] = defaultdict(list)
        for f in repo.custom_fields():
            field_id = f.get("id")
            if field_id:
                key_to_ids[to_snake_key(f.get("name") or f.get("fieldKey") or field_id)].append(field_id)
        frozen_keys = {k: tuple(v) for k, v in key_to_ids.items()}

        tag = firm.case_tag.strip().lower()
        fetched = repo.contacts_with_tag(firm.case_tag)
        contacts = []
        for c in fetched.contacts:
            tags = frozenset(str(t).strip().lower() for t in c.get("tags") or [])
            # GHL's "contains" is a tag-list match; re-check the exact tag to be safe.
            # (Contacts without a tags list are trusted: the search itself filtered on the tag.)
            if c.get("tags") is not None and tag not in tags:
                continue
            contacts.append(Contact(
                id=c["id"],
                first_name=c.get("firstName") or "",
                last_name=c.get("lastName") or "",
                contact_name=c.get("contactName") or c.get("name") or "",
                state=c.get("state"),
                date_added=c.get("dateAdded"),
                tags=tags,
                custom_values={f.get("id"): f.get("value") for f in c.get("customFields") or [] if f.get("id")},
                key_to_ids=frozen_keys,
            ))
        if not fetched.complete:
            log.warning("%s: GHL reported %d tagged contacts but %d were read",
                        firm.label, fetched.reported_total, len(fetched.contacts))
        return TaggedContacts(tuple(contacts), fetched.reported_total)

    # ── Pipelines + opportunities ───────────────────────────────────────────
    def pipelines(self, firm: Firm) -> List[Pipeline]:
        return [
            Pipeline(
                id=p["id"], name=p.get("name") or p["id"],
                stages=tuple(Stage(s["id"], s.get("name") or s["id"]) for s in p.get("stages") or [] if s.get("id")),
            )
            for p in self._repository_for(firm).pipelines() if p.get("id")
        ]

    def opportunities(self, firm: Firm, pipeline: Pipeline) -> List[Opportunity]:
        return [
            Opportunity(
                id=o.get("id") or "",
                contact_id=o.get("contactId") or (o.get("contact") or {}).get("id"),
                pipeline_id=o.get("pipelineId") or pipeline.id,
                stage_id=o.get("pipelineStageId") or "",
                status=o.get("status") or "",
                created_at=o.get("createdAt"),
                last_stage_change_at=o.get("lastStageChangeAt"),
            )
            for o in self._repository_for(firm).opportunities(pipeline.id)
        ]
