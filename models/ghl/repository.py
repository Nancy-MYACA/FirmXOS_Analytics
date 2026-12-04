"""
models/ghl/repository.py — Read queries for one GHL location (sub-account).

Everything the dashboard needs from GHL comes from these read calls:
  * custom field definitions  GET  /locations/{id}/customFields
  * users (contact owners)    GET  /users/?locationId=
  * pipelines + stages        GET  /opportunities/pipelines?locationId=
  * opportunities (reports)   GET  /opportunities/search?pipeline_id=   (Pipeline & Stage tab)
  * case contacts             POST /contacts/search   (read-only search)

The contact search already returns each contact's opportunities
(pipelineId / pipelineStageId / status), so Cases Overview needs no
per-pipeline opportunity calls; only the Pipeline & Stage tab makes them. Pages are sorted by dateAdded ascending, so a contact
created mid-load lands on the last page instead of shifting earlier pages.
"""

from __future__ import annotations

import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from models.ghl.client import ReadOnlyGhlClient


@dataclass(frozen=True)
class ContactPage:
    contacts: list[dict]
    total: int


@dataclass(frozen=True)
class ContactFetchResult:
    contacts: list[dict]
    reported_total: int

    @property
    def complete(self) -> bool:
        return len(self.contacts) >= self.reported_total


class GhlLocationRepository:
    def __init__(self, client: ReadOnlyGhlClient, location_id: str, page_limit: int = 500, max_workers: int = 4):
        if not location_id:
            raise ValueError("location_id is required")
        self._client = client
        self._location_id = location_id
        self._page_limit = max(1, min(page_limit, 500))
        self._max_workers = max(1, max_workers)

    # ── Metadata ────────────────────────────────────────────────────────────
    def custom_fields(self) -> list[dict]:
        data = self._client.get(f"/locations/{self._location_id}/customFields")
        return data.get("customFields") or []

    def users(self) -> dict[str, str]:
        """user id -> display name."""
        data = self._client.get("/users/", params={"locationId": self._location_id})
        result = {}
        for user in data.get("users") or []:
            name = (user.get("name") or f"{user.get('firstName') or ''} {user.get('lastName') or ''}").strip()
            result[user["id"]] = name or user.get("email") or user["id"]
        return result

    def pipelines(self) -> list[dict]:
        data = self._client.get("/opportunities/pipelines", params={"locationId": self._location_id})
        return data.get("pipelines") or []

    def opportunities(self, pipeline_id: str, page_limit: int = 100, max_pages: int = 2000,
                      pause_seconds: float = 0.1) -> list[dict]:
        """Every opportunity in one pipeline (GET, cursor-paged with startAfter/startAfterId).

        Used by the Pipeline & Stage report, which needs createdAt and
        lastStageChangeAt — the contact search's embedded opportunities don't carry them.
        """
        params: dict = {"location_id": self._location_id, "pipeline_id": pipeline_id, "limit": page_limit}
        out: list[dict] = []
        for _ in range(max_pages):
            data = self._client.get("/opportunities/search", params=params)
            batch = data.get("opportunities") or []
            out.extend(batch)
            meta = data.get("meta") or {}
            if len(batch) < page_limit or not meta.get("startAfterId"):
                return out
            if meta.get("total") and len(out) >= int(meta["total"]):
                return out
            params = dict(params, startAfter=meta.get("startAfter"), startAfterId=meta["startAfterId"])
            if pause_seconds:
                time.sleep(pause_seconds)   # stay well under GHL's rate limit (shared with n8n)
        return out

    # ── Contacts ────────────────────────────────────────────────────────────
    def contacts_with_tag(self, tag: str) -> ContactFetchResult:
        first = self._contact_page(tag, 1)
        pages = max(1, math.ceil(first.total / self._page_limit)) if first.total else 1
        contacts = list(first.contacts)

        if pages > 1:
            with ThreadPoolExecutor(max_workers=self._max_workers) as pool:
                for page in pool.map(lambda n: self._contact_page(tag, n), range(2, pages + 1)):
                    contacts.extend(page.contacts)

        unique = list({c["id"]: c for c in contacts if c.get("id")}.values())
        return ContactFetchResult(contacts=unique, reported_total=first.total or len(unique))

    def _contact_page(self, tag: str, page: int) -> ContactPage:
        body = {
            "locationId": self._location_id,
            "page": page,
            "pageLimit": self._page_limit,
            "sort": [{"field": "dateAdded", "direction": "asc"}],
            "filters": [{"field": "tags", "operator": "contains", "value": tag}],
        }
        data = self._client.search("/contacts/search", body)
        return ContactPage(contacts=data.get("contacts") or [], total=int(data.get("total") or 0))
