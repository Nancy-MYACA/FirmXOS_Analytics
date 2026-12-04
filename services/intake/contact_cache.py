"""
services/intake/contact_cache.py — Caching decorator for GhlReportsRepository.tagged_contacts.

New Leads and Pipeline & Stage need the same tagged contacts. Wrapping the
repository (rather than editing it) means the two tabs pull each firm's contacts
from GHL once per TTL between them, and either can still run without a cache.
"""

from __future__ import annotations

from models.firm import Firm
from models.intake.contact import TaggedContacts
from models.intake.ghl_reports_repository import ContactSource
from services.intake.cache import TTLCache


class CachedContactSource:
    def __init__(self, inner: ContactSource, cache: TTLCache):
        self._inner = inner
        self._cache = cache

    def tagged_contacts(self, firm: Firm, fresh: bool = False) -> TaggedContacts:
        key = "contacts:%s:%s" % (firm.location_id, firm.case_tag.strip().lower())
        return self._cache.get_or_compute(key, lambda: self._inner.tagged_contacts(firm), force=fresh).value
