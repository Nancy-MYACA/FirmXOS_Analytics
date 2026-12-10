"""
models/clio/repository.py — The read queries the dashboard needs from one Clio account.

  * matter custom field definitions,  GET /custom_fields.json
    incl. dropdown options (id -> text)
  * contact names for "Contact"-type custom fields (e.g. Case Manager), which
    Clio returns as a contact id      GET /contacts.json?ids[]=...
  * every matter, with the standard attributes and custom field values the
    mapping uses                       GET /matters.json  (cursor-paged, 200 per page)

If Clio rejects the full field list (HTTP 400 — some accounts don't expose every
attribute), each field is tried on its own (1 matter, limit=1) and the matters are
read with every field the account accepts. This keeps e.g. Responsible Attorney
for Legacy DTL, which the old fixed fallback lists dropped. The smallest fixed list
is still the last resort.
"""

from __future__ import annotations

from dataclasses import dataclass

from models.clio.client import ClioApiError, ReadOnlyClioClient

_CFV = "custom_field_values{id,value,field_name,field_type,picklist_option{id,option}}"
MATTER_FIELD_SETS = (
    "id,display_number,number,status,open_date,pending_date,close_date,location,"
    "client{id,name},responsible_attorney{name},originating_attorney{name},responsible_staff{name},"
    "matter_stage{name},practice_area{name}," + _CFV,
    "id,display_number,status,open_date,close_date,location,client{id,name},"
    "responsible_attorney{name},originating_attorney{name}," + _CFV,
    "id,display_number,status,open_date,location,client{name},custom_field_values{id,value,field_name,field_type}",
)
# Tried one by one when the full list is refused (what MATTER_FIELD_SETS[0] asks for).
PROBE_FIELDS = (
    "display_number", "number", "status", "open_date", "pending_date", "close_date", "location",
    "client{id,name}", "responsible_attorney{name}", "originating_attorney{name}", "responsible_staff{name}",
    "matter_stage{name}", "practice_area{name}",
)
CFV_CHOICES = (_CFV, "custom_field_values{id,value,field_name,field_type}")
PAGE_LIMIT = 200
CUSTOM_FIELD_FIELDS = "id,name,field_type,parent_type,deleted,picklist_options{id,option,deleted_at}"
CUSTOM_FIELD_FIELDS_BASIC = "id,name,field_type,parent_type,deleted"
CONTACT_BATCH = 50


def _names_from(contacts: list[dict]) -> dict[str, str]:
    return {str(c["id"]): c["name"] for c in contacts if c.get("id") is not None and c.get("name")}


@dataclass(frozen=True)
class MatterFetchResult:
    matters: list[dict]
    reported_total: int
    field_set_used: int

    @property
    def complete(self) -> bool:
        return not self.reported_total or len(self.matters) >= self.reported_total


class ClioAccountRepository:
    def __init__(self, client: ReadOnlyClioClient):
        self._client = client

    def matter_custom_fields(self) -> list[dict]:
        """Matter custom field definitions, with each dropdown's options (id -> text),
        because a matter's picklist value is the option id, not its text."""
        try:
            return self._custom_fields(CUSTOM_FIELD_FIELDS)
        except ClioApiError as exc:
            if exc.status != 400:
                raise
            return self._custom_fields(CUSTOM_FIELD_FIELDS_BASIC)

    def _custom_fields(self, fields: str) -> list[dict]:
        out, body = [], self._client.get(
            "/custom_fields.json", {"fields": fields, "parent_type": "Matter", "limit": PAGE_LIMIT},
        )
        while True:
            out.extend(f for f in body.get("data") or [] if not f.get("deleted"))
            nxt = (body.get("meta") or {}).get("paging", {}).get("next")
            if not nxt:
                return out
            body = self._client.get_next(nxt)

    def contact_names(self, contact_ids) -> dict[str, str]:
        """Names for Clio contact ids (what a "Contact"-type custom field stores).

        Asked 50 at a time; if Clio rejects that list form, one by one. A contact
        that can't be read is simply left out (the mapper flags it).
        """
        ids = sorted({str(i) for i in contact_ids if str(i).isdigit()})
        names: dict[str, str] = {}
        for start in range(0, len(ids), CONTACT_BATCH):
            chunk = ids[start:start + CONTACT_BATCH]
            try:
                body = self._client.get("/contacts.json", {"ids[]": chunk, "fields": "id,name", "limit": PAGE_LIMIT})
                names.update(_names_from(body.get("data") or []))
            except ClioApiError as exc:
                if exc.status != 400:
                    raise
                for contact_id in chunk:
                    try:
                        body = self._client.get(f"/contacts/{contact_id}.json", {"fields": "id,name"})
                    except ClioApiError:
                        continue
                    names.update(_names_from([body.get("data") or {}]))
        return names

    def matters(self) -> MatterFetchResult:
        try:
            return self._all_matters(MATTER_FIELD_SETS[0], 1)
        except ClioApiError as exc:
            if exc.status != 400:
                raise
        try:
            return self._all_matters(self.accepted_field_list(), 2)
        except ClioApiError as exc:
            if exc.status != 400:
                raise
        return self._all_matters(MATTER_FIELD_SETS[-1], len(MATTER_FIELD_SETS))

    def accepted_field_list(self) -> str:
        """Every matter field this account lets us read, tested one at a time."""
        kept = [f for f in PROBE_FIELDS if self._accepts(f)]
        cfv = next((c for c in CFV_CHOICES if self._accepts(c)), CFV_CHOICES[-1])
        return ",".join(["id", *kept, cfv])

    def _accepts(self, field: str) -> bool:
        try:
            self._client.get("/matters.json", {"fields": f"id,{field}", "limit": 1})
            return True
        except ClioApiError as exc:
            if exc.status == 400:
                return False
            raise

    def _all_matters(self, fields: str, number: int) -> MatterFetchResult:
        body = self._client.get("/matters.json", {"fields": fields, "limit": PAGE_LIMIT, "order": "id(asc)"})
        total = int(((body.get("meta") or {}).get("records")) or 0)
        matters = list(body.get("data") or [])
        while True:
            nxt = (body.get("meta") or {}).get("paging", {}).get("next")
            if not nxt:
                break
            body = self._client.get_next(nxt)
            matters.extend(body.get("data") or [])
        unique = list({m["id"]: m for m in matters if m.get("id") is not None}.values())
        return MatterFetchResult(matters=unique, reported_total=total, field_set_used=number)
