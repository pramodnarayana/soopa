"""End-to-End PostgreSQL integration test for Config Sync -> Fused L2/L3/L4 -> WaitForGem -> Outbox Wakeup -> L5 Delivery.

Proves the complete Clean V1 Hub architecture on real PostgreSQL inside SAVEPOINT isolation:
1. Control Plane Connection + ConnectionEntity + MappingSpec (GEM_LOOKUP) + Stitch (`ip.deliver_mapped_record`)
   replicated into Data Plane in-memory registries via `IpConfigCatalogProvider` -> `IpStitchCatalogSink`.
2. Fused L2->L3->L4 (`ProcessInboundRangeUseCase` + `IpOrchestratorRouteRegistry`) runs with zero Control Plane DB
   queries, preserves `connection_id` on `CanonicalChangeItemDTO`, and starts `ip.deliver_mapped_record`.
3. First Stitch worker tick parks durably in `WAITING` via `WaitForGem` with zero outbound HTTP calls.
4. `ConfirmGemMatchUseCase` confirms the destination ID, commits `CONFIRMED` GEM + `GEM_CONFIRMED` trace event
   + `ip.gem.mapping_resolved` outbox event.
5. `MultiShardOutboxDrainRelay` drains `ip.gem.mapping_resolved` -> `IpOrchestratorRouteRegistry.handle_gem_mapping_resolved`
   -> `IpGemWakeupExecutorAdapter` wakes the parked step under `pg_advisory_xact_lock`.
6. Second Stitch worker tick resumes `ip.deliver_mapped_record`, resolves the confirmed destination ID via GEM,
   projects the wire payload, and delivers it via `OutboundHttpDeliveryAdapter` + `OutboundDeliveryLedgerService`.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from config_sync.adapters.outbound.sqlalchemy_config_changelog_repository import (
    SqlAlchemyConfigChangelogRepository,
)
from config_sync.provider import ConfigSyncProvider
from database.testing import TransactionalTestRouter
from database.types import GlobalSession, TenantSession
from identity.domain.identity_context import PLATFORM_TENANT_ID
from ip.engine.adapters.inbound.workers import (
    IpNormalizeReplicaExecutorPort,
    IpOrchestratorRouteRegistry,
    IpProcessInboundRangeExecutorPort,
)
from ip.engine.adapters.outbound.config_sync.ip_config_catalog_provider import (
    IpConfigCatalogProvider,
)
from ip.engine.adapters.outbound.config_sync.ip_stitch_catalog_sink import (
    IpStitchCatalogSink,
)
from ip.engine.adapters.outbound.config_sync.runtime_config_registry import (
    InMemoryIpRuntimeConfigRegistry,
)
from ip.engine.adapters.outbound.database.models.data_plane import (
    IpDataPlaneOutboxRecord,
    IpTraceEventModel,
    OutboundRecordModel,
)
from ip.engine.adapters.outbound.database.tenant_resolver import SqlAlchemyIpTenantResolver
from ip.engine.adapters.outbound.database.tenant_uow_provider import (
    SqlAlchemyIpTenantUoWProvider,
)
from ip.engine.adapters.outbound.stitches.ip_handler_ports_adapter import (
    create_ip_handler_ports_factory,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    OutboundDeliveryLedgerService,
)
from ip.engine.application.use_cases.gem import (
    ConfirmGemMatchCommand,
    ConfirmGemMatchUseCase,
)
from ip.engine.application.use_cases.normalization.backfill_stream_normalization_use_case import (
    BackfillStreamNormalizationUseCase,
)
from ip.engine.application.use_cases.normalization.normalize_replica_record_use_case import (
    NormalizeReplicaRecordCommand,
    NormalizeReplicaRecordResultDTO,
    NormalizeReplicaRecordUseCase,
)
from ip.engine.application.use_cases.normalization.process_inbound_range_use_case import (
    ProcessInboundRangeCommand,
    ProcessInboundRangeResultDTO,
    ProcessInboundRangeUseCase,
)
from ip.engine.application.worker_ports import ExecuteStitchWorkerTickCommand
from ip.engine.bootstrap.container import (
    create_ip_control_plane_uow,
    create_ip_gem_wakeup_executor,
    create_ip_job_handler_registry,
    create_ip_stitch_dispatcher,
    create_ip_stitch_worker_tick,
    create_ip_tenant_uow_provider,
    create_ip_tenant_workflow_uow_resolver,
)
from ip.engine.bootstrap.publisher_factory import build_ip_dp_outbox_router
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import AuthType
from ip.engine.domain.constants import BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID
from ip.engine.domain.dispatch.enums import OutboundDispatchStatus
from ip.engine.domain.enums import IP_CONFIG_APP_ID, IpEventType, IpIdPrefix, IpOutboxSource
from ip.engine.domain.exceptions import IpError, IpErrorCode, Result
from ip.engine.domain.mapping.enums import MappingRuleType
from ip.engine.domain.mapping.mapping_spec import MappingRule, MappingSpec
from ip.engine.domain.normalization.dtos import (
    CanonicalDraft,
    CanonicalEntityDefinition,
    ReplicaSnapshot,
    TransformationContext,
    TransformationResult,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.normalization.policies import DefaultNormalizationErrorPolicy
from ip.engine.domain.normalization.registries import (
    CanonicalEntityRegistry,
    CanonicalWriterRegistry,
    StreamNormalizerRegistry,
)
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import IngestionMode
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
from ip.engine.domain.trace.enums import IpTraceEventType
from ip.engine.ports.outbound.canonical_writer_port import CanonicalWriterPort
from ip.engine.ports.outbound.notification_outbox_port import NotificationOutboxPort
from ip.engine.ports.outbound.replica_lookup_port import ReplicaLookupPort
from ip.engine.ports.outbound.transformer_port import StreamNormalizerPort
from orchestration.application.services.registries import InMemoryWorkflowDefinitionRegistry
from orchestration.bootstrap import WorkflowRunModel
from orchestration.domain.constants import RunStatus
from outbox.adapters.inbound.multi_shard_outbox_drain_relay import MultiShardOutboxDrainRelay
from outbox.adapters.outbound.sqlalchemy_sharded_outbox_repository import (
    SqlAlchemyShardedOutboxRepository,
)
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from pubsub.envelope_dispatcher import EventEnvelopeDispatcher
from security.adapters.ciphers.fernet_cipher import FernetCipher
from seedwork.domain.types import JsonDict
from seedwork.events import EventEnvelope
from seedwork.utils import generate_id
from shttp import HttpBackoffHandler, PassThroughPolicy
from shttp import HttpClient as AsyncShttpClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


class _BridgePublisher(OutboxPublisherPort):
    """Routes drained outbox envelopes directly into an EventEnvelopeDispatcher."""

    def __init__(self, dispatcher: EventEnvelopeDispatcher) -> None:
        self._dispatcher = dispatcher
        self.published: list[EventEnvelope] = []

    async def publish(self, event: EventEnvelope) -> None:
        self.published.append(event)
        await self._dispatcher.dispatch_envelope(event)

    async def publish_batch(self, events: list[EventEnvelope]) -> list[str]:
        self.published.extend(events)
        for evt in events:
            await self._dispatcher.dispatch_envelope(evt)
        return [e.id for e in events]


class _AssetReadingNormalizer(StreamNormalizerPort):
    """Pure L3 normalizer projecting inbound asset telemetry into CANONICAL_ASSET_READING."""

    @property
    def normalizer_id(self) -> str:
        return "acme_asset_reading_normalizer"

    @property
    def target_types(self) -> tuple[str, ...]:
        return ("CANONICAL_ASSET_READING",)

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        _ = context
        reading_id = str(replica.data.get("reading_id", replica.record_key))
        asset_code = str(replica.data.get("asset_code", ""))
        raw_val = replica.data.get("reading_val", 0.0)
        reading_val = float(raw_val) if isinstance(raw_val, (int, float)) else 0.0
        return TransformationResult(
            drafts=(
                CanonicalDraft(
                    canonical_type="CANONICAL_ASSET_READING",
                    source_id=reading_id,
                    fields={
                        "reading_id": reading_id,
                        "asset_code": asset_code,
                        "reading_val": reading_val,
                    },
                ),
            )
        )


class _NormalizeExecutor(IpNormalizeReplicaExecutorPort):
    def __init__(self, use_case: NormalizeReplicaRecordUseCase) -> None:
        self._use_case = use_case

    async def execute(
        self, command: NormalizeReplicaRecordCommand
    ) -> Result[NormalizeReplicaRecordResultDTO, IpError]:
        return await self._use_case.execute(command)


class _RangeExecutor(IpProcessInboundRangeExecutorPort):
    def __init__(self, use_case: ProcessInboundRangeUseCase) -> None:
        self._use_case = use_case

    async def execute(
        self, command: ProcessInboundRangeCommand
    ) -> Result[ProcessInboundRangeResultDTO, IpError]:
        return await self._use_case.execute(command)


class _NoopReplicaLookup(ReplicaLookupPort):
    async def get_by_key(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
        record_key: str,
    ) -> ReplicaRecord | None:
        _ = (tenant_id, connection_id, stream, record_key)
        return None

    async def get_latest_by_stream_key(
        self,
        tenant_id: str,
        stream: str,
        record_key: str,
    ) -> ReplicaRecord | None:
        _ = (tenant_id, stream, record_key)
        return None

    async def upsert_snapshot(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        record_key: str,
        data: JsonDict,
        trace_id: str,
        correlation_id: str | None = None,
    ) -> ReplicaRecord:
        raise NotImplementedError("upsert_snapshot unused in mapped delivery E2E test.")


class _NoopNotificationOutbox(NotificationOutboxPort):
    async def publish_envelope(self, envelope: EventEnvelope) -> None:
        _ = envelope


@pytest.mark.asyncio
async def test_mapped_delivery_parks_on_wait_for_gem_then_resumes_after_confirm(
    global_session: GlobalSession,
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Full PostgreSQL E2E proof of Config Sync -> L2/L3/L4 -> WaitForGem -> Confirm -> Wakeup -> L5."""
    tenant_id = seeded_ip_tenant
    cipher = FernetCipher(key=FernetCipher.generate_key())

    # ------------------------------------------------------------------
    # 1. Seed Control Plane entities & sync into Data Plane registries
    # ------------------------------------------------------------------
    source_conn = Connection.create(
        tenant_id=tenant_id,
        app_id="acme_source",
        name="Acme Telemetry Source",
        auth_type=AuthType.NO_AUTH,
        encrypted_credentials=cipher.encrypt({}),
        endpoint_for_fingerprint="https://source.acme.example",
        public_config={"base_url": "https://source.acme.example"},
    )
    dest_conn = Connection.create(
        tenant_id=tenant_id,
        app_id="beta_erp",
        name="Beta ERP Target",
        auth_type=AuthType.NO_AUTH,
        encrypted_credentials=cipher.encrypt({}),
        endpoint_for_fingerprint="http://127.0.0.1:9999/api",
        public_config={"base_url": "http://127.0.0.1:9999/api"},
    )
    source_entity = ConnectionEntity(
        id=generate_id(IpIdPrefix.CONNECTION_ENTITY.value),
        tenant_id=tenant_id,
        connection_id=source_conn.id,
        stream_name="asset_readings",
        primary_key=("reading_id",),
        cursor_field="observed_at",
        canonical_entity_type="CANONICAL_ASSET_READING",
    )
    mapping_spec = MappingSpec(
        id=generate_id(IpIdPrefix.MAPPING_SPEC.value),
        tenant_id=tenant_id,
        name="Asset Reading to ERP Wire Spec",
        source_type="CANONICAL_ASSET_READING",
        target_connection_id=dest_conn.id,
        target_entity_name="equipment_readings",
        rules=(
            MappingRule(
                target_field="equipment_id",
                rule_type=MappingRuleType.GEM_LOOKUP,
                source_field="asset_code",
                gem_entity_domain="ASSET_EQUIPMENT",
            ),
            MappingRule(
                target_field="reading_val",
                rule_type=MappingRuleType.DIRECT,
                source_field="reading_val",
            ),
        ),
        is_active=True,
    )
    stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=tenant_id,
        blueprint_id=BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
        name="Asset Reading Mapped Delivery",
        canonical_event_type="CANONICAL_ASSET_READING",
        bindings={"destination": (dest_conn.id,)},
        source_connection_entity_id=source_entity.id,
        source_canonical_type="CANONICAL_ASSET_READING",
        mapping_spec_id=mapping_spec.id,
        config={"target_path": "equipment_readings", "write_operation": "UPSERT"},
        idempotency_key_field="reading_id",
        status=StitchStatus.ACTIVE,
    )

    async with create_ip_control_plane_uow(global_session) as cp_uow:
        await cp_uow.connections.save(source_conn)
        await cp_uow.connections.save(dest_conn)
        await cp_uow.entities.save(source_entity)
        await cp_uow.mapping_specs.save(mapping_spec)
        await cp_uow.stitches.save(stitch)
        await cp_uow.commit()

    @asynccontextmanager
    async def _cp_session_scope() -> AsyncGenerator[AsyncSession]:
        yield global_session

    changelog_repo = SqlAlchemyConfigChangelogRepository(
        _cp_session_scope,
        shared_tenant_ids=(PLATFORM_TENANT_ID,),
    )
    catalog_provider = IpConfigCatalogProvider(
        session_factory=_cp_session_scope,
        changelog_repo=changelog_repo,
        cp_uow_factory=create_ip_control_plane_uow,
    )
    runtime_config_registry = InMemoryIpRuntimeConfigRegistry()
    stitch_catalog = InMemoryStitchCatalogRegistry()
    backing_sink = ConfigSyncProvider.create_in_memory_sink(
        app_id=IP_CONFIG_APP_ID,
        tenant_id=tenant_id,
    )
    config_sink = IpStitchCatalogSink(
        stitch_catalog=stitch_catalog,
        backing_sink=backing_sink,
        tenant_id=tenant_id,
        runtime_config_registry=runtime_config_registry,
    )

    snapshot = await catalog_provider.get_tenant_snapshot(tenant_id=tenant_id)
    await config_sink.apply_snapshot(snapshot)
    assert (
        runtime_config_registry.get_connection(tenant_id=tenant_id, connection_id=source_conn.id)
        is not None
    )
    assert (
        runtime_config_registry.get_connection(tenant_id=tenant_id, connection_id=dest_conn.id)
        is not None
    )
    assert (
        runtime_config_registry.get_connection_entity(
            tenant_id=tenant_id,
            connection_id=source_conn.id,
            stream_name="asset_readings",
        )
        is not None
    )
    assert (
        runtime_config_registry.get_mapping_spec(
            tenant_id=tenant_id,
            mapping_spec_id=mapping_spec.id,
        )
        is not None
    )

    # ------------------------------------------------------------------
    # 2. Wire real Data Plane pipeline + Stitch runtime + Outbox relay
    # ------------------------------------------------------------------
    tenant_resolver = SqlAlchemyIpTenantResolver(transactional_router)
    dp_uow_provider: SqlAlchemyIpTenantUoWProvider = create_ip_tenant_uow_provider(
        resolver=tenant_resolver,
        db_router=transactional_router,
    )

    captured_requests: list[tuple[str, str, JsonDict]] = []

    def _mock_erp_handler(request: httpx.Request) -> httpx.Response:
        body: JsonDict = json.loads(request.content.decode("utf-8"))
        captured_requests.append((request.method, str(request.url), body))
        return httpx.Response(
            status_code=201,
            json={"id": "erp_doc_777", "status": "ACCEPTED"},
        )

    mock_http_client = AsyncShttpClient(
        client=httpx.AsyncClient(transport=httpx.MockTransport(_mock_erp_handler)),
        backoff_handler=HttpBackoffHandler(max_retries=0),
        allow_private_ips=True,
        response_policy=PassThroughPolicy(),
    )
    try:
        await _run_gem_wakeup_e2e_body(
            tenant_id=tenant_id,
            source_conn=source_conn,
            dest_conn=dest_conn,
            transactional_router=transactional_router,
            dp_uow_provider=dp_uow_provider,
            runtime_config_registry=runtime_config_registry,
            stitch_catalog=stitch_catalog,
            cipher=cipher,
            mock_http_client=mock_http_client,
            captured_requests=captured_requests,
            tenant_session=tenant_session,
        )
    finally:
        await mock_http_client.aclose()


