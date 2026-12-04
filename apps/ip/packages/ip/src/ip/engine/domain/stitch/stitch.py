"""Domain aggregate root for the IP Layer-4 Stitch Engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.types import JsonDict

from ip.engine.domain.enums import IpIdPrefix
from ip.engine.domain.exceptions import Result
from ip.engine.domain.stitch.events import (
    StitchDeletedEvent,
    StitchRegisteredEvent,
    StitchUpdatedEvent,
)
from ip.engine.domain.stitch.filter_predicate import (
    FilterMismatchReason,
    StitchCondition,
    evaluate_condition,
)


class _UnsetType:
    """Sentinel distinguishing omitted optional fields from explicit None."""


UNSET = _UnsetType()


@dataclass(kw_only=True)
class Stitch(AggregateRoot):
    """Pure declarative Event Subscription aggregate root.

    Binds a Canonical Event type and optional recursive `ConditionGroup` / `FilterPredicate`
    tree to a downstream handler (`target_workflow_id`) and target Connection (`target_connection_id`).
    """

    ID_PREFIX: ClassVar[str] = IpIdPrefix.STITCH.value

    id: str
    tenant_id: str
    canonical_event_type: str
    target_workflow_id: str
    workflow_version: int = 1
    name: str = ""
    description: str = ""
    target_connection_id: str | None = None
    mapping_spec_id: str | None = None
    condition: StitchCondition | None = None
    is_active: bool = True
    is_trigger: bool = True
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""
    linked_stitch_id: str | None = None
    correlation_key_field: str = ""

    def evaluate_payload(self, payload: JsonDict) -> Result[bool, FilterMismatchReason]:
        """Evaluate the declarative ConditionGroup / FilterPredicate tree with exact mismatch detail."""
        if self.condition is None:
            return Result.ok(True)
        return evaluate_condition(self.condition, payload)

    def matches_payload(self, payload: JsonDict) -> bool:
        """Evaluates declarative predicates against the canonical event payload."""
        return self.evaluate_payload(payload).is_ok

    def extract_idempotency_key(self, payload: JsonDict, fallback_event_id: str) -> str:
        """Extract a Stitch-scoped idempotency key so multiple Stitches targeting the same handler never collide."""
        if self.idempotency_key_field:
            raw_val = payload.get(self.idempotency_key_field)
            if raw_val is not None and str(raw_val).strip():
                return f"{self.id}:{raw_val}"
        return f"{self.id}:{fallback_event_id}"

    def extract_concurrency_key(self, payload: JsonDict) -> str | None:
        """Extracts the concurrency key using the configured field if present."""
        if self.concurrency_key_field:
            raw_val = payload.get(self.concurrency_key_field)
            if raw_val is not None and str(raw_val).strip():
                return str(raw_val)
        return None

    def record_registered(self) -> None:
        """Records a StitchRegisteredEvent domain event on this aggregate."""
        self.add_domain_event(
            StitchRegisteredEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                canonical_event_type=self.canonical_event_type,
                target_workflow_id=self.target_workflow_id,
                is_active=self.is_active,
            )
        )

    def activate(self) -> None:
        """Activates this Stitch pipeline trigger."""
        self.is_active = True
        self.add_domain_event(
            StitchUpdatedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                canonical_event_type=self.canonical_event_type,
                target_workflow_id=self.target_workflow_id,
                is_active=self.is_active,
            )
        )

    def deactivate(self) -> None:
        """Pauses or deactivates this Stitch pipeline trigger."""
        self.is_active = False
        self.add_domain_event(
            StitchUpdatedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                canonical_event_type=self.canonical_event_type,
                target_workflow_id=self.target_workflow_id,
                is_active=self.is_active,
            )
        )

    def mark_deleted(self) -> None:
        """Records a StitchDeletedEvent domain event on this aggregate."""
        self.add_domain_event(
            StitchDeletedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                target_workflow_id=self.target_workflow_id,
            )
        )

    def update_metadata(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
        target_connection_id: str | None | _UnsetType = UNSET,
        mapping_spec_id: str | None | _UnsetType = UNSET,
        condition: StitchCondition | None | _UnsetType = UNSET,
        is_active: bool | None = None,
    ) -> None:
        """Updates pipeline metadata, target connection, linked mapping spec, condition tree, or active state."""
        if name is not None:
            self.name = name.strip()
        if description is not None:
            self.description = description.strip()
        if not isinstance(target_connection_id, _UnsetType):
            clean_conn = target_connection_id.strip() if target_connection_id else None
            self.target_connection_id = clean_conn or None
        if not isinstance(mapping_spec_id, _UnsetType):
            clean_spec_id = mapping_spec_id.strip() if mapping_spec_id else None
            self.mapping_spec_id = clean_spec_id or None
        if not isinstance(condition, _UnsetType):
            self.condition = condition
        if is_active is not None:
            self.is_active = is_active

        self.add_domain_event(
            StitchUpdatedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                canonical_event_type=self.canonical_event_type,
                target_workflow_id=self.target_workflow_id,
                is_active=self.is_active,
            )
        )


__all__ = ["UNSET", "Stitch"]
