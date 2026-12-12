"""Zero-mock unit tests for generic IP Engine Phase B Control Plane use cases."""

from __future__ import annotations

import contextlib
import hashlib
import os
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from datetime import datetime, timedelta
from types import TracebackType

import pytest
from database.router import DatabaseRouterPort
from database.types import GlobalSession, TenantSession
from ip.engine.adapters.outbound.stitches import (
    DurableWorkflowOrchestratorAdapter,
)
from ip.engine.adapters.outbound.stitches.stitch_adapters import (
    IpStitchCanonicalDispatcherAdapter,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.application.use_cases.connections.connection_entity_use_cases import (
    AddConnectionEntityCommand,
    AddConnectionEntityUseCase,
    ConnectionEntityFieldDTO,
    ListConnectionEntitiesQuery,
    ListConnectionEntitiesUseCase,
    RemoveConnectionEntityCommand,
    RemoveConnectionEntityUseCase,
    ResetConnectionEntityCheckpointCommand,
    ResetConnectionEntityCheckpointUseCase,
    UpdateConnectionEntityCommand,
    UpdateConnectionEntityUseCase,
)
from ip.engine.application.use_cases.ingestion.run_sync_use_case import (
    RunSyncCommand,
    RunSyncUseCase,
)
from ip.engine.application.use_cases.ingestion.sync_run_use_cases import (
    GetSyncRunQuery,
    GetSyncRunUseCase,
    ListSyncRunsQuery,
    ListSyncRunsUseCase,
    TriggerSyncRunCommand,
    TriggerSyncRunUseCase,
)
from ip.engine.application.use_cases.stitch import (
    DispatchCanonicalEventToStitchesCommand,
    DispatchCanonicalEventToStitchesUseCase,
    GetBlueprintQuery,
    GetBlueprintUseCase,
    GetStitchRunQuery,
    GetStitchRunUseCase,
    ListBlueprintsQuery,
    ListBlueprintsUseCase,
    ListStitchesQuery,
    ListStitchesUseCase,
    ListStitchRunsQuery,
    ListStitchRunsUseCase,
    RegisterStitchCommand,
    RegisterStitchUseCase,
    TriggerStitchEventCommand,
    TriggerStitchEventUseCase,
)
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import (
    AuthType,
    ConnectionStatus,
)
from ip.engine.domain.exceptions import (
    DuplicateConnectionFingerprintError,
    IpError,
    IpErrorCode,
    PayloadNotFoundError,
    Result,
    StitchRunNotFoundError,
    TenantShardNotFoundError,
)
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import (
    EntitySyncFrom,
    EntitySyncSchedule,
    SyncMode,
    SyncRunKind,
    SyncRunStatus,
)
from ip.engine.domain.replication.events import (
    ConnectionEntitySubscribedEvent,
)
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.domain.stitch.blueprint import (
    BlueprintEventRoute,
    BlueprintManifest,
    BlueprintTriggerMode,
    BlueprintVisibility,
)
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.connection_entity_repository_port import (
    ConnectionEntityRepositoryPort,
)
from ip.engine.ports.outbound.connection_repository_port import ConnectionRepositoryPort
from ip.engine.ports.outbound.connector_port import (
    AppSpecDTO,
    ConnectionCheckResultDTO,
    DiscoveredCatalogDTO,
    RecordEnvelopeDTO,
    SourceConnectorPort,
)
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
from ip.engine.ports.outbound.stitch_catalog_registry_port import StitchShardGatewayPort
from ip.engine.ports.outbound.stitch_repository_port import (
    StitchRepositoryPort,
)
from ip.engine.ports.outbound.stream_sync_state_repository_port import (
    StreamSyncStateRepositoryPort,
)
from ip.engine.ports.outbound.sync_run_repository_port import SyncRunRepositoryPort
from ip.engine.ports.outbound.tiered_storage_port import (
    TieredStoragePort,
    TieredStorageResultDTO,
)
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
from orchestration.application.services import (
    InMemoryWorkflowDefinitionRegistry,
    WorkflowStepSchedulerService,
)
from orchestration.application.use_cases import (
    StartRunUseCase,
)
from orchestration.domain.constants import EffectPolicy, NodeKind, Priority, RunStatus
from orchestration.domain.definition import (
    NodeDefinition,
    WaitEventSpec,
    WorkflowDefinition,
)
from orchestration.domain.run import WorkflowRun
from orchestration.testing import InMemoryWorkflowUnitOfWork
from security.ports.cipher_port import CipherPort
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope
from strace.ports import TraceRepositoryPort


def _create_synthetic_workflow_registry() -> InMemoryWorkflowDefinitionRegistry:
    registry = InMemoryWorkflowDefinitionRegistry()
    registry.register(
        WorkflowDefinition(
            workflow_id="workflow.reconcile_alpha_stitch",
            version=1,
            default_priority=Priority.REALTIME,
            description="Synthetic three-step correlation workflow.",
            nodes=(
                NodeDefinition(
                    node_key="lookup_alpha_replica",
                    kind=NodeKind.TASK,
                    step_type="ip.handler",
                    effect_policy=EffectPolicy.PURE,
                ),
                NodeDefinition(
                    node_key="wait_alpha_signal",
                    kind=NodeKind.WAIT_FOR_EVENT,
                    parents=("lookup_alpha_replica",),
                    wait_event=WaitEventSpec(
                        event_key="canonical.alpha_confirmed.normalized",
                        timeout=timedelta(hours=2),
                    ),
                ),
                NodeDefinition(
                    node_key="notify_ops_sink",
                    kind=NodeKind.TASK,
                    step_type="ip.handler",
                    parents=("wait_alpha_signal",),
                    effect_policy=EffectPolicy.IDEMPOTENT_EFFECT,
                ),
            ),
        )
    )
    registry.register(
        WorkflowDefinition(
            workflow_id="workflow.sync_alpha_to_sink_stitch",
            version=1,
            default_priority=Priority.BULK,
            description="Synthetic two-step outbound delivery workflow.",
            nodes=(
                NodeDefinition(
                    node_key="lookup_beta_context",
                    kind=NodeKind.TASK,
                    step_type="ip.handler",
                    effect_policy=EffectPolicy.PURE,
                ),
                NodeDefinition(
                    node_key="dispatch_sink_record",
                    kind=NodeKind.TASK,
                    step_type="ip.handler",
                    parents=("lookup_beta_context",),
                    effect_policy=EffectPolicy.RECONCILABLE_EFFECT,
                ),
            ),
        )
    )
    return registry


def _create_synthetic_stitch_catalog(
    tenant_id: str = "ten_default",
) -> InMemoryStitchCatalogRegistry:
    catalog = InMemoryStitchCatalogRegistry()
    catalog.register_stitch(
        Stitch(
            id="stch_default_alpha_sync",
            tenant_id=tenant_id,
            blueprint_id="workflow.sync_alpha_to_sink_stitch",
            canonical_event_type="canonical.record_alpha.v1",
            status=StitchStatus.ACTIVE,
        )
    )
    catalog.register_stitch(
        Stitch(
            id="stch_default_beta_reconcile",
            tenant_id=tenant_id,
            blueprint_id="workflow.reconcile_alpha_stitch",
            canonical_event_type="canonical.record_beta.v1",
            status=StitchStatus.ACTIVE,
        )
    )
    return catalog


class _InMemoryConnectionRepo(ConnectionRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, Connection] = {}

    async def save(
        self, connection: Connection
    ) -> Result[Connection, DuplicateConnectionFingerprintError]:
        self.items[connection.id] = connection
        return Result.ok(connection)

    async def get_by_id(self, connection_id: str) -> Connection | None:
        return self.items.get(connection_id)

    async def get_by_fingerprint(self, tenant_id: str, fingerprint: str) -> Connection | None:
        return None

    async def list_by_tenant(
        self, tenant_id: str, status: ConnectionStatus | None = None
    ) -> Sequence[Connection]:
        return [c for c in self.items.values() if c.tenant_id == tenant_id]

    async def list_statuses_by_tenant(self, tenant_id: str) -> list[ConnectionStatus]:
        return [conn.status for conn in await self.list_by_tenant(tenant_id)]


class _InMemoryConnectionEntityRepo(ConnectionEntityRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[tuple[str, str, str], ConnectionEntity] = {}

    async def save(self, entity: ConnectionEntity) -> None:
        self.items[(entity.tenant_id, entity.connection_id, entity.stream_name)] = entity

    async def get_by_stream(
        self, tenant_id: str, connection_id: str, stream_name: str
    ) -> ConnectionEntity | None:
        return self.items.get((tenant_id, connection_id, stream_name))

    async def list_by_connection(
        self, tenant_id: str, connection_id: str
    ) -> Sequence[ConnectionEntity]:
        return [
            e
            for e in self.items.values()
            if e.tenant_id == tenant_id and e.connection_id == connection_id
        ]

    async def list_by_tenant(self, tenant_id: str) -> Sequence[ConnectionEntity]:
        return [e for e in self.items.values() if e.tenant_id == tenant_id]

    async def list_scheduled_enabled(self) -> Sequence[ConnectionEntity]:
        return [
            e
            for e in self.items.values()
            if e.is_enabled and e.schedule != EntitySyncSchedule.MANUAL
        ]

    async def delete(self, entity: ConnectionEntity) -> None:
        self.items.pop((entity.tenant_id, entity.connection_id, entity.stream_name), None)


class _InMemorySyncRunRepo(SyncRunRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, SyncRun] = {}

    async def save(self, run: SyncRun) -> None:
        self.items[run.id] = run

    async def get_by_id(self, run_id: str, tenant_id: str) -> SyncRun | None:
        r = self.items.get(run_id)
        return r if r is not None and r.tenant_id == tenant_id else None

    async def get_by_trace_id(self, trace_id: str, tenant_id: str) -> Sequence[SyncRun]:
        return [
            r for r in self.items.values() if r.trace_id == trace_id and r.tenant_id == tenant_id
        ]

    async def get_active_run(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        for r in self.items.values():
            if (
                r.tenant_id == tenant_id
                and r.connection_id == connection_id
                and r.stream == stream
                and r.status in (SyncRunStatus.PENDING, SyncRunStatus.RUNNING)
            ):
                return r
        return None

    async def get_active_run_for_update(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        return await self.get_active_run(tenant_id, connection_id, stream)

    async def list_active_by_tenant(self, tenant_id: str) -> Sequence[SyncRun]:
        return [
            r
            for r in self.items.values()
            if r.tenant_id == tenant_id
            and r.status in (SyncRunStatus.PENDING, SyncRunStatus.RUNNING)
        ]

    async def list_stale_active_runs(
        self,
        tenant_id: str,
        *,
        pending_before: datetime,
        running_before: datetime,
    ) -> Sequence[SyncRun]:
        return [
            r
            for r in self.items.values()
            if r.tenant_id == tenant_id
            and (
                (r.status == SyncRunStatus.PENDING and r.created_at < pending_before)
                or (r.status == SyncRunStatus.RUNNING and r.updated_at < running_before)
            )
        ]

    async def get_latest_generation_id(
        self, tenant_id: str, connection_id: str, stream: str
    ) -> int:
        gen = 1
        for r in self.items.values():
            if r.tenant_id == tenant_id and r.connection_id == connection_id and r.stream == stream:
                gen = max(gen, r.generation_id)
        return gen

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
        limit: int = 50,
    ) -> Sequence[SyncRun]:
        return [
            r
            for r in self.items.values()
            if r.tenant_id == tenant_id and r.connection_id == connection_id
        ][:limit]


class _InMemoryStreamSyncStateRepo(StreamSyncStateRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[tuple[str, str, str], StreamSyncState] = {}

    async def get_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> StreamSyncState | None:
        return self.items.get((tenant_id, connection_id, stream_name))

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
    ) -> Sequence[StreamSyncState]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id and s.connection_id == connection_id
        ]

    async def list_by_tenant(self, tenant_id: str) -> Sequence[StreamSyncState]:
        return [s for s in self.items.values() if s.tenant_id == tenant_id]

    async def save(self, state: StreamSyncState) -> None:
        self.items[(state.tenant_id, state.connection_id, state.stream_name)] = state

    async def delete_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> None:
        self.items.pop((tenant_id, connection_id, stream_name), None)


class _InMemoryStitchRepo(StitchRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], Stitch] = {}

    async def save(self, stitch: Stitch) -> None:
        self.items[(stitch.id, stitch.tenant_id)] = stitch

    async def get_by_id(self, *, tenant_id: str, stitch_id: str) -> Stitch | None:
        return self.items.get((stitch_id, tenant_id))

    async def list_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return [s for s in self.items.values() if s.tenant_id == tenant_id]

    async def list_for_event(self, *, tenant_id: str, canonical_event_type: str) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id
            and s.route_for_event(canonical_event_type) is not None
            and s.is_active
        ]

    async def list_by_mapping_spec_id(
        self, *, tenant_id: str, mapping_spec_id: str
    ) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id and s.mapping_spec_id == mapping_spec_id
        ]

    async def list_by_connection_id(self, *, tenant_id: str, connection_id: str) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id and connection_id in s.all_bound_connection_ids()
        ]

    async def list_by_source_connection_entity_id(
        self, *, tenant_id: str, connection_entity_id: str
    ) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id and s.source_connection_entity_id == connection_entity_id
        ]

    async def delete(self, stitch: Stitch) -> None:
        self.items.pop((stitch.id, stitch.tenant_id), None)

    async def count_active_by_tenant(self, *, tenant_id: str) -> int:
        return sum(
            1 for stitch in await self.list_by_tenant(tenant_id=tenant_id) if stitch.is_active
        )


