"""GlobalEntityMap and NormalizedRecord traced aggregate roots for Layer 3."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import ClassVar

from seedwork.domain.types import JsonDict, JsonValue
from seedwork.utils import generate_id
from strace.domain import TracedAggregateRoot, TraceReplayMetadata

from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.normalization.dtos import CanonicalDataDict
from ip.engine.domain.normalization.enums import GemMatchStatus
from ip.engine.domain.normalization.events import (
    GemMappingResolvedEvent,
    NormalizedRecordCreatedEvent,
)
from ip.engine.domain.trace.enums import IpTraceEventType, PipelineStage, TraceEventStatus
from ip.engine.domain.trace.trace_event import IpTraceEvent

__all__ = ["GlobalEntityMap", "NormalizedRecord"]


def _coerce_decimal_value(value: object) -> JsonValue:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _coerce_decimal_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_coerce_decimal_value(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _coerce_canonical_json_dict(data: Mapping[str, object]) -> JsonDict:
    return {str(k): _coerce_decimal_value(v) for k, v in data.items()}


@dataclass(kw_only=True, eq=False)
class GlobalEntityMap(TracedAggregateRoot):
    """Traced Aggregate Root resolving Source System ID <-> Canonical ID <-> Destination System ID."""

    ID_PREFIX: ClassVar[str] = IpIdPrefix.GEM.value

    id: str
    entity_domain: str
    canonical_id: str
    source_connection_id: str
    source_entity_id: str
    dest_connection_id: str | None = None
    dest_entity_id: str | None = None
    natural_key: str | None = None
    match_status: GemMatchStatus = GemMatchStatus.UNMATCHED
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        trace_id: str,
        entity_domain: str,
        canonical_id: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str | None = None,
        dest_entity_id: str | None = None,
        natural_key: str | None = None,
        match_status: GemMatchStatus | None = None,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
    ) -> GlobalEntityMap:
        now = datetime.now(UTC)
        resolved_status = (
            match_status
            if match_status is not None
            else (
                GemMatchStatus.AUTO_MATCHED
                if dest_connection_id and dest_entity_id
                else GemMatchStatus.UNMATCHED
            )
        )
        entry = cls(
            id=generate_id(cls.ID_PREFIX),
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
            replay_count=replay_count,
            entity_domain=entity_domain,
            canonical_id=canonical_id,
            source_connection_id=source_connection_id,
            source_entity_id=source_entity_id,
            dest_connection_id=dest_connection_id,
            dest_entity_id=dest_entity_id,
            natural_key=natural_key.strip() if natural_key and natural_key.strip() else None,
            match_status=resolved_status,
            created_at=now,
            updated_at=now,
        )
        if dest_connection_id and dest_entity_id:
            entry.add_domain_event(
                GemMappingResolvedEvent(
                    gem_id=entry.id,
                    tenant_id=entry.tenant_id,
                    entity_domain=entry.entity_domain,
                    source_connection_id=entry.source_connection_id,
                    source_entity_id=entry.source_entity_id,
                    dest_connection_id=dest_connection_id,
                    dest_entity_id=dest_entity_id,
                    match_status=entry.match_status.value,
                    trace_id=entry.trace_id,
                    correlation_id=entry.correlation_id,
                )
            )
        return entry

    def update_natural_key(self, natural_key: str | None) -> None:
        """Updates the stored natural key when a non-empty value is supplied."""
        if natural_key is None:
            return
        cleaned = natural_key.strip()
        if cleaned and cleaned != self.natural_key:
            self.natural_key = cleaned
            self.updated_at = datetime.now(UTC)

    def bind_destination(self, dest_connection_id: str, dest_entity_id: str) -> None:
        """Binds the destination connection and external ID once synced or auto-matched.

        Never downgrades or overwrites an explicitly CONFIRMED binding, and stays idempotent
        when an AUTO_MATCHED binding is already identical.
        """
        if self.match_status is GemMatchStatus.CONFIRMED:
            return
        if (
            self.match_status is GemMatchStatus.AUTO_MATCHED
            and self.dest_connection_id == dest_connection_id
            and self.dest_entity_id == dest_entity_id
        ):
            return
        self.dest_connection_id = dest_connection_id
        self.dest_entity_id = dest_entity_id
        self.match_status = GemMatchStatus.AUTO_MATCHED
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            GemMappingResolvedEvent(
                gem_id=self.id,
                tenant_id=self.tenant_id,
                entity_domain=self.entity_domain,
                source_connection_id=self.source_connection_id,
                source_entity_id=self.source_entity_id,
                dest_connection_id=dest_connection_id,
                dest_entity_id=dest_entity_id,
                match_status=self.match_status.value,
                trace_id=self.trace_id,
                correlation_id=self.correlation_id,
            )
        )

    def confirm_destination(
        self,
        dest_connection_id: str,
        dest_entity_id: str,
        *,
        actor: str = "",
    ) -> None:
        """Explicitly confirms a destination crosswalk binding via Customer Support / Admin review."""
        self.dest_connection_id = dest_connection_id
        self.dest_entity_id = dest_entity_id
        self.match_status = GemMatchStatus.CONFIRMED
        self.updated_at = datetime.now(UTC)
        self.add_trace_event(
            IpTraceEvent.create(
                tenant_id=self.tenant_id,
                trace_id=self.trace_id,
                correlation_id=self.correlation_id,
                event_type=IpTraceEventType.GEM_CONFIRMED.value,
                stage=PipelineStage.NORMALIZE,
                status=TraceEventStatus.SUCCESS,
                summary_message=(
                    f"Confirmed GEM crosswalk for {self.entity_domain} "
                    f"'{self.source_entity_id}' -> '{dest_entity_id}'."
                ),
                actor=actor or "SYSTEM",
            )
        )
        self.add_domain_event(
            GemMappingResolvedEvent(
                gem_id=self.id,
                tenant_id=self.tenant_id,
                entity_domain=self.entity_domain,
                source_connection_id=self.source_connection_id,
                source_entity_id=self.source_entity_id,
                dest_connection_id=dest_connection_id,
                dest_entity_id=dest_entity_id,
                match_status=self.match_status.value,
                actor=actor,
                trace_id=self.trace_id,
                correlation_id=self.correlation_id,
            )
        )

    def mark_unmatched(self, *, natural_key: str | None = None) -> None:
        """Marks an unconfirmed entry as UNMATCHED while clearing stale destination fields."""
        if self.match_status is GemMatchStatus.CONFIRMED:
            return
        self.dest_connection_id = None
        self.dest_entity_id = None
        if natural_key is not None and natural_key.strip():
            self.natural_key = natural_key.strip()
        self.match_status = GemMatchStatus.UNMATCHED
        self.updated_at = datetime.now(UTC)


@dataclass(kw_only=True, eq=False)
class NormalizedRecord(TracedAggregateRoot):
    """Traced Aggregate Root representing a normalized canonical record audit entry in Layer 3."""

    ID_PREFIX: ClassVar[str] = IpIdPrefix.NORMALIZED.value

    id: str
    connection_id: str
    canonical_type: str
    source_id: str
    canonical_data: CanonicalDataDict
    normalized_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        connection_id: str,
        canonical_type: str,
        source_id: str,
        canonical_data: CanonicalDataDict,
        trace_id: str,
        correlation_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int = 0,
    ) -> NormalizedRecord:
        record_id = generate_id(cls.ID_PREFIX)
        type_str = str(canonical_type)
        record = cls(
            id=record_id,
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=correlation_id,
            parent_trace_id=parent_trace_id,
            original_trace_id=original_trace_id,
            replay_count=replay_count,
            connection_id=connection_id,
            canonical_type=type_str,
            source_id=source_id,
            canonical_data=dict(canonical_data),
            normalized_at=datetime.now(UTC),
        )
        record.add_trace_event(
            IpTraceEvent.create(
                tenant_id=tenant_id,
                trace_id=trace_id,
                correlation_id=correlation_id,
                event_type=IpTraceEventType.NORMALIZED.value,
                stage=PipelineStage.NORMALIZE,
                status=TraceEventStatus.SUCCESS,
                summary_message=f"Normalized {type_str} from source '{source_id}'.",
            )
        )
        record.add_domain_event(
            NormalizedRecordCreatedEvent(
                record_id=record_id,
                tenant_id=tenant_id,
                connection_id=connection_id,
                canonical_type=type_str,
                source_id=source_id,
                trace_id=trace_id,
                correlation_id=correlation_id,
                parent_trace_id=parent_trace_id,
                original_trace_id=original_trace_id,
                replay_count=replay_count,
            )
        )
        return record

    def clone_for_replay(
        self,
        *,
        new_id: str | None = None,
        new_trace_id: str | None = None,
        parent_trace_id: str | None = None,
        original_trace_id: str | None = None,
        replay_count: int | None = None,
        modified_canonical_data: CanonicalDataDict | None = None,
        actor: str = "SYSTEM",
    ) -> NormalizedRecord:
        resolved_id = new_id or generate_id(self.ID_PREFIX)
        resolved_trace_id = new_trace_id or generate_id(IpIdPrefix.TRACE.value)
        resolved_parent_id = parent_trace_id or self.trace_id
        root_trace_id = original_trace_id or self.original_trace_id or self.trace_id
        next_replay_count = replay_count if replay_count is not None else self.replay_count + 1
        is_modified = modified_canonical_data is not None
        payload = (
            dict(modified_canonical_data)
            if modified_canonical_data is not None
            else dict(self.canonical_data)
        )

        cloned = NormalizedRecord(
            id=resolved_id,
            tenant_id=self.tenant_id,
            trace_id=resolved_trace_id,
            correlation_id=self.correlation_id,
            parent_trace_id=resolved_parent_id,
            original_trace_id=root_trace_id,
            replay_count=next_replay_count,
            connection_id=self.connection_id,
            canonical_type=self.canonical_type,
            source_id=self.source_id,
            canonical_data=payload,
            normalized_at=datetime.now(UTC),
        )
        event_type = (
            IpTraceEventType.MODIFIED_AND_REPLAYED
            if is_modified
            else IpTraceEventType.REPLAY_TRIGGERED
        )
        summary = (
            f"Modified and replayed canonical {self.canonical_type} from '{resolved_parent_id}' (attempt #{next_replay_count})."
            if is_modified
            else f"Replayed canonical {self.canonical_type} from '{resolved_parent_id}' (attempt #{next_replay_count})."
        )
        cloned.add_trace_event(
            IpTraceEvent.create(
                tenant_id=self.tenant_id,
                trace_id=resolved_trace_id,
                correlation_id=self.correlation_id,
                event_type=event_type.value,
                actor=actor,
                stage=PipelineStage.NORMALIZE,
                status=TraceEventStatus.RETRIED,
                summary_message=summary,
                replay_metadata=TraceReplayMetadata(
                    parent_trace_id=resolved_parent_id,
                    original_trace_id=root_trace_id,
                    replay_count=next_replay_count,
                ),
            )
        )
        event_canonical_data: JsonDict | None = (
            _coerce_canonical_json_dict(modified_canonical_data)
            if modified_canonical_data is not None
            else None
        )
        cloned.add_domain_event(
            NormalizedRecordCreatedEvent(
                record_id=resolved_id,
                tenant_id=self.tenant_id,
                connection_id=self.connection_id,
                canonical_type=self.canonical_type,
                source_id=self.source_id,
                trace_id=resolved_trace_id,
                correlation_id=self.correlation_id,
                parent_trace_id=resolved_parent_id,
                original_trace_id=root_trace_id,
                replay_count=next_replay_count,
                canonical_data=event_canonical_data,
            )
        )
        return cloned
