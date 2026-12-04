"""
models/intake/contact.py — A tagged GHL contact as the intake reports see it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Tuple


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value if v not in (None, ""))
    return str(value)


@dataclass(frozen=True)
class Contact:
    """A GHL contact, with its custom fields addressable by snake_case name
    (the same names the old Supabase custom_data column used, e.g.
    'case_received_date')."""

    id: str
    first_name: str
    last_name: str
    contact_name: str
    state: Optional[str]
    date_added: Optional[str]
    tags: frozenset
    custom_values: Mapping[str, object]          # custom field id -> value
    key_to_ids: Mapping[str, Tuple[str, ...]]    # snake_key -> field ids (shared per firm)

    def field(self, *keys: str) -> str:
        """First non-empty value among the given field names, as text."""
        for key in keys:
            for field_id in self.key_to_ids.get(key, ()):
                text = _as_text(self.custom_values.get(field_id)).strip()
                if text:
                    return text
        return ""

    @property
    def display_name(self) -> str:
        name = " ".join(x for x in (self.first_name, self.last_name) if x) or self.contact_name
        return name.title() if name.isupper() else name


@dataclass(frozen=True)
class TaggedContacts:
    contacts: Tuple[Contact, ...]
    ghl_total: Optional[int]       # what GHL's search reported, for a sanity check
