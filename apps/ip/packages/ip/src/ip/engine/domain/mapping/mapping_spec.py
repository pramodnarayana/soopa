"""Domain model for declarative Field Mapping Specs connecting canonical models to wire contracts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import ClassVar

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.enums import IpIdPrefix
from ip.engine.domain.mapping.enums import MappingRuleType
from ip.engine.domain.mapping.events import MappingSpecDeletedEvent, MappingSpecSavedEvent

GemLookupFn = Callable[[str, str], str | None]


@dataclass(frozen=True, kw_only=True)
class UnresolvedGemReference:
    """Structured record of a GEM_LOOKUP field whose destination ID could not be resolved."""

    target_field: str
    entity_domain: str
    source_value: str


@dataclass(frozen=True, kw_only=True)
class MappingProjectionResult:
    """Result of projecting a canonical payload through a declarative MappingSpec."""

    payload: JsonDict
    unresolved_gem_refs: tuple[UnresolvedGemReference, ...] = ()

    @property
    def has_unresolved_gem_refs(self) -> bool:
        return bool(self.unresolved_gem_refs)


@dataclass(frozen=True, kw_only=True)
class MappingRule:
    """A single declarative translation rule from canonical field to destination wire field."""

    target_field: str
    rule_type: MappingRuleType = MappingRuleType.DIRECT
    source_field: str | None = None
    constant_value: JsonValue = None
    gem_entity_domain: str | None = None

    def apply(
        self,
        source_payload: JsonDict,
        *,
        gem_lookup: GemLookupFn | None = None,
    ) -> tuple[bool, JsonValue, UnresolvedGemReference | None]:
        """Applies this rule to a source payload.

        Returns `(include_in_output, value, unresolved_gem_ref)`.
        """
        if self.rule_type == MappingRuleType.IGNORE:
            return False, None, None
        if self.rule_type == MappingRuleType.CONSTANT:
            return True, self.constant_value, None
        if self.rule_type == MappingRuleType.DIRECT:
            src_key = self.source_field or self.target_field
            return True, source_payload.get(src_key), None
        if self.rule_type == MappingRuleType.GEM_LOOKUP:
            src_key = self.source_field or self.target_field
            raw_val = source_payload.get(src_key)
            if raw_val is None or str(raw_val).strip() == "":
                return True, None, None
            source_id_str = str(raw_val).strip()
            entity_domain = (self.gem_entity_domain or "").strip()
            if not entity_domain:
                return (
                    False,
                    None,
                    UnresolvedGemReference(
                        target_field=self.target_field,
                        entity_domain="",
                        source_value=source_id_str,
                    ),
                )
            resolved = gem_lookup(entity_domain, source_id_str) if gem_lookup is not None else None
            if resolved is None or not resolved.strip():
                return (
                    False,
                    None,
                    UnresolvedGemReference(
                        target_field=self.target_field,
                        entity_domain=entity_domain,
                        source_value=source_id_str,
                    ),
                )
            return True, resolved.strip(), None
        return False, None, None


@dataclass(kw_only=True)
class MappingSpec(AggregateRoot):
    """First-class domain aggregate defining declarative translation rules
    from a source canonical event type to a destination connection's target entity.
    """

    ID_PREFIX: ClassVar[str] = IpIdPrefix.MAPPING_SPEC.value

    id: str
    tenant_id: str
    name: str
    description: str = ""
    source_type: str
    target_connection_id: str
    target_entity_name: str
    rules: tuple[MappingRule, ...] = field(default_factory=tuple)
    is_active: bool = True

    def project_with_gem(
        self,
        source_payload: JsonDict,
        *,
        gem_lookup: GemLookupFn | None = None,
    ) -> MappingProjectionResult:
        """Projects a canonical payload into target wire format, resolving GEM_LOOKUP rules."""
        out: JsonDict = {}
        unresolved: list[UnresolvedGemReference] = []
        for rule in self.rules:
            include, value, missing_ref = rule.apply(source_payload, gem_lookup=gem_lookup)
            if missing_ref is not None:
                unresolved.append(missing_ref)
            if include:
                out[rule.target_field] = value
        return MappingProjectionResult(
            payload=out,
            unresolved_gem_refs=tuple(unresolved),
        )

    def project(self, source_payload: JsonDict) -> JsonDict:
        """Projects a canonical payload into target wire contract format."""
        return self.project_with_gem(source_payload).payload

    def record_saved(self) -> None:
        """Emits MappingSpecSavedEvent domain event."""
        self.add_domain_event(
            MappingSpecSavedEvent(
                mapping_spec_id=self.id,
                tenant_id=self.tenant_id,
                name=self.name,
                source_type=self.source_type,
                target_connection_id=self.target_connection_id,
                target_entity_name=self.target_entity_name,
                is_active=self.is_active,
            )
        )

    def mark_deleted(self) -> None:
        """Emits MappingSpecDeletedEvent domain event."""
        self.add_domain_event(
            MappingSpecDeletedEvent(
                mapping_spec_id=self.id,
                tenant_id=self.tenant_id,
                name=self.name,
            )
        )

    def activate(self) -> None:
        """Activates this mapping specification."""
        self.is_active = True
        self.record_saved()

    def deactivate(self) -> None:
        """Deactivates this mapping specification."""
        self.is_active = False
        self.record_saved()

    def update_spec(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
        source_type: str | None = None,
        target_connection_id: str | None = None,
        target_entity_name: str | None = None,
        rules: tuple[MappingRule, ...] | None = None,
        is_active: bool | None = None,
    ) -> None:
        """Updates metadata, rules, or state on this mapping specification."""
        if name is not None:
            self.name = name.strip()
        if description is not None:
            self.description = description.strip()
        if source_type is not None:
            self.source_type = source_type.strip()
        if target_connection_id is not None:
            self.target_connection_id = target_connection_id.strip()
        if target_entity_name is not None:
            self.target_entity_name = target_entity_name.strip()
        if rules is not None:
            self.rules = rules
        if is_active is not None:
            self.is_active = is_active
        self.record_saved()


__all__ = [
    "GemLookupFn",
    "MappingProjectionResult",
    "MappingRule",
    "MappingSpec",
    "UnresolvedGemReference",
]