class _InMemoryControlPlaneUoW(IpControlPlaneUnitOfWorkPort):
    connections: ConnectionRepositoryPort
    entities: ConnectionEntityRepositoryPort
    stitches: StitchRepositoryPort

    def __init__(self) -> None:
        self.connections = _InMemoryConnectionRepo()
        self.entities = _InMemoryConnectionEntityRepo()
        self.stitches = _InMemoryStitchRepo()
        self.committed = False

    async def __aenter__(self) -> _InMemoryControlPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        _ = (tenant_id, idempotency_key)
        return True

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        _ = (tenant_id, idempotency_key)

    async def stage_outbox_envelope(self, envelope: EventEnvelope) -> None:
        _ = envelope


class _InMemoryDataPlaneUoWProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(self, dp_uow: IpDataPlaneUnitOfWorkPort) -> None:
        self._dp_uow = dp_uow

    async def resolve_shard_info(
        self, target_tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        _ = target_tenant_id
        return Result.ok(("shard-01", "in-memory://shard-01"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self,
        target_tenant_id: str,
        shard_id: str,
        shard_dsn: str,
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (target_tenant_id, shard_id, shard_dsn)
        yield self._dp_uow


class _InMemoryInboundRecordRepository(InboundRecordRepositoryPort):
    def __init__(self) -> None:
        self.records: dict[str, InboundRecord] = {}

    async def save(self, record: InboundRecord) -> None:
        self.records[record.id] = record

    async def get_by_id(self, record_id: str, tenant_id: str) -> InboundRecord | None:
        rec = self.records.get(record_id)
        return rec if rec and rec.tenant_id == tenant_id else None

    async def list_by_range(
        self,
        tenant_id: str,
        *,
        batch_id: str = "",
        range_start: str = "",
        range_end: str = "",
        record_ids: Sequence[str] = (),
    ) -> Sequence[InboundRecord]:
        target_ids = list(record_ids) or ([range_start] if range_start else [])
        return [
            self.records[rec_id]
            for rec_id in target_ids
            if rec_id in self.records and self.records[rec_id].tenant_id == tenant_id
        ]

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        hydrate_payloads: bool = False,
    ) -> Sequence[InboundRecord]:
        return [
            r for r in self.records.values() if r.trace_id == trace_id and r.tenant_id == tenant_id
        ]

    async def get_by_external_event_id(
        self, tenant_id: str, connection_id: str, external_event_id: str
    ) -> InboundRecord | None:
        return None


class _InMemoryDataPlaneUoW(IpDataPlaneUnitOfWorkPort):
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
    sync_runs: SyncRunRepositoryPort
    stream_sync_states: StreamSyncStateRepositoryPort
    traces: TraceRepositoryPort

    def __init__(self) -> None:
        self.inbound_records = _InMemoryInboundRecordRepository()
        self.sync_runs = _InMemorySyncRunRepo()
        self.stream_sync_states = _InMemoryStreamSyncStateRepo()
        self.committed = False

    async def __aenter__(self) -> _InMemoryDataPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        _ = (tenant_id, idempotency_key)
        return True

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        _ = (tenant_id, idempotency_key)

    async def stage_outbox_envelope(self, envelope: EventEnvelope) -> None:
        _ = envelope


class _InMemoryDataPlaneUoWProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(self, dp_uow: IpDataPlaneUnitOfWorkPort) -> None:
        self._dp_uow = dp_uow

    async def resolve_shard_info(
        self, target_tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        _ = target_tenant_id
        return Result.ok(("shard-01", "in-memory://shard-01"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self,
        target_tenant_id: str,
        shard_id: str,
        shard_dsn: str,
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (target_tenant_id, shard_id, shard_dsn)
        yield self._dp_uow


class _InMemoryCipher(CipherPort):
    def encrypt_str(self, text: str) -> str:
        return "enc_" + text

    def decrypt_str(self, ciphertext: str) -> str:
        return ciphertext.removeprefix("enc_")

    def encrypt_dict(self, data: JsonDict) -> bytes:
        return b"encrypted"

    def decrypt_dict(self, encrypted_bytes: bytes) -> JsonDict:
        return {}


class _InMemoryTieredStorage(TieredStoragePort):
    async def store(
        self,
        tenant_id: str,
        trace_id: str,
        payload_bytes: bytes,
        parsed_payload: JsonValue | None = None,
    ) -> TieredStorageResultDTO:
        return TieredStorageResultDTO(
            is_inlined=True,
            raw_payload=parsed_payload if isinstance(parsed_payload, dict) else None,
            s3_key=None,
            payload_size_bytes=len(payload_bytes),
            payload_sha256=hashlib.sha256(payload_bytes).hexdigest(),
        )

    async def retrieve(self, result: TieredStorageResultDTO) -> Result[bytes, PayloadNotFoundError]:
        return Result.ok(b"")


class _InMemoryPagingConnector(SourceConnectorPort):
    def __init__(self, record_batches: list[list[JsonDict]]) -> None:
        self._record_batches = record_batches

    @property
    def app_id(self) -> str:
        return "acme_source"

    def spec(self) -> AppSpecDTO:
        raise NotImplementedError

    async def check(
        self, public_config: JsonDict, credentials: JsonDict
    ) -> ConnectionCheckResultDTO:
        raise NotImplementedError

    async def discover(
        self,
        connection_id: str,
        public_config: JsonDict,
        credentials: JsonDict,
        *,
        tenant_id: str = "",
    ) -> DiscoveredCatalogDTO:
        raise NotImplementedError

    async def list_objects(
        self,
        stream_name: str,
        public_config: JsonDict,
        credentials: JsonDict,
        limit: int = 100,
        cursor: str | None = None,
        *,
        tenant_id: str = "",
        connection_id: str = "",
    ) -> Sequence[str]:
        return []

    async def read_stream(
        self,
        stream_name: str,
        public_config: JsonDict,
        credentials: JsonDict,
        cursor: str | None = None,
        limit: int = 100,
        *,
        tenant_id: str = "",
        connection_id: str = "",
    ) -> AsyncIterator[RecordEnvelopeDTO]:
        _ = (tenant_id, connection_id)
        for batch in self._record_batches:
            for item in batch:
                yield RecordEnvelopeDTO(
                    stream_name=stream_name,
                    record_id=str(item.get("id", "")),
                    data=item,
                    emitted_at="2026-10-23T10:00:00Z",
                    cursor_value=str(item.get("timestamp")),
                )

    async def fetch_record(
        self,
        stream_name: str,
        record_id: str,
        public_config: JsonDict,
        credentials: JsonDict,
        *,
        tenant_id: str = "",
        connection_id: str = "",
    ) -> RecordEnvelopeDTO | None:
        return None


class _InMemoryStitchShardGateway(StitchShardGatewayPort):
    def __init__(
        self,
        wf_uow: InMemoryWorkflowUnitOfWork,
        dispatcher: DispatchCanonicalEventToStitchesUseCase,
    ) -> None:
        self._wf_uow = wf_uow
        self._dispatcher = dispatcher

    async def dispatch_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
        event_id: str,
        payload: JsonDict,
        trace_id: str,
        correlation_id: str | None = None,
        target_stitch_id: str | None = None,
    ) -> Result[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]], IpError]:
        res = await self._dispatcher.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=tenant_id,
                canonical_event_type=canonical_event_type,
                event_id=event_id,
                payload=payload,
                trace_id=trace_id,
                correlation_id=correlation_id,
                target_stitch_id=target_stitch_id,
            )
        )
        if res.is_err:
            err = res.unwrap_err()
            return Result.err(
                IpError(
                    code=IpErrorCode.INTERNAL_ERROR,
                    message=err.message,
                )
            )
        dto = res.unwrap()
        return Result.ok(
            (
                dto.started_run_ids,
                dto.deduplicated_run_ids,
                dto.signalled_step_ids,
            )
        )

    async def get_run(
        self,
        *,
        tenant_id: str,
        run_id: str,
    ) -> Result[WorkflowRun, IpError]:
        run_res = await self._wf_uow.runs.get_by_id(tenant_id, run_id)
        if run_res.is_err:
            return Result.err(StitchRunNotFoundError.for_id(run_id))
        return Result.ok(run_res.unwrap())

    async def list_runs(
        self,
        *,
        tenant_id: str,
        workflow_id: str | None = None,
        stitch_id: str | None = None,
        status: RunStatus | None = None,
        trace_id: str | None = None,
        limit: int = 50,
    ) -> Result[tuple[WorkflowRun, ...], IpError]:
        _ = stitch_id
        runs = await self._wf_uow.runs.list_recent(
            tenant_id,
            workflow_id=workflow_id,
            status=status,
            trace_id=trace_id,
            limit=limit,
        )
        return Result.ok(tuple(runs))


