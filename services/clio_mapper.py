"""
services/clio_mapper.py — Clio matter -> Case, following a firm's `clio_fields` mapping.

Same job as case_mapper.py does for GHL contacts, and it uses the same value parsers,
so dates, money and text from Clio are cleaned and flagged exactly like GHL's.
Pipeline columns are GHL-only, so they're always empty for Clio firms.

Clio stores some custom fields as an id instead of the text people see:
  * Picklist (dropdown) fields, e.g. File Status -> the chosen option's id. The
    option texts come with the field definitions (ClioContext.picklist_text).
  * Contact fields, e.g. Case Manager -> a contact id. The source looks the names
    up once per load (ClioContext.contact_names).
An id with no known text is left blank and flagged under Data Quality — the
dashboard never shows a bare Clio id as a value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from models.case import Case
from models.column import ColumnCatalog, ColumnDef
from models.firm import ClioFieldSpec, Firm
from services.firm_context import normalize_field_name
from services.yes_no import to_yes_no
from services.us_states import to_state_code
from services.value_parsers import parser_for


REFERENCE_TYPES = ("contact", "picklist", "matter")   # Clio stores an id for these, not the text


@dataclass
class ClioContext:
    firm: Firm
    custom_field_names: frozenset[str] = frozenset()   # normalised names that exist in this account
    missing_columns: tuple[str, ...] = ()
    field_types: dict = field(default_factory=dict)    # normalised field name -> Clio field_type
    picklist_text: dict = field(default_factory=dict)  # picklist option id (str) -> option text
    contact_names: dict = field(default_factory=dict)  # Clio contact id (str) -> name

    @property
    def contact_fields(self) -> frozenset[str]:
        return frozenset(n for n, t in self.field_types.items() if t == "contact")


class ClioContextBuilder:
    def __init__(self, catalog: ColumnCatalog):
        self._catalog = catalog

    def build(self, firm: Firm, custom_fields: list[dict]) -> ClioContext:
        names = frozenset(normalize_field_name(f.get("name", "")) for f in custom_fields)
        field_types = {normalize_field_name(f.get("name", "")): str(f.get("field_type") or "").lower()
                       for f in custom_fields}
        picklist_text = dict(firm.clio_retired_options)   # options Clio no longer lists (firms.json)
        picklist_text.update({   # deleted options too: old matters can still hold them
            str(o["id"]): o["option"]
            for f in custom_fields for o in (f.get("picklist_options") or [])
            if o.get("id") is not None and o.get("option") not in (None, "")
        })
        missing = []
        for column in self._catalog.columns:
            if column.source.kind == "firm":
                continue
            spec = firm.clio_fields.get(column.key)
            if spec is None:
                missing.append(column.key)        # not in the sheet for this firm (incl. all pipelines)
            elif spec.sum:
                continue                          # computed from other columns
            elif not spec.standard and not any(normalize_field_name(n) in names for n in spec.custom):
                missing.append(column.key)        # mapped, but that custom field doesn't exist in Clio
        return ClioContext(firm=firm, custom_field_names=names, missing_columns=tuple(missing),
                           field_types=field_types, picklist_text=picklist_text)


def field_type_of(entry: dict, ctx: Optional[ClioContext]) -> str:
    """The entry's own field_type, or the one from the field definitions."""
    own = str(entry.get("field_type") or "").lower()
    if own:
        return own
    return (ctx.field_types if ctx else {}).get(normalize_field_name(entry.get("field_name", "")), "")


def reference_id(value: Any) -> Optional[str]:
    """The id a reference value holds (int, digit string, or {"id": ...})."""
    if isinstance(value, dict):
        value = value.get("id")
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    return text if text.isdigit() else None


def contact_ids_in(matters: list[dict], ctx: ClioContext) -> set[str]:
    """Every contact id stored in a Contact-type field without a name next to it."""
    ids = set()
    for matter in matters:
        for entry in matter.get("custom_field_values") or []:
            value = entry.get("value")
            if field_type_of(entry, ctx) == "contact" and not (isinstance(value, dict) and value.get("name")):
                contact_id = reference_id(value)
                if contact_id:
                    ids.add(contact_id)
    return ids