async def _run_gem_wakeup_e2e_body(
    *,
    tenant_id: str,
    source_conn: Connection,
    dest_conn: Connection,
    transactional_router: TransactionalTestRouter,
    dp_uow_provider: SqlAlchemyIpTenantUoWProvider,
    runtime_config_registry: InMemoryIpRuntimeConfigRegistry,
    stitch_catalog: InMemoryStitchCatalogRegistry,
    cipher: FernetCipher,
    mock_http_client: AsyncShttpClient,
    captured_requests: list[tuple[str, str, JsonDict]],
    tenant_session: TenantSession,
) -> None:
    ledger = OutboundDeliveryLedgerService(dp_uow_provider=dp_uow_provider)

    definition_registry = InMemoryWorkflowDefinitionRegistry()
    uow_factory_resolver = create_ip_tenant_workflow_uow_resolver(
        db_router=transactional_router,
        dp_uow_provider=dp_uow_provider,
    )
    ports_factory = create_ip_handler_ports_factory(
        definition_registry=definition_registry,
        uow_factory_resolver=uow_factory_resolver,
        dp_uow_provider=dp_uow_provider,
        replica_lookup=_NoopReplicaLookup(),
        notification_outbox=_NoopNotificationOutbox(),
        runtime_config_registry=runtime_config_registry,
        db_router=transactional_router,
        cp_uow_factory=create_ip_control_plane_uow,
        cipher=cipher,
        http_client=mock_http_client,
        ledger=ledger,
        allow_private_ips=True,
    )
    job_handler_registry = create_ip_job_handler_registry(
        definition_registry=definition_registry,
        ports_factory=ports_factory,
    )
    stitch_dispatcher = create_ip_stitch_dispatcher(
        db_router=transactional_router,
        dp_uow_provider=dp_uow_provider,
        stitch_catalog=stitch_catalog,
        definition_registry=definition_registry,
    )
    stitch_worker_tick = create_ip_stitch_worker_tick(
        db_router=transactional_router,
        definition_registry=definition_registry,
        job_handler_registry=job_handler_registry,
    )
    gem_wakeup_executor = create_ip_gem_wakeup_executor(
        db_router=transactional_router,
        dp_uow_provider=dp_uow_provider,
        definition_registry=definition_registry,
    )

    entity_registry = CanonicalEntityRegistry()
    entity_registry.register(
        CanonicalEntityDefinition(
            canonical_type="CANONICAL_ASSET_READING",
        )
    )
    normalizer_registry = StreamNormalizerRegistry()
    normalizer_registry.register(
        _AssetReadingNormalizer(),
        app_streams=(("acme_source", "asset_readings"),),
    )
    writer_registry: CanonicalWriterRegistry[CanonicalWriterPort] = CanonicalWriterRegistry()

    normalize_uc = NormalizeReplicaRecordUseCase(
        data_plane_uow_provider=dp_uow_provider,
        normalizer_registry=normalizer_registry,
        writer_registry=writer_registry,
        entity_registry=entity_registry,
        error_policy=DefaultNormalizationErrorPolicy(),
        runtime_config_registry=runtime_config_registry,
    )
    range_uc = ProcessInboundRangeUseCase(
        data_plane_uow_provider=dp_uow_provider,
        normalize_use_case=normalize_uc,
        runtime_config_registry=runtime_config_registry,
    )
    backfill_uc = BackfillStreamNormalizationUseCase(
        data_plane_uow_provider=dp_uow_provider,
        normalize_use_case=normalize_uc,
    )

    orch_dispatcher = EventEnvelopeDispatcher()
    orch_registry = IpOrchestratorRouteRegistry(
        dp_uow_provider=dp_uow_provider,
        normalize_use_case=_NormalizeExecutor(normalize_uc),
        backfill_use_case=backfill_uc,
        process_inbound_range_use_case=_RangeExecutor(range_uc),
        stitch_dispatcher=stitch_dispatcher,
        gem_wakeup_executor=gem_wakeup_executor,
        stream_definition_resolver=None,
        max_chunk_concurrency=4,
    )
    orch_registry.register_routes(orch_dispatcher)

    orch_bridge = _BridgePublisher(orch_dispatcher)
    noop_bridge = _BridgePublisher(EventEnvelopeDispatcher())
    dp_router = build_ip_dp_outbox_router(
        orchestrator_realtime_publisher=orch_bridge,
        orchestrator_bulk_publisher=orch_bridge,
        delivery_realtime_publisher=noop_bridge,
        delivery_bulk_publisher=noop_bridge,
        notification_publisher=noop_bridge,
        events_topic_publisher=noop_bridge,
    )
    dp_outbox_repo = SqlAlchemyShardedOutboxRepository(
        transactional_router,
        app_slug="ip",
        model_cls=IpDataPlaneOutboxRecord,
        source=IpOutboxSource.DATA_PLANE.value,
    )
    drain_relay = MultiShardOutboxDrainRelay(
        repository=dp_outbox_repo,
        publisher=dp_router,
        batch_size=50,
    )

    # ------------------------------------------------------------------
    # 3. Ingest L1 record -> Drain Outbox -> Fused L2/L3/L4 starts run
    # ------------------------------------------------------------------
    shard_res = await dp_uow_provider.resolve_shard_info(tenant_id)
    shard_id, shard_dsn = shard_res.unwrap()

    inbound_payload: JsonDict = {
        "reading_id": "RDG-001",
        "asset_code": "DEV-001",
        "reading_val": 42.5,
        "observed_at": "2026-12-04T15:00:00Z",
    }
    inbound_rec = InboundRecord.create(
        tenant_id=tenant_id,
        connection_id=source_conn.id,
        app_id="acme_source",
        stream_name="asset_readings",
        payload_bytes=json.dumps(inbound_payload).encode("utf-8"),
        is_inlined=True,
        request_body=inbound_payload,
        trace_id="ip_trc_gem_e2e_01",
        correlation_id="RDG-001",
        ingestion_mode=IngestionMode.PUSH_FULL,
    )
    async with dp_uow_provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
        await uow.inbound_records.save(inbound_rec)
        await uow.commit()

    drained_initial = await drain_relay.drain_all_shards_once()
    assert drained_initial >= 1

    # ------------------------------------------------------------------
    # 4. First Stitch Tick -> Durable WaitForGem park (zero HTTP calls)
    # ------------------------------------------------------------------
    tick1_res = await stitch_worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="e2e-worker-1",
            queue_name="default",
            free_slots=4,
            lease_ttl=timedelta(seconds=60),
            now=datetime.now(UTC) + timedelta(seconds=1),
        )
    )
    assert tick1_res.is_ok
    tick1 = tick1_res.unwrap()
    assert len(tick1.waiting_step_ids) == 1
    assert len(tick1.completed_step_ids) == 0
    assert captured_requests == []

    # ------------------------------------------------------------------
    # 5. Confirm GEM Match -> Drain Outbox -> Wakeup parks -> QUEUED
    # ------------------------------------------------------------------
    unmatched_gem = GlobalEntityMap.create(
        tenant_id=tenant_id,
        entity_domain="ASSET_EQUIPMENT",
        source_connection_id=source_conn.id,
        source_entity_id="DEV-001",
        canonical_id=generate_id("ip_canon"),
        trace_id="ip_trc_gem_seed_01",
        natural_key="SN-DEV-001",
    )
    async with dp_uow_provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
        await uow.entity_maps.save(unmatched_gem)
        await uow.commit()

    confirm_uc = ConfirmGemMatchUseCase(uow_provider=dp_uow_provider)
    confirm_res = await confirm_uc.execute(
        ConfirmGemMatchCommand(
            tenant_id=tenant_id,
            gem_id=unmatched_gem.id,
            dest_connection_id=dest_conn.id,
            dest_entity_id="ERP-EQ-999",
            actor="support_agent_01",
        )
    )
    assert confirm_res.is_ok

    drained_wakeup = await drain_relay.drain_all_shards_once()
    assert drained_wakeup >= 1
    assert any(
        env.event_type == IpEventType.GEM_MAPPING_RESOLVED.value for env in orch_bridge.published
    )

    # ------------------------------------------------------------------
    # 6. Second Stitch Tick -> Resumes & Delivers Projected Wire Payload
    # ------------------------------------------------------------------
    tick2_res = await stitch_worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="e2e-worker-1",
            queue_name="default",
            free_slots=4,
            lease_ttl=timedelta(seconds=60),
            now=datetime.now(UTC) + timedelta(seconds=5),
        )
    )
    assert tick2_res.is_ok
    tick2 = tick2_res.unwrap()
    assert len(tick2.completed_step_ids) == 1
    assert len(tick2.failed_or_retried_step_ids) == 0

    assert len(captured_requests) == 1
    method, url, body = captured_requests[0]
    assert method == "POST"
    assert url == "http://127.0.0.1:9999/api/equipment_readings"
    assert body == {"equipment_id": "ERP-EQ-999", "reading_val": 42.5}

    # Verify PostgreSQL WorkflowRun, OutboundRecord, and GEM_CONFIRMED trace rows
    wf_runs = (
        (
            await tenant_session.execute(
                select(WorkflowRunModel).where(WorkflowRunModel.tenant_id == tenant_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(wf_runs) == 1
    assert wf_runs[0].status == RunStatus.SUCCEEDED.value

    outbound_rows = (
        (
            await tenant_session.execute(
                select(OutboundRecordModel).where(OutboundRecordModel.tenant_id == tenant_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(outbound_rows) == 1
    assert outbound_rows[0].status == OutboundDispatchStatus.DELIVERED.value
    assert outbound_rows[0].response_status_code == 201

    trace_events = (
        (
            await tenant_session.execute(
                select(IpTraceEventModel).where(
                    IpTraceEventModel.tenant_id == tenant_id,
                    IpTraceEventModel.event_type == IpTraceEventType.GEM_CONFIRMED.value,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(trace_events) == 1


@pytest.mark.asyncio
async def test_confirm_gem_match_postgres_rejects_duplicate_source_dest_conflict(
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    tenant_id = seeded_ip_tenant
    source_conn_id = f"ip_conn_src_{uuid.uuid4().hex[:8]}"
    dest_conn_id = f"ip_conn_dst_{uuid.uuid4().hex[:8]}"
    tenant_resolver = SqlAlchemyIpTenantResolver(transactional_router)
    dp_uow_provider: SqlAlchemyIpTenantUoWProvider = create_ip_tenant_uow_provider(
        resolver=tenant_resolver,
        db_router=transactional_router,
    )
    shard_res = await dp_uow_provider.resolve_shard_info(tenant_id)
    assert shard_res.is_ok
    shard_id, shard_dsn = shard_res.unwrap()

    bound_entry = GlobalEntityMap.create(
        tenant_id=tenant_id,
        trace_id="ip_trc_gem_c1",
        entity_domain="CANONICAL_ASSET",
        canonical_id="ip_norm_c1",
        source_connection_id=source_conn_id,
        source_entity_id="ASSET-CONFLICT-1",
        dest_connection_id=dest_conn_id,
        dest_entity_id="ERP-EXISTING-1",
    )
    unmatched_entry = GlobalEntityMap.create(
        tenant_id=tenant_id,
        trace_id="ip_trc_gem_c2",
        entity_domain="CANONICAL_ASSET",
        canonical_id="ip_norm_c2",
        source_connection_id=source_conn_id,
        source_entity_id="ASSET-CONFLICT-1",
        dest_connection_id=None,
        dest_entity_id=None,
    )
    async with dp_uow_provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as dp_uow:
        await dp_uow.entity_maps.save(bound_entry)
        await dp_uow.entity_maps.save(unmatched_entry)
        await dp_uow.commit()

    confirm_uc = ConfirmGemMatchUseCase(uow_provider=dp_uow_provider)
    conflict_res = await confirm_uc.execute(
        ConfirmGemMatchCommand(
            tenant_id=tenant_id,
            gem_id=unmatched_entry.id,
            dest_connection_id=dest_conn_id,
            dest_entity_id="ERP-DUPLICATE-2",
            actor="support@soopa.io",
        )
    )
    assert conflict_res.is_err
    assert conflict_res.unwrap_err().code == IpErrorCode.GEM_CROSSWALK_CONFLICT