@pytest.mark.asyncio
async def test_sync_run_control_plane_lifecycle_resumes_pending_run() -> None:
    cp_uow = _InMemoryControlPlaneUoW()
    dp_uow = _InMemoryDataPlaneUoW()
    dp_provider = _InMemoryDataPlaneUoWProvider(dp_uow)
    conn = Connection(
        id="conn_sync_01",
        tenant_id="ten_01",
        app_id="acme_source",
        name="Acme Pull Connection",
        auth_type=AuthType.API_KEY,
        connection_fingerprint="fp_sync_01",
        status=ConnectionStatus.ACTIVE,
    )
    await cp_uow.connections.save(conn)

    trigger_uc = TriggerSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    unsub_trigger_res = await trigger_uc.execute(
        TriggerSyncRunCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="records_alpha",
            correlation_id="corr_sync_01",
        )
    )
    assert unsub_trigger_res.is_err
    assert unsub_trigger_res.unwrap_err().code == IpErrorCode.CONNECTION_ENTITY_NOT_FOUND

    add_entity_uc = AddConnectionEntityUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    alpha_add_res = await add_entity_uc.execute(
        AddConnectionEntityCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="records_alpha",
            sync_mode=SyncMode.INCREMENTAL,
            schedule=EntitySyncSchedule.MANUAL,
            primary_key=("id",),
            fields=(ConnectionEntityFieldDTO(name="id", data_type="string", nullable=False),),
            cursor_field="timestamp",
        )
    )
    assert alpha_add_res.is_ok

    trigger_res = await trigger_uc.execute(
        TriggerSyncRunCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="records_alpha",
            correlation_id="corr_sync_01",
        )
    )
    assert trigger_res.is_ok
    queued_dto = trigger_res.unwrap()
    assert queued_dto.status == SyncRunStatus.PENDING.value
    assert queued_dto.kind == SyncRunKind.INITIAL.value
    assert queued_dto.generation_id == 1

    conflict_res = await trigger_uc.execute(
        TriggerSyncRunCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="records_alpha",
        )
    )
    assert conflict_res.is_err
    assert conflict_res.unwrap_err().code == IpErrorCode.ACTIVE_SYNC_RUN_EXISTS

    connector = _InMemoryPagingConnector([[{"id": "rec_01", "timestamp": "2026-10-27T11:00:00Z"}]])
    run_sync_uc = RunSyncUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
        tiered_storage=_InMemoryTieredStorage(),
        cipher=_InMemoryCipher(),
        connectors={"acme_source": connector},
    )
    exec_res = await run_sync_uc.execute(
        RunSyncCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="records_alpha",
            trace_id=queued_dto.trace_id,
        )
    )
    assert exec_res.run_id == queued_dto.run_id
    assert exec_res.status == SyncRunStatus.SUCCEEDED.value
    assert exec_res.records_synced == 1

    list_runs_uc = ListSyncRunsUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    runs_res = await list_runs_uc.execute(
        ListSyncRunsQuery(tenant_id="ten_01", connection_id="conn_sync_01")
    )
    assert runs_res.is_ok
    assert len(runs_res.unwrap()) == 1

    get_run_uc = GetSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    get_run_res = await get_run_uc.execute(
        GetSyncRunQuery(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            run_id=queued_dto.run_id,
        )
    )
    assert get_run_res.is_ok
    assert get_run_res.unwrap().status == SyncRunStatus.SUCCEEDED.value

    missing_run_res = await get_run_uc.execute(
        GetSyncRunQuery(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            run_id="ip_sync_missing",
        )
    )
    assert missing_run_res.is_err
    assert missing_run_res.unwrap_err().code == IpErrorCode.SYNC_RUN_NOT_FOUND

    list_entities_uc = ListConnectionEntitiesUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    entities_res = await list_entities_uc.execute(
        ListConnectionEntitiesQuery(tenant_id="ten_01", connection_id="conn_sync_01")
    )
    assert entities_res.is_ok
    assert len(entities_res.unwrap()) == 1
    assert entities_res.unwrap()[0].cursor_value == "2026-10-27T11:00:00Z"

    added_res = await add_entity_uc.execute(
        AddConnectionEntityCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="orders",
            sync_mode=SyncMode.INCREMENTAL,
            schedule=EntitySyncSchedule.HOURLY,
            primary_key=("order_id",),
            fields=(ConnectionEntityFieldDTO(name="order_id", data_type="string", nullable=False),),
            cursor_field="updated_at",
        )
    )
    assert added_res.is_ok
    assert added_res.unwrap().schedule == EntitySyncSchedule.HOURLY
    saved_orders = await cp_uow.entities.get_by_stream(
        tenant_id="ten_01",
        connection_id="conn_sync_01",
        stream_name="orders",
    )
    assert saved_orders is not None
    assert any(isinstance(ev, ConnectionEntitySubscribedEvent) for ev in saved_orders.domain_events)

    update_entity_uc = UpdateConnectionEntityUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    upd_res = await update_entity_uc.execute(
        UpdateConnectionEntityCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="orders",
            schedule=EntitySyncSchedule.DAILY,
            sync_from=EntitySyncFrom.LAST_7D,
            is_enabled=False,
        )
    )
    assert upd_res.is_ok
    assert upd_res.unwrap().schedule == EntitySyncSchedule.DAILY
    assert upd_res.unwrap().sync_from == EntitySyncFrom.LAST_7D
    assert upd_res.unwrap().is_enabled is False

    disabled_trigger_res = await trigger_uc.execute(
        TriggerSyncRunCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="orders",
        )
    )
    assert disabled_trigger_res.is_err
    assert disabled_trigger_res.unwrap_err().code == IpErrorCode.CONNECTION_ENTITY_DISABLED

    reset_uc = ResetConnectionEntityCheckpointUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    reset_res = await reset_uc.execute(
        ResetConnectionEntityCheckpointCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="records_alpha",
        )
    )
    assert reset_res.is_ok
    assert reset_res.unwrap().cursor_value is None

    remove_entity_uc = RemoveConnectionEntityUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    rem_res = await remove_entity_uc.execute(
        RemoveConnectionEntityCommand(
            tenant_id="ten_01",
            connection_id="conn_sync_01",
            stream_name="orders",
        )
    )
    assert rem_res.is_ok
    remaining = await list_entities_uc.execute(
        ListConnectionEntitiesQuery(tenant_id="ten_01", connection_id="conn_sync_01")
    )
    assert remaining.is_ok
    assert len(remaining.unwrap()) == 1