class _Unresolved:
    """A dropdown/contact value whose text couldn't be found — shown blank, flagged."""


def custom_value(entry: dict, ctx: Optional[ClioContext] = None) -> Any:
    """The readable value of one Clio custom_field_values entry.

    Dropdowns, contacts and matter links are stored by Clio as ids; those are turned
    back into their text, and an id with no known text is never shown as a number.
    """
    value = entry.get("value")
    option = entry.get("picklist_option")
    if isinstance(option, dict) and option.get("option") not in (None, ""):
        return option["option"]
    if isinstance(value, dict) and (value.get("name") or value.get("display_number")):
        return value.get("name") or value.get("display_number")
    kind = field_type_of(entry, ctx)
    if kind in REFERENCE_TYPES:
        if value in (None, "") and not option:
            return None
        ref = reference_id(option) if kind == "picklist" and isinstance(option, dict) else None
        ref = ref or reference_id(value)
        lookup = {"picklist": ctx.picklist_text, "contact": ctx.contact_names}.get(kind, {}) if ctx else {}
        if ref is not None:
            return lookup.get(ref, _Unresolved())
        return value if isinstance(value, str) and value.strip() else None   # already text
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return value


def standard_value(matter: dict, path: str) -> Any:
    """'client.name' -> matter['client']['name'] (None if any step is missing)."""
    value: Any = matter
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


@dataclass
class _MatterView:
    raw: dict
    custom: dict = field(default_factory=dict)    # normalised field name -> readable value

    @classmethod
    def of(cls, matter: dict, ctx: Optional[ClioContext] = None) -> "_MatterView":
        custom = {}
        for entry in matter.get("custom_field_values") or []:
            name = normalize_field_name(entry.get("field_name", ""))
            value = custom_value(entry, ctx)
            if name and value not in (None, "", []) and name not in custom:
                custom[name] = value
        return cls(raw=matter, custom=custom)


class ClioCaseMapper:
    def __init__(self, catalog: ColumnCatalog):
        self._catalog = catalog
        self._parsers = {c.key: parser_for(c) for c in catalog.columns if c.type != "pipeline"}

    def map(self, matter: dict, ctx: ClioContext) -> Case:
        view = _MatterView.of(matter, ctx)
        case = Case(
            id=str(matter["id"]),
            firm_key=ctx.firm.key,
            firm_label=ctx.firm.label,
            location_id="",
            source="clio",
        )
        for column in self._catalog.columns:
            if column.type == "pipeline":
                case.values[column.key] = ()
                continue
            if column.source.kind == "firm":
                case.values[column.key] = ctx.firm.label
                continue
            spec = ctx.firm.clio_fields.get(column.key)
            if spec is not None and spec.sum:
                continue                          # filled in below, once its parts are parsed
            raw, issue = self._raw(view, spec, column)
            parsed = self._parsers[column.key].parse(raw)
            case.values[column.key] = parsed.value
            issue = issue or parsed.issue
            if issue:
                case.issues.add(f"{issue}:{column.key}")
        for key, spec in ctx.firm.clio_fields.items():
            if spec.sum:
                parts = [case.values.get(k) for k in spec.sum]
                numbers = [p for p in parts if isinstance(p, (int, float)) and not isinstance(p, bool)]
                case.values[key] = round(sum(numbers), 2) if numbers else None
        return case

    @staticmethod
    def _raw(view: _MatterView, spec: Optional[ClioFieldSpec], column: ColumnDef) -> tuple[Any, Optional[str]]:
        if spec is None:
            return None, None
        raw = next((view.custom[normalize_field_name(n)] for n in spec.custom
                    if normalize_field_name(n) in view.custom), None)
        if isinstance(raw, _Unresolved):
            return None, "invalid"
        if raw in (None, "") and spec.standard:
            raw = standard_value(view.raw, spec.standard)
        if spec.normalize == "us_state" and raw not in (None, ""):
            code, recognised = to_state_code(str(raw))
            return code, (None if recognised else "invalid")
        if spec.normalize == "yes_no" and raw not in (None, ""):
            value, recognised = to_yes_no(raw)
            return value, (None if recognised else "invalid")
        return raw, None
