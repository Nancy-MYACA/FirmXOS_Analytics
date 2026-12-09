"""
services/case_mapper.py — Raw GHL contact + FirmContext -> Case.

Single job: produce one typed Case per contact following columns.json.
No HTTP, no caching, no filtering.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from models.case import Case, StageRef
from models.column import ColumnCatalog, ColumnDef
from services.firm_context import FirmContext
from services.value_parsers import ParsedValue, clean_text, parser_for


@dataclass(frozen=True)
class ContactView:
    """A raw GHL contact plus its custom fields indexed by field id."""

    raw: dict
    fields: dict

    @classmethod
    def of(cls, contact: dict) -> "ContactView":
        return cls(raw=contact, fields={cf.get("id"): cf.get("value") for cf in contact.get("customFields") or []})


SourceReader = Callable[[ContactView, FirmContext, ColumnDef], Any]


class CaseMapper:
    def __init__(self, catalog: ColumnCatalog):
        self._catalog = catalog
        self._parsers = {c.key: parser_for(c) for c in catalog.columns if c.type != "pipeline"}
        self._readers: dict[str, SourceReader] = {
            "firm": lambda contact, ctx, col: ctx.firm.label,
            "contact_name": self._contact_name,
            "owner": lambda contact, ctx, col: ctx.users.get(contact.raw.get("assignedTo") or ""),
            "field": self._custom_field,
            "none": lambda contact, ctx, col: None,
        }

    def map(self, raw_contact: dict, ctx: FirmContext) -> Case:
        contact = ContactView.of(raw_contact)
        case = Case(
            id=raw_contact["id"],
            firm_key=ctx.firm.key,
            firm_label=ctx.firm.label,
            location_id=ctx.firm.location_id,
        )
        for column in self._catalog.columns:
            if column.type == "pipeline":
                case.values[column.key] = self._pipeline_stages(contact, ctx, column)
                continue
            if column.source.combine == "earliest":
                parsed = self._earliest(contact, ctx, column)
            else:
                parsed = self._parsers[column.key].parse(self._readers[column.source.kind](contact, ctx, column))
            case.values[column.key] = parsed.value
            if parsed.issue:
                case.issues.add(f"{parsed.issue}:{column.key}")
        return case

    # ── Source readers ──────────────────────────────────────────────────────
    @staticmethod
    def _contact_name(contact: ContactView, ctx: FirmContext, column: ColumnDef) -> str:
        raw = contact.raw
        name = clean_text(f"{raw.get('firstName') or ''} {raw.get('lastName') or ''}") or clean_text(raw.get("contactName"))
        return name.title() if name.islower() else name

    @staticmethod
    def _custom_field(contact: ContactView, ctx: FirmContext, column: ColumnDef) -> Any:
        for field_id in ctx.field_ids.get(column.key, ()):
            value = contact.fields.get(field_id)
            if value not in (None, "", []):
                return value
        return None

    def _earliest(self, contact: ContactView, ctx: FirmContext, column: ColumnDef) -> ParsedValue:
        """Earliest valid date across every mapped field (e.g. the first 'Reductions Complete …' stamp).
        Flagged only when there were values and none of them was a readable date."""
        parser = self._parsers[column.key]
        dates, issue = [], None
        for field_id in ctx.field_ids.get(column.key, ()):
            raw = contact.fields.get(field_id)
            if raw in (None, "", []):
                continue
            parsed = parser.parse(raw)
            if parsed.value is not None:
                dates.append(parsed.value)
            else:
                issue = issue or parsed.issue
        return ParsedValue(min(dates)) if dates else ParsedValue(None, issue)

    @staticmethod
    def _pipeline_stages(contact: ContactView, ctx: FirmContext, column: ColumnDef) -> tuple[StageRef, ...]:
        rule = ctx.pipeline_rules.get(column.key)
        if rule is None:
            return ()
        refs = set()
        for opp in contact.raw.get("opportunities") or []:
            pipeline_id = opp.get("pipelineId")
            if pipeline_id not in rule.pipeline_ids:
                continue
            stage = ctx.stage_names.get(opp.get("pipelineStageId") or "", "Unknown stage")
            if rule.stage_pattern and not rule.stage_pattern.search(stage):
                continue
            refs.add(StageRef(
                pipeline=ctx.pipeline_names.get(pipeline_id, ""),
                stage=stage,
                status=(opp.get("status") or "open").lower(),
            ))
        # Stable order; a contact can sit in both v.1 and v.2 of a pipeline.
        return tuple(sorted(refs, key=lambda r: (r.pipeline, r.stage, r.status)))