class _SyntheticBlueprintRegistry(BlueprintRegistryPort):
    def __init__(self, manifests: Sequence[BlueprintManifest]) -> None:
        self._by_id = {m.id: m for m in manifests}

    def list_public(self) -> tuple[BlueprintManifest, ...]:
        return tuple(m for m in self._by_id.values() if m.visibility is BlueprintVisibility.PUBLIC)

    def get_public(self, blueprint_id: str) -> BlueprintManifest | None:
        m = self._by_id.get(blueprint_id)
        return m if m is not None and m.visibility is BlueprintVisibility.PUBLIC else None

    def get_any(self, blueprint_id: str) -> BlueprintManifest | None:
        return self._by_id.get(blueprint_id)


@pytest.mark.asyncio
async def test_stitch_control_plane_use_cases() -> None:
    wf_reg = _create_synthetic_workflow_registry()
    bp_reg = _SyntheticBlueprintRegistry(
        (
            BlueprintManifest(
                id="workflow.reconcile_alpha_stitch",
                name="Reconcile Alpha",
                description="Synthetic correlation blueprint",
                visibility=BlueprintVisibility.PUBLIC,
                trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
                event_routes=(
                    BlueprintEventRoute(
                        canonical_event_type="canonical.record_beta.v1",
                        target_handler_id="workflow.reconcile_alpha_stitch",
                    ),
                ),
            ),
            BlueprintManifest(
                id="workflow.sync_alpha_to_sink_stitch",
                name="Sync Alpha to Sink",
                description="Synthetic sync blueprint",
                visibility=BlueprintVisibility.PUBLIC,
                trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
                event_routes=(
                    BlueprintEventRoute(
                        canonical_event_type="canonical.custom_alpha.normalized",
                        target_handler_id="workflow.sync_alpha_to_sink_stitch",
                    ),
                ),
            ),
        )
    )

    tenant_id = f"ten_{os.urandom(12).hex()}"
    missing_run_id = f"wfr_{os.urandom(12).hex()}"

    list_bps_uc = ListBlueprintsUseCase(blueprint_registry=bp_reg)
    bps = list_bps_uc.execute(ListBlueprintsQuery(tenant_id=tenant_id))
    assert len(bps) == 2

    get_bp_uc = GetBlueprintUseCase(blueprint_registry=bp_reg)
    bp_res = get_bp_uc.execute(
        GetBlueprintQuery(tenant_id=tenant_id, blueprint_id="workflow.reconcile_alpha_stitch")
    )
    assert bp_res.is_ok
    assert bp_res.unwrap().id == "workflow.reconcile_alpha_stitch"

    missing_bp_res = get_bp_uc.execute(
        GetBlueprintQuery(tenant_id=tenant_id, blueprint_id="unknown.blueprint")
    )
    assert missing_bp_res.is_err
    assert missing_bp_res.unwrap_err().code == IpErrorCode.BLUEPRINT_NOT_FOUND

    cp_uow = _InMemoryControlPlaneUoW()
    list_stitches_uc = ListStitchesUseCase(uow=cp_uow)
    stitches = await list_stitches_uc.execute(ListStitchesQuery(tenant_id=tenant_id))
    assert len(stitches) == 0

    reg_stitch_uc = RegisterStitchUseCase(uow=cp_uow, blueprint_registry=bp_reg)
    reg_res = await reg_stitch_uc.execute(
        RegisterStitchCommand(
            tenant_id=tenant_id,
            blueprint_id="workflow.sync_alpha_to_sink_stitch",
            name="Alpha to Sink Wire Stitch",
            description="Syncs alpha canonical entities to sink",
            status=StitchStatus.ACTIVE,
        )
    )
    assert reg_res.is_ok
    created_dto = reg_res.unwrap()
    assert created_dto.id.startswith("ip_stch_")
    assert created_dto.name == "Alpha to Sink Wire Stitch"
    assert created_dto.canonical_event_type == "canonical.custom_alpha.normalized"

    bad_reg_res = await reg_stitch_uc.execute(
        RegisterStitchCommand(
            tenant_id=tenant_id,
            blueprint_id="nonexistent.workflow",
        )
    )
    assert bad_reg_res.is_err
    assert bad_reg_res.unwrap_err().code == IpErrorCode.BLUEPRINT_NOT_FOUND

    stitch_cat = InMemoryStitchCatalogRegistry()
    saved_stitch = await cp_uow.stitches.get_by_id(tenant_id=tenant_id, stitch_id=created_dto.id)
    assert saved_stitch is not None
    stitch_cat.register_stitch(saved_stitch)

    wf_uow = InMemoryWorkflowUnitOfWork()
    scheduler = WorkflowStepSchedulerService()
    start_run = StartRunUseCase(
        uow_factory=lambda: wf_uow,
        definition_registry=wf_reg,
        step_scheduler=scheduler,
    )
    dispatcher = DispatchCanonicalEventToStitchesUseCase(
        stitch_catalog=stitch_cat,
        orchestrator=DurableWorkflowOrchestratorAdapter(
            start_run_use_case=start_run,
        ),
    )
    shard_gw = _InMemoryStitchShardGateway(wf_uow, dispatcher)

    trigger_stitch_uc = TriggerStitchEventUseCase(shard_gateway=shard_gw, uow=cp_uow)
    disp_res = await trigger_stitch_uc.execute(
        TriggerStitchEventCommand(
            tenant_id=tenant_id,
            stitch_id=created_dto.id,
            payload={
                "source_id": "REC-777",
                "external_id": "REC-777",
                "amount": 88.2,
            },
            correlation_id="REC-777",
        )
    )
    assert disp_res.is_ok
    started_run_ids = disp_res.unwrap().started_run_ids
    assert len(started_run_ids) == 1
    run_id = started_run_ids[0]

    get_stitch_run_uc = GetStitchRunUseCase(shard_gateway=shard_gw)
    run_res = await get_stitch_run_uc.execute(GetStitchRunQuery(tenant_id=tenant_id, run_id=run_id))
    assert run_res.is_ok
    run_dto = run_res.unwrap()
    assert run_dto.run_id == run_id
    assert run_dto.workflow_id == "workflow.sync_alpha_to_sink_stitch"
    assert len(run_dto.steps) == 2

    missing_stitch_run = await get_stitch_run_uc.execute(
        GetStitchRunQuery(tenant_id=tenant_id, run_id=missing_run_id)
    )
    assert missing_stitch_run.is_err
    assert missing_stitch_run.unwrap_err().code == IpErrorCode.STITCH_RUN_NOT_FOUND

    list_runs_uc = ListStitchRunsUseCase(shard_gateway=shard_gw)
    listed_runs_res = await list_runs_uc.execute(
        ListStitchRunsQuery(
            tenant_id=tenant_id,
            workflow_id="workflow.sync_alpha_to_sink_stitch",
            status=RunStatus(run_dto.status),
            limit=20,
        )
    )
    assert listed_runs_res.is_ok
    listed_runs = listed_runs_res.unwrap()
    assert len(listed_runs) == 1
    assert listed_runs[0].run_id == run_id


