"""Domain aggregate root for the IP Layer-4 Stitch Activation Engine."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import ClassVar

from seedwork.domain.aggregate import AggregateRoot
from seedwork.domain.types import JsonDict

from ip.engine.domain.enums import IpIdPrefix
from ip.engine.domain.exceptions import Result
from ip.engine.domain.stitch.blueprint import BlueprintEventRoute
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


class StitchStatus(StrEnum):
    """3-state operational lifecycle for a tenant Stitch activation."""

    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"


class _UnsetType:
    """Sentinel distinguishing omitted optional fields from explicit None."""


UNSET = _UnsetType()


def normalize_bindings(
    bindings: Mapping[str, Sequence[str]],
) -> Mapping[str, tuple[str, ...]]:
    """Normalizes slot -> ordered unique connection IDs while preserving slot ordering."""
    normalized: dict[str, tuple[str, ...]] = {}
    for raw_slot, raw_ids in sorted(bindings.items()):
        slot_key = raw_slot.strip()
        if not slot_key:
            continue
        ordered_unique: list[str] = []
        seen: set[str] = set()
        for raw_conn_id in raw_ids:
            conn_id = raw_conn_id.strip()
            if conn_id and conn_id not in seen:
                seen.add(conn_id)
                ordered_unique.append(conn_id)
        if ordered_unique:
            normalized[slot_key] = tuple(ordered_unique)
    return MappingProxyType(normalized)


@dataclass(kw_only=True)
class Stitch(AggregateRoot):
    """Pure declarative tenant activation of a code-authored Workflow Blueprint.

    Binds a tenant's Connections (per Blueprint slot), optional Hub source entity,
    optional MappingSpec, optional recursive ConditionGroup, and typed Blueprint config.
    """

    ID_PREFIX: ClassVar[str] = IpIdPrefix.STITCH.value

    id: str
    tenant_id: str
    blueprint_id: str
    blueprint_version: int = 1
    canonical_event_type: str
    status: StitchStatus = StitchStatus.DRAFT
    name: str = ""
    description: str = ""
    bindings: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    source_connection_entity_id: str | None = None
    source_canonical_type: str | None = None
    mapping_spec_id: str | None = None
    condition: StitchCondition | None = None
    config: JsonDict = field(default_factory=dict)
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""
    event_routes: tuple[BlueprintEventRoute, ...] = ()

    def __post_init__(self) -> None:
        self.bindings = normalize_bindings(self.bindings)
        if not self.event_routes and self.canonical_event_type and self.blueprint_id:
            self.event_routes = (
                BlueprintEventRoute(
                    canonical_event_type=self.canonical_event_type,
                    target_handler_id=self.blueprint_id,
                    idempotency_key_field=self.idempotency_key_field,
                    concurrency_key_field=self.concurrency_key_field,
                ),
            )

    @property
    def is_active(self) -> bool:
        """True strictly when this Stitch is live and eligible for event routing."""
        return self.status is StitchStatus.ACTIVE

    def primary_connection_id(self, slot_key: str = "destination") -> str | None:
        """Returns the first bound connection ID for the given slot, if any."""
        ids = self.bindings.get(slot_key, ())
        return ids[0] if ids else None

    def all_bound_connection_ids(self) -> frozenset[str]:
        """Returns all unique connection IDs bound across every slot on this Stitch."""
        return frozenset(conn_id for ids in self.bindings.values() for conn_id in ids)

    def slot_keys_for_connection(self, connection_id: str) -> tuple[str, ...]:
        """Returns the ordered slot keys binding a given connection ID."""
        return tuple(
            slot_key for slot_key, ids in sorted(self.bindings.items()) if connection_id in ids
        )

    def route_for_event(self, canonical_event_type: str) -> BlueprintEventRoute | None:
        """Resolves the BlueprintEventRoute matching an incoming event type."""
        for route in self.event_routes:
            if route.canonical_event_type == canonical_event_type:
                return route
        return None

    def evaluate_payload(self, payload: JsonDict) -> Result[bool, FilterMismatchReason]:
        """Evaluate the declarative ConditionGroup / FilterPredicate tree with exact mismatch detail."""
        if self.condition is None:
            return Result.ok(True)
        return evaluate_condition(self.condition, payload)

    def matches_payload(self, payload: JsonDict) -> bool:
        """Evaluates declarative predicates against the canonical event payload."""
        return self.evaluate_payload(payload).is_ok

    def extract_idempotency_key(
        self,
        payload: JsonDict,
        fallback_event_id: str,
        *,
        route: BlueprintEventRoute | None = None,
    ) -> str:
        """Extract a Stitch-scoped idempotency key so multiple Stitches never collide."""
        key_field = route.idempotency_key_field if route is not None else self.idempotency_key_field
        if key_field:
            raw_val = payload.get(key_field)
            if raw_val is not None and str(raw_val).strip():
                return f"{self.id}:{raw_val}"
        return f"{self.id}:{fallback_event_id}"

    def extract_concurrency_key(
        self,
        payload: JsonDict,
        *,
        route: BlueprintEventRoute | None = None,
    ) -> str | None:
        """Extracts the concurrency key using the configured field if present."""
        key_field = route.concurrency_key_field if route is not None else self.concurrency_key_field
        if key_field:
            raw_val = payload.get(key_field)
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
                blueprint_id=self.blueprint_id,
                status=self.status.value,
            )
        )

    def activate(self) -> None:
        """Transitions this Stitch activation to ACTIVE."""
        self.status = StitchStatus.ACTIVE
        self.add_domain_event(
            StitchUpdatedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                canonical_event_type=self.canonical_event_type,
                blueprint_id=self.blueprint_id,
                status=self.status.value,
            )
        )

    def pause(self) -> None:
        """Transitions this Stitch activation to PAUSED."""
        self.status = StitchStatus.PAUSED
        self.add_domain_event(
            StitchUpdatedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                canonical_event_type=self.canonical_event_type,
                blueprint_id=self.blueprint_id,
                status=self.status.value,
            )
        )

    def mark_deleted(self) -> None:
        """Records a StitchDeletedEvent domain event on this aggregate."""
        self.add_domain_event(
            StitchDeletedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                blueprint_id=self.blueprint_id,
            )
        )

    def _apply_routing_updates(
        self,
        *,
        source_connection_entity_id: str | None | _UnsetType,
        source_canonical_type: str | None | _UnsetType,
        canonical_event_type: str | _UnsetType,
        idempotency_key_field: str | _UnsetType,
        concurrency_key_field: str | _UnsetType,
        event_routes: tuple[BlueprintEventRoute, ...] | _UnsetType,
    ) -> None:
        if not isinstance(source_connection_entity_id, _UnsetType):
            clean_ent = source_connection_entity_id.strip() if source_connection_entity_id else None
            self.source_connection_entity_id = clean_ent or None
        if not isinstance(source_canonical_type, _UnsetType):
            clean_ct = source_canonical_type.strip() if source_canonical_type else None
            self.source_canonical_type = clean_ct or None
        if not isinstance(canonical_event_type, _UnsetType):
            self.canonical_event_type = canonical_event_type.strip()
        if not isinstance(idempotency_key_field, _UnsetType):
            self.idempotency_key_field = idempotency_key_field.strip()
        if not isinstance(concurrency_key_field, _UnsetType):
            self.concurrency_key_field = concurrency_key_field.strip()
        if not isinstance(event_routes, _UnsetType):
            self.event_routes = event_routes

    def update_activation(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
        bindings: Mapping[str, Sequence[str]] | _UnsetType = UNSET,
        source_connection_entity_id: str | None | _UnsetType = UNSET,
        source_canonical_type: str | None | _UnsetType = UNSET,
        canonical_event_type: str | _UnsetType = UNSET,
        idempotency_key_field: str | _UnsetType = UNSET,
        concurrency_key_field: str | _UnsetType = UNSET,
        event_routes: tuple[BlueprintEventRoute, ...] | _UnsetType = UNSET,
        mapping_spec_id: str | None | _UnsetType = UNSET,
        condition: StitchCondition | None | _UnsetType = UNSET,
        config: JsonDict | _UnsetType = UNSET,
        status: StitchStatus | None = None,
    ) -> None:
        """Updates mutable tenant activation settings in place while keeping blueprint_id immutable."""
        if name is not None:
            self.name = name.strip()
        if description is not None:
            self.description = description.strip()
        if not isinstance(bindings, _UnsetType):
            self.bindings = normalize_bindings(bindings)
        self._apply_routing_updates(
            source_connection_entity_id=source_connection_entity_id,
            source_canonical_type=source_canonical_type,
            canonical_event_type=canonical_event_type,
            idempotency_key_field=idempotency_key_field,
            concurrency_key_field=concurrency_key_field,
            event_routes=event_routes,
        )
        if not isinstance(mapping_spec_id, _UnsetType):
            clean_spec_id = mapping_spec_id.strip() if mapping_spec_id else None
            self.mapping_spec_id = clean_spec_id or None
        if not isinstance(condition, _UnsetType):
            self.condition = condition
        if not isinstance(config, _UnsetType):
            self.config = dict(config)
        if status is not None:
            self.status = status

        self.add_domain_event(
            StitchUpdatedEvent(
                stitch_id=self.id,
                tenant_id=self.tenant_id,
                canonical_event_type=self.canonical_event_type,
                blueprint_id=self.blueprint_id,
                status=self.status.value,
            )
        )


__all__ = ["UNSET", "Stitch", "StitchStatus", "normalize_bindings"]
