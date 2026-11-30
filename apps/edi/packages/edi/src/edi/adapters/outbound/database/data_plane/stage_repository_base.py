from __future__ import annotations

import structlog
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from strace.domain import TracedAggregateRoot

from database.exceptions import DuplicateEntityError
from database.outbox_serializer import serialize_domain_event
from database.types import TenantSession
from edi.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from edi.adapters.outbound.database.models.data_plane import DataPlaneOutbox, TraceEvent
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.enums import EdiOutboxSource
from edi.ports.outbound.storage_port import StoragePort

logger = structlog.get_logger(__name__)


def event_idempotency_key(idempotency_key: str | None, *, index: int, event_count: int) -> str:
    base_key = idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY)
    return f"{base_key}_{index}" if event_count > 1 else base_key


class DataPlaneStageSqlAlchemyRepository(TenantSqlAlchemyRepository):
    """Shared base repository for EDI Data-Plane stage aggregates (EdiMessage, EdiJson)."""

    def __init__(self, session: TenantSession, storage: StoragePort) -> None:
        super().__init__(session)
        self.storage = storage

    async def _persist_trace_events(self, aggregate: TracedAggregateRoot) -> None:
        for t_event in aggregate.trace_events:
            try:
                async with self.session.begin_nested():
                    trace_record = TraceEvent(
                        id=t_event.id,
                        tenant_id=t_event.tenant_id,
                        trace_id=t_event.trace_id,
                        event_type=t_event.event_type,
                        actor=t_event.actor,
                        metadata_=t_event.metadata,
                    )
                    self.session.add(trace_record)
                    await self.flush()
            except DuplicateEntityError:
                logger.info(
                    "edi_stage_trace_event_deduplicated",
                    trace_event_id=t_event.id,
                    trace_id=t_event.trace_id,
                    event_type=t_event.event_type,
                )
        aggregate.clear_trace_events()

    async def _drain_stage_events(self, aggregate: TracedAggregateRoot) -> list[EventEnvelope]:
        envelopes: list[EventEnvelope] = []
        event_count = len(aggregate.domain_events)
        for index, event in enumerate(aggregate.domain_events):
            event_id = generate_id(DomainIdPrefix.EDI_DP_OUTBOX.value)
            idempotency_key = event_idempotency_key(
                event.idempotency_key,
                index=index,
                event_count=event_count,
            )
            payload_dict = serialize_domain_event(event)
            tenant_id = event.get_routing_tenant_id() or aggregate.tenant_id
            outbox_record = DataPlaneOutbox(
                id=event_id,
                tenant_id=tenant_id,
                idempotency_key=idempotency_key,
                event_type=event.event_name,
                payload=payload_dict,
            )
            try:
                async with self.session.begin_nested():
                    self.session.add(outbox_record)
                    await self.flush()
                envelopes.append(
                    EventEnvelope(
                        id=event_id,
                        source=EdiOutboxSource.EDI_DATA_PLANE,
                        tenant_id=tenant_id,
                        event_type=event.event_name,
                        payload=payload_dict,
                        idempotency_key=idempotency_key,
                    )
                )
            except DuplicateEntityError:
                logger.info(
                    "edi_stage_outbox_event_deduplicated",
                    idempotency_key=idempotency_key,
                    event_type=event.event_name,
                    tenant_id=tenant_id,
                )

        await self._persist_trace_events(aggregate)
        aggregate.clear_domain_events()
        return envelopes