class _EmptySessionDbRouter(DatabaseRouterPort):
    async def get_global_session(self) -> AsyncGenerator[GlobalSession, None]:
        for _ in ():
            yield _

    async def get_tenant_session(
        self, tenant_id: str, shard_key: str, shard_url: str
    ) -> AsyncGenerator[TenantSession, None]:
        _ = (tenant_id, shard_key, shard_url)
        for _ in ():
            yield _

    async def get_shard_session(
        self, shard_key: str, shard_url: str
    ) -> AsyncGenerator[TenantSession, None]:
        _ = (shard_key, shard_url)
        for _ in ():
            yield _

    async def get_all_shards(self, app_slug: str | None = None) -> list[tuple[str, str]]:
        _ = app_slug
        return []

    async def close_all(self) -> None:
        return None


class _StaticDpUowProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(self, *, missing_tenant_id: str) -> None:
        self._missing_tenant_id = missing_tenant_id

    async def resolve_shard_info(
        self, target_tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        if target_tenant_id == self._missing_tenant_id:
            return Result.err(TenantShardNotFoundError.for_tenant(target_tenant_id))
        return Result.ok(("shard-01", "in-memory://shard-01"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self,
        target_tenant_id: str,
        shard_id: str,
        shard_dsn: str,
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (target_tenant_id, shard_id, shard_dsn)
        raise AssertionError("get_data_plane_uow should not be invoked by list_runs")
        yield  # unreachable generator marker


@pytest.mark.asyncio
async def test_stitch_dispatcher_adapter_list_runs_returns_shard_not_found_errors() -> None:
    wf_reg = _create_synthetic_workflow_registry()
    stitch_cat = _create_synthetic_stitch_catalog()
    wf_uow = InMemoryWorkflowUnitOfWork()
    tenant_id = f"ten_{os.urandom(12).hex()}"
    missing_tenant_id = f"ten_{os.urandom(12).hex()}"

    empty_session_adapter = IpStitchCanonicalDispatcherAdapter(
        db_router=_EmptySessionDbRouter(),
        dp_uow_provider=_StaticDpUowProvider(missing_tenant_id=missing_tenant_id),
        stitch_catalog=stitch_cat,
        definition_registry=wf_reg,
        workflow_uow_factory=lambda _session: wf_uow,
    )

    missing_shard_res = await empty_session_adapter.list_runs(tenant_id=missing_tenant_id)
    assert missing_shard_res.is_err
    assert missing_shard_res.unwrap_err().code == IpErrorCode.TENANT_SHARD_NOT_FOUND

    empty_session_res = await empty_session_adapter.list_runs(
        tenant_id=tenant_id,
        status=RunStatus.RUNNING,
    )
    assert empty_session_res.is_err
    assert empty_session_res.unwrap_err().code == IpErrorCode.TENANT_SHARD_NOT_FOUND
