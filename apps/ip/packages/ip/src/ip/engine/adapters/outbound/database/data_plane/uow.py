"""SQLAlchemy Unit of Work implementation for Integration Platform Data Plane."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from ip.engine.adapters.outbound.database.models.data_plane import (
    IpDataPlaneOutboxRecord,
    IpProcessedEventModel,
)
from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.replay.ports import IpReplayLedgerRepositoryPort
from ip.engine.ports.outbound.batch_manifest_repository_port import BatchManifestRepositoryPort
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.inbound_record_repository_port import InboundRecordRepositoryPort
from ip.engine.ports.outbound.normalization_ledger_repository_port import (
    NormalizationLedgerRepositoryPort,
)
from ip.engine.ports.outbound.normalization_rejection_repository_port import (
    NormalizationRejectionRepositoryPort,
)
from ip.engine.ports.outbound.normalized_record_repository_port import (
    NormalizedRecordRepositoryPort,
)
from ip.engine.ports.outbound.outbound_record_repository_port import OutboundRecordRepositoryPort
from ip.engine.ports.outbound.pending_reference_repository_port import (
    PendingReferenceRepositoryPort,
)
from ip.engine.ports.outbound.quarantine_record_repository_port import (
    QuarantineRecordRepositoryPort,
)
from ip.engine.ports.outbound.replica_record_repository_port import ReplicaRecordRepositoryPort
from ip.engine.ports.outbound.replica_rejection_repository_port import (
    ReplicaRejectionRepositoryPort,
)
from ip.engine.ports.outbound.stitch_routing_decision_repository_port import (
    StitchRoutingDecisionRepositoryPort,
)
from ip.engine.ports.outbound.stream_sync_state_repository_port import (
    StreamSyncStateRepositoryPort,
)
from ip.engine.ports.outbound.sync_run_repository_port import SyncRunRepositoryPort
from ip.engine.ports.outbound.trace_dashboard_query_port import TraceDashboardQueryPort
from ip.engine.ports.outbound.uow import (
    DomainRepositoryKey,
    IpDataPlaneUnitOfWorkPort,
    TDomainRepo,
)
from outbox.domain.constants import OutboxStatus
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from sqlalchemy import delete, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from strace.ports import TraceRepositoryPort

from database.outbox_serializer import serialize_domain_event
from database.uow import BaseSqlAlchemyUnitOfWork


def build_ip_outbox_record_from_envelope(envelope: EventEnvelope) -> IpDataPlaneOutboxRecord:
    """Builds an IpDataPlaneOutboxRecord for staging an EventEnvelope."""
    now = datetime.now(UTC)
    return IpDataPlaneOutboxRecord(
        id=generate_id(IpIdPrefix.OUTBOX.value),
        tenant_id=envelope.tenant_id or "",
        idempotency_key=envelope.idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY.value),
        event_type=envelope.event_type,
        trace_id=envelope.trace_id,
        correlation_id=envelope.correlation_id,
        lane=envelope.lane.value,
        payload=serialize_domain_event(envelope),
        status=OutboxStatus.PENDING.value,
        attempts=0,
        created_at=now,
        updated_at=now,
    )


class SqlAlchemyIpDataPlaneUnitOfWork(BaseSqlAlchemyUnitOfWork, IpDataPlaneUnitOfWorkPort):
    """Concrete Unit of Work for the Integration Platform Data Plane (tenant shards)."""

    inbound_records: InboundRecordRepositoryPort
    replica_records: ReplicaRecordRepositoryPort
    replica_rejections: ReplicaRejectionRepositoryPort
    normalized_records: NormalizedRecordRepositoryPort
    entity_maps: GlobalEntityMapRepositoryPort
    outbound_records: OutboundRecordRepositoryPort
    quarantine_records: QuarantineRecordRepositoryPort
    normalization_ledger: NormalizationLedgerRepositoryPort
    normalization_rejections: NormalizationRejectionRepositoryPort
    pending_references: PendingReferenceRepositoryPort
    traces: TraceRepositoryPort
    trace_dashboard: TraceDashboardQueryPort
    batch_manifests: BatchManifestRepositoryPort
    replay_ledger: IpReplayLedgerRepositoryPort
    routing_decisions: StitchRoutingDecisionRepositoryPort
    sync_runs: SyncRunRepositoryPort
    stream_sync_states: StreamSyncStateRepositoryPort

    def __init__(
        self,
        tenant_session: AsyncSession,
        *,
        inbound_records: InboundRecordRepositoryPort,
        replica_records: ReplicaRecordRepositoryPort,
        replica_rejections: ReplicaRejectionRepositoryPort,
        normalized_records: NormalizedRecordRepositoryPort,
        entity_maps: GlobalEntityMapRepositoryPort,
        outbound_records: OutboundRecordRepositoryPort,
        quarantine_records: QuarantineRecordRepositoryPort,
        normalization_ledger: NormalizationLedgerRepositoryPort,
        normalization_rejections: NormalizationRejectionRepositoryPort,
        pending_references: PendingReferenceRepositoryPort,
        traces: TraceRepositoryPort,
        trace_dashboard: TraceDashboardQueryPort,
        batch_manifests: BatchManifestRepositoryPort,
        replay_ledger: IpReplayLedgerRepositoryPort,
        routing_decisions: StitchRoutingDecisionRepositoryPort,
        sync_runs: SyncRunRepositoryPort,
        stream_sync_states: StreamSyncStateRepositoryPort,
        domain_repositories: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(tenant_session)
        self.tenant_session = tenant_session
        self.inbound_records = inbound_records
        self.replica_records = replica_records
        self.replica_rejections = replica_rejections
        self.normalized_records = normalized_records
        self.entity_maps = entity_maps
        self.outbound_records = outbound_records
        self.quarantine_records = quarantine_records
        self.normalization_ledger = normalization_ledger
        self.normalization_rejections = normalization_rejections
        self.pending_references = pending_references
        self.traces = traces
        self.trace_dashboard = trace_dashboard
        self.batch_manifests = batch_manifests
        self.replay_ledger = replay_ledger
        self.routing_decisions = routing_decisions
        self.sync_runs = sync_runs
        self.stream_sync_states = stream_sync_states
        self._domain_repositories: dict[str, object] = (
            dict(domain_repositories) if domain_repositories is not None else {}
        )

    def resolve_domain_repository(
        self, key: DomainRepositoryKey[TDomainRepo]
    ) -> TDomainRepo | None:
        repo = self._domain_repositories.get(key.name)
        if repo is None:
            return None
        return key.narrow(repo)

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        """Atomically claims an inbound event idempotency key in ip_processed_events."""
        stmt = (
            pg_insert(IpProcessedEventModel)
            .values(
                idempotency_key=idempotency_key,
                tenant_id=tenant_id,
            )
            .on_conflict_do_nothing(index_elements=[IpProcessedEventModel.idempotency_key])
            .returning(IpProcessedEventModel.idempotency_key)
        )
        result = await self.tenant_session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        """Releases a previously claimed idempotency key when a chunk fails transiently (NACK)."""
        stmt = delete(IpProcessedEventModel).where(
            IpProcessedEventModel.idempotency_key == idempotency_key,
            IpProcessedEventModel.tenant_id == tenant_id,
        )
        await self.tenant_session.execute(stmt)

    async def stage_outbox_envelope(self, envelope: EventEnvelope) -> None:
        """Idempotently stages an EventEnvelope into `public.ip_outbox` within the current shard transaction."""
        record = build_ip_outbox_record_from_envelope(envelope)
        stmt = (
            pg_insert(IpDataPlaneOutboxRecord)
            .values(
                id=record.id,
                tenant_id=record.tenant_id,
                idempotency_key=record.idempotency_key,
                event_type=record.event_type,
                trace_id=record.trace_id,
                correlation_id=record.correlation_id,
                lane=record.lane,
                payload=record.payload,
                status=record.status,
                attempts=record.attempts,
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
            .on_conflict_do_nothing(index_elements=[IpDataPlaneOutboxRecord.idempotency_key])
        )
        await self.tenant_session.execute(stmt)

    async def acquire_advisory_xact_lock(self, lock_key: str) -> None:
        """Acquires a 64-bit transaction-scoped PostgreSQL advisory lock on `lock_key`."""
        await self.tenant_session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": lock_key},
        )


__all__ = ["SqlAlchemyIpDataPlaneUnitOfWork", "build_ip_outbox_record_from_envelope"]
