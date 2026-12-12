"""Declarative IoC Container and Composition Root factories for the Integration Platform (IP) Engine."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager

from database.router import DatabaseRouterPort
from dependency_injector import containers, providers
from orchestration.application.services import (
    InMemoryHandlerRegistry,
    InMemoryWorkflowDefinitionRegistry,
)
from orchestration.bootstrap import WorkflowRunModel, create_workflow_uow
from orchestration.domain.handler import HandlerExecutionScope
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort
from orchestration.ports.outbound import WorkflowUnitOfWorkPort
from orchestration.ports.outbound.repository_ports import PayloadBlobStorePort
from outbox.adapters.inbound.multi_shard_outbox_drain_relay import MultiShardOutboxDrainRelay
from outbox.adapters.inbound.outbox_drain_relay import OutboxDrainRelay
from outbox.adapters.outbound.sqlalchemy_global_outbox_repository import (
    SqlAlchemyGlobalOutboxRepository,
)
from outbox.adapters.outbound.sqlalchemy_sharded_outbox_repository import (
    SqlAlchemyShardedOutboxRepository,
)
from outbox.application.outbox_processor_use_case import OutboxProcessorUseCase
from outbox.ports.outbox_cleanup_repository_port import OutboxCleanupRepositoryPort
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from outbox.ports.outbox_relay_port import OutboxRelayPort
from outbox.ports.outbox_repository_port import OutboxRepositoryPort
from outbox.ports.shard_outbox_drain_port import ShardOutboxDrainPort
from security.ports.cipher_port import CipherPort
from security.provider import SecurityProvider
from shttp import HttpRequestAuthenticator
from sqlalchemy.ext.asyncio import AsyncSession
from storage.ports.payload_storage_port import PayloadStoragePort
from strace.adapters import SqlAlchemyTraceRepository
from strace.adapters.retention_repository import SqlAlchemyShardedTraceRetentionRepository
from strace.ports.retention_repository_port import TraceRetentionRepositoryPort

from ip.engine.adapters.outbound.auth.oauth2_strategy import (
    OAuth2StrategyTokenRefresher,
)
from ip.engine.adapters.outbound.auth.resolver import AuthStrategyResolver
from ip.engine.adapters.outbound.auth.token_refresh_lock import (
    SqlAlchemyTokenRefreshLockAdapter,
)
from ip.engine.adapters.outbound.config_sync.runtime_config_registry import (
    InMemoryIpRuntimeConfigRegistry,
)
from ip.engine.adapters.outbound.connectors.catalog_registry import ConnectorCatalogRegistry
from ip.engine.adapters.outbound.connectors.confluent_kafka_client import (
    ConfluentKafkaProducerClientFactory,
)
from ip.engine.adapters.outbound.connectors.generic_http_connector import GenericHttpConnector
from ip.engine.adapters.outbound.connectors.kafka_connector import KafkaConnector
from ip.engine.adapters.outbound.connectors.redpanda_connector import RedpandaConnector
from ip.engine.adapters.outbound.connectors.sftp_connector import SftpConnector
from ip.engine.adapters.outbound.connectors.webhook_connector import WebhookConnector
from ip.engine.adapters.outbound.database.control_plane.connection_entity_repository import (
    SqlAlchemyConnectionEntityRepository,
)
from ip.engine.adapters.outbound.database.control_plane.connection_policy_repository import (
    SqlAlchemyConnectionPolicyRepository,
)
from ip.engine.adapters.outbound.database.control_plane.connection_repository import (
    SqlAlchemyConnectionRepository,
)
from ip.engine.adapters.outbound.database.control_plane.mapping_spec_repository import (
    SqlAlchemyMappingSpecRepository,
)
from ip.engine.adapters.outbound.database.control_plane.stitch_repository import (
    SqlAlchemyStitchRepository,
)
from ip.engine.adapters.outbound.database.control_plane.tenant_repository import (
    SessionScopedTenantRepository,
    SqlAlchemyTenantRepository,
)
from ip.engine.adapters.outbound.database.control_plane.uow import (
    SqlAlchemyIpControlPlaneUnitOfWork,
)
from ip.engine.adapters.outbound.database.control_plane.webhook_endpoint_repository import (
    SqlAlchemyWebhookEndpointRepository,
)
from ip.engine.adapters.outbound.database.data_plane.batch_manifest_repository import (
    SqlAlchemyBatchManifestRepository,
)
from ip.engine.adapters.outbound.database.data_plane.entity_map_repository import (
    SqlAlchemyGlobalEntityMapRepository,
)
from ip.engine.adapters.outbound.database.data_plane.inbound_record_repository import (
    SqlAlchemyInboundRecordRepository,
)
from ip.engine.adapters.outbound.database.data_plane.normalization_ledger_repository import (
    SqlAlchemyNormalizationLedgerRepository,
)
from ip.engine.adapters.outbound.database.data_plane.normalization_rejection_repository import (
    SqlAlchemyNormalizationRejectionRepository,
)
from ip.engine.adapters.outbound.database.data_plane.normalized_record_repository import (
    SqlAlchemyNormalizedRecordRepository,
)
from ip.engine.adapters.outbound.database.data_plane.outbound_record_repository import (
    SqlAlchemyOutboundRecordRepository,
)
from ip.engine.adapters.outbound.database.data_plane.pending_reference_repository import (
    SqlAlchemyPendingReferenceRepository,
)
from ip.engine.adapters.outbound.database.data_plane.quarantine_record_repository import (
    SqlAlchemyQuarantineRecordRepository,
)
from ip.engine.adapters.outbound.database.data_plane.replay_ledger_repository import (
    SqlAlchemyReplayLedgerRepository,
)
from ip.engine.adapters.outbound.database.data_plane.replica_record_repository import (
    SqlAlchemyReplicaRecordRepository,
)
from ip.engine.adapters.outbound.database.data_plane.replica_rejection_repository import (
    SqlAlchemyReplicaRejectionRepository,
)
from ip.engine.adapters.outbound.database.data_plane.stitch_routing_decision_repository import (
    SqlAlchemyStitchRoutingDecisionRepository,
)
from ip.engine.adapters.outbound.database.data_plane.stream_sync_state_repository import (
    SqlAlchemyStreamSyncStateRepository,
)
from ip.engine.adapters.outbound.database.data_plane.sync_run_repository import (
    SqlAlchemySyncRunRepository,
)
from ip.engine.adapters.outbound.database.data_plane.tenant_lookup_adapters import (
    TenantAwareNotificationOutboxAdapter,
    TenantAwareReplicaLookupAdapter,
)
from ip.engine.adapters.outbound.database.data_plane.trace_dashboard_query import (
    SqlAlchemyTraceDashboardQueryRepository,
    WorkflowRunColumns,
)
from ip.engine.adapters.outbound.database.data_plane.trace_specs import (
    IP_TRACE_EVENT_SPEC,
    build_ip_trace_stage_specs,
    stage_workflow_outbox_event,
)
from ip.engine.adapters.outbound.database.data_plane.uow import (
    SqlAlchemyIpDataPlaneUnitOfWork,
)
from ip.engine.adapters.outbound.database.models.control_plane import IpOutboxRecord
from ip.engine.adapters.outbound.database.models.data_plane import (
    IpDataPlaneOutboxRecord,
    IpProcessedEventModel,
    IpTraceEventModel,
)
from ip.engine.adapters.outbound.database.tenant_resolver import SqlAlchemyIpTenantResolver
from ip.engine.adapters.outbound.database.tenant_uow_provider import SqlAlchemyIpTenantUoWProvider
from ip.engine.adapters.outbound.inbound.ack import StandardInboundAck
from ip.engine.adapters.outbound.inbound.decoders import StandardInboundPayloadDecoder
from ip.engine.adapters.outbound.inbound.verifiers import NoOpVerifier
from ip.engine.adapters.outbound.intervals.interval_batch_normalizer import (
    VectorizedIntervalBatchNormalizerAdapter,
)
from ip.engine.adapters.outbound.intervals.interval_rollup_repository import (
    ColumnarIntervalRollupRepositoryAdapter,
)
from ip.engine.adapters.outbound.stitches.ip_handler_ports_adapter import (
    ManagedHandlerPortsFactory,
    create_ip_handler_ports_factory,
)
from ip.engine.adapters.outbound.stitches.ip_handler_registry import (
    HandlerPortsFactory,
    IpHandlerRegistry,
)
from ip.engine.adapters.outbound.stitches.mapped_delivery_handler import (
    register_engine_built_in_handlers,
)
from ip.engine.adapters.outbound.stitches.stitch_adapters import (
    IpGemWakeupExecutorAdapter,
    IpStitchCanonicalDispatcherAdapter,
    IpStitchWorkerTickAdapter,
    PerPhaseTenantWorkflowUow,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.adapters.outbound.storage.tiered_storage_adapter import (
    TieredStorageAdapter,
    create_ip_payload_storage,
)
from ip.engine.adapters.outbound.storage.workflow_payload_blob_store_adapter import (
    StoragePayloadBlobStoreAdapter,
)
from ip.engine.application.use_cases.connections.discover_catalog_use_case import (
    DiscoverCatalogUseCase,
)
from ip.engine.application.use_cases.connections.token_manager_service import (
    TokenManagerService,
)
from ip.engine.application.use_cases.delivery.deliver_outbound_record_use_case import (
    DeliverOutboundRecordCommand,
    DeliverOutboundRecordResponse,
    DeliverOutboundRecordUseCase,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    OutboundDeliveryLedgerService,
)
from ip.engine.application.use_cases.delivery.replay_deliver_stage import (
    DeliverStageReplayProcessor,
)
from ip.engine.application.use_cases.ingestion.fetch_record_use_case import (
    FetchRecordUseCase,
)
from ip.engine.application.use_cases.ingestion.replay_ingest_stage import (
    IngestStageReplayProcessor,
)
from ip.engine.application.use_cases.ingestion.run_sync_use_case import (
    RunSyncUseCase,
)
from ip.engine.application.use_cases.intervals.buffer_raw_interval_batch_use_case import (
    BufferRawIntervalBatchUseCase,
)
from ip.engine.application.use_cases.intervals.interval_rollup_use_cases import (
    GetBatchReconciliationSummaryUseCase,
    GetDailyCompletenessUseCase,
    GetDailyTouRollupsUseCase,
    RecordSettlementReceiptUseCase,
    TraceIntervalLineageUseCase,
)
from ip.engine.application.use_cases.intervals.process_interval_batch_use_case import (
    ProcessIntervalBatchUseCase,
)
from ip.engine.application.use_cases.normalization.backfill_stream_normalization_use_case import (
    BackfillStreamNormalizationUseCase,
)
from ip.engine.application.use_cases.normalization.normalize_replica_record_use_case import (
    NormalizeReplicaRecordUseCase,
)
from ip.engine.application.use_cases.normalization.process_inbound_range_use_case import (
    ProcessInboundRangeUseCase,
)
from ip.engine.application.use_cases.normalization.replay_normalize_stage import (
    NormalizeStageReplayProcessor,
)
from ip.engine.application.use_cases.replay.bulk_replay_stage_use_case import (
    BulkReplayStageUseCase,
)
from ip.engine.application.use_cases.replay.modify_and_replay_use_case import (
    ModifyAndReplayUseCase,
)
from ip.engine.application.use_cases.replay.replay_stage_use_case import (
    ReplayStageUseCase,
)
from ip.engine.application.use_cases.replay.stage_replay_processor import StageReplayProcessorPort
from ip.engine.application.use_cases.replication.replicate_records_use_case import (
    ReplicateRecordsUseCase,
)
from ip.engine.application.use_cases.replication.sweep_stale_replicas_use_case import (
    SweepStaleReplicasUseCase,
)
from ip.engine.application.use_cases.stitch.replay_stitch_stage import (
    StitchStageReplayProcessor,
)
from ip.engine.application.use_cases.trace.get_ip_trace_lineage_use_case import (
    GetIpTraceLineageUseCase,
)
from ip.engine.application.use_cases.trace.get_ip_trace_use_case import (
    GetIpTraceUseCase,
)
from ip.engine.application.worker_ports import (
    IpGemWakeupExecutorPort,
    IpOutboundDeliveryExecutorPort,
    IpStitchWorkerTickExecutorPort,
)
from ip.engine.bootstrap.publisher_factory import (
    create_ip_cp_outbox_publisher,
    create_ip_dp_outbox_publisher,
)
from ip.engine.domain.connection.enums import (
    AuthType,
    CatalogCategory,
    ConnectorArchitectureType,
    EngineConnectorId,
)
from ip.engine.domain.constants import (
    DEFAULT_MAX_CAUSATION_DEPTH,
    DEFAULT_MAX_DELIVERY_ATTEMPTS,
    build_connector_icon_url,
)
from ip.engine.domain.enums import IpOutboxSource, PipelineStage
from ip.engine.domain.exceptions import IpError, Result
from ip.engine.domain.normalization.policies import (
    DefaultNormalizationErrorPolicy,
)
from ip.engine.domain.normalization.registries import (
    CanonicalEntityRegistry,
    CanonicalReaderRegistry,
    CanonicalWriterRegistry,
    StreamNormalizerRegistry,
)
from ip.engine.ports.outbound.auth_resolver_port import AuthStrategyResolverPort
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.canonical_reader_port import (
    CanonicalReaderPort,
    CanonicalReaderRegistryPort,
)
from ip.engine.ports.outbound.canonical_writer_port import CanonicalWriterPort
from ip.engine.ports.outbound.catalog_registry_port import (
    CatalogAppSummaryDTO,
    CatalogConnectorMapping,
)
from ip.engine.ports.outbound.columnar_batch_processor_port import ColumnarBatchProcessorPort
from ip.engine.ports.outbound.connector_port import ConnectorPort, DestinationConnectorPort
from ip.engine.ports.outbound.handler_ports import HandlerPorts
from ip.engine.ports.outbound.inbound_ack_port import InboundAckPort
from ip.engine.ports.outbound.inbound_payload_decoder_port import InboundPayloadDecoderPort
from ip.engine.ports.outbound.inbound_verifier_port import InboundVerifierPort
from ip.engine.ports.outbound.interval_rollup_repository_port import IntervalRollupRepositoryPort
from ip.engine.ports.outbound.record_extractor_port import RecordExtractorRegistry
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.stitch_catalog_registry_port import StitchCatalogRegistryPort
from ip.engine.ports.outbound.tenant_repository_port import TenantRepositoryPort
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.token_refresh_lock_port import (
    OAuth2TokenRefresherPort,
    TokenRefreshLockPort,
)
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkProviderPort,
    IpTenantResolverPort,
)
from ip.engine.settings import IpEngineSettings

DomainRepositoryFactory = Callable[[AsyncSession], object]


def create_engine_catalog_registry(
    allow_private_ips: bool = False,
    *,
    auth_resolver: AuthStrategyResolverPort[HttpRequestAuthenticator] | None = None,
) -> ConnectorCatalogRegistry:
    """Creates a pure domain-agnostic catalog registry pre-seeded only with standard protocol transports."""
    resolved_auth_resolver = auth_resolver or AuthStrategyResolver()
    registry = ConnectorCatalogRegistry(
        auth_resolver=resolved_auth_resolver,
        allow_private_ips=allow_private_ips,
    )
    http_conn = GenericHttpConnector(
        app_id=EngineConnectorId.HTTP,
        auth_resolver=resolved_auth_resolver,
        allow_private_ips=allow_private_ips,
    )
    registry.register_connector(
        http_conn,
        CatalogAppSummaryDTO(
            app_id=EngineConnectorId.HTTP,
            display_name="HTTP / REST API",
            category=CatalogCategory.API,
            auth_type=AuthType.BEARER_TOKEN,
            description="Universal HTTP / REST API connector for SaaS and custom web endpoints.",
            connector_type=ConnectorArchitectureType.GENERIC_HTTP,
            icon_url=build_connector_icon_url(EngineConnectorId.HTTP.value),
        ),
    )
    sftp = SftpConnector(allow_local=allow_private_ips)
    registry.register_connector(sftp, SftpConnector.default_catalog_summary())
    kafka_factory = ConfluentKafkaProducerClientFactory()
    kafka = KafkaConnector(client_factory=kafka_factory)
    registry.register_connector(kafka, KafkaConnector.default_catalog_summary())
    redpanda = RedpandaConnector(client_factory=kafka_factory)
    registry.register_connector(redpanda, RedpandaConnector.default_catalog_summary())
    webhook = WebhookConnector()
    registry.register_connector(webhook, WebhookConnector.default_catalog_summary())
    return registry


def create_empty_normalizer_registry() -> StreamNormalizerRegistry:
    """Creates an empty domain-agnostic L3 StreamNormalizerRegistry."""
    return StreamNormalizerRegistry()


def create_empty_canonical_writer_registry() -> CanonicalWriterRegistry[CanonicalWriterPort]:
    """Creates an empty domain-agnostic L3 CanonicalWriterRegistry."""
    return CanonicalWriterRegistry()


def create_empty_canonical_reader_registry() -> CanonicalReaderRegistry[CanonicalReaderPort]:
    """Creates an empty domain-agnostic L3 CanonicalReaderRegistry."""
    return CanonicalReaderRegistry()


def create_empty_workflow_definition_registry() -> InMemoryWorkflowDefinitionRegistry:
    """Creates an empty domain-agnostic L4 InMemoryWorkflowDefinitionRegistry."""
    return InMemoryWorkflowDefinitionRegistry()


def create_ip_control_plane_uow(
    global_session: AsyncSession,
) -> SqlAlchemyIpControlPlaneUnitOfWork:
    """Composition root factory assembling SqlAlchemyIpControlPlaneUnitOfWork with concrete repositories."""
    return SqlAlchemyIpControlPlaneUnitOfWork(
        global_session,
        connections=SqlAlchemyConnectionRepository(global_session),
        connection_policies=SqlAlchemyConnectionPolicyRepository(global_session),
        entities=SqlAlchemyConnectionEntityRepository(global_session),
        mapping_specs=SqlAlchemyMappingSpecRepository(global_session),
        stitches=SqlAlchemyStitchRepository(global_session),
        webhook_endpoints=SqlAlchemyWebhookEndpointRepository(global_session),
    )


def create_ip_tenant_repository(global_session: AsyncSession) -> TenantRepositoryPort:
    """Composition root factory assembling SqlAlchemyTenantRepository."""
    return SqlAlchemyTenantRepository(global_session)


def create_ip_scoped_tenant_repository(
    session_scope: Callable[[], AbstractAsyncContextManager[AsyncSession]],
) -> TenantRepositoryPort:
    """Composition root factory assembling short-lived SessionScopedTenantRepository."""
    return SessionScopedTenantRepository(
        session_scope=session_scope,
        repository_factory=create_ip_tenant_repository,
    )


def create_ip_data_plane_uow(
    tenant_session: AsyncSession,
    storage: TieredStoragePort | None = None,
    *,
    domain_repository_factories: Mapping[str, DomainRepositoryFactory] | None = None,
    reader_registry: CanonicalReaderRegistryPort | None = None,
) -> SqlAlchemyIpDataPlaneUnitOfWork:
    """Composition root factory assembling SqlAlchemyIpDataPlaneUnitOfWork with concrete repositories."""
    resolved_domain_repos = {
        name: factory(tenant_session)
        for name, factory in (domain_repository_factories or {}).items()
    }
    return SqlAlchemyIpDataPlaneUnitOfWork(
        tenant_session,
        inbound_records=SqlAlchemyInboundRecordRepository(tenant_session),
        replica_records=SqlAlchemyReplicaRecordRepository(tenant_session),
        replica_rejections=SqlAlchemyReplicaRejectionRepository(tenant_session),
        normalized_records=SqlAlchemyNormalizedRecordRepository(
            tenant_session, reader_registry=reader_registry
        ),
        entity_maps=SqlAlchemyGlobalEntityMapRepository(tenant_session),
        outbound_records=SqlAlchemyOutboundRecordRepository(tenant_session),
        quarantine_records=SqlAlchemyQuarantineRecordRepository(tenant_session),
        normalization_ledger=SqlAlchemyNormalizationLedgerRepository(tenant_session),
        normalization_rejections=SqlAlchemyNormalizationRejectionRepository(tenant_session),
        pending_references=SqlAlchemyPendingReferenceRepository(tenant_session),
        traces=SqlAlchemyTraceRepository(
            tenant_session,
            event_spec=IP_TRACE_EVENT_SPEC,
            stage_specs=build_ip_trace_stage_specs(WorkflowRunModel),
        ),
        trace_dashboard=SqlAlchemyTraceDashboardQueryRepository(
            tenant_session,
            workflow_run_columns=WorkflowRunColumns(
                tenant_id=WorkflowRunModel.tenant_id,
                workflow_id=WorkflowRunModel.workflow_id,
                status=WorkflowRunModel.status,
                trace_id=WorkflowRunModel.trace_id,
                correlation_id=WorkflowRunModel.correlation_id,
                replay_count=WorkflowRunModel.replay_count,
                parent_trace_id=WorkflowRunModel.parent_trace_id,
                original_trace_id=WorkflowRunModel.original_trace_id,
                created_at=WorkflowRunModel.created_at,
            ),
        ),
        batch_manifests=SqlAlchemyBatchManifestRepository(tenant_session),
        replay_ledger=SqlAlchemyReplayLedgerRepository(tenant_session),
        routing_decisions=SqlAlchemyStitchRoutingDecisionRepository(tenant_session),
        sync_runs=SqlAlchemySyncRunRepository(tenant_session),
        stream_sync_states=SqlAlchemyStreamSyncStateRepository(tenant_session),
        domain_repositories=resolved_domain_repos,
    )


def create_ip_tenant_resolver(db_router: DatabaseRouterPort) -> SqlAlchemyIpTenantResolver:
    """Composition root factory assembling SqlAlchemyIpTenantResolver."""
    return SqlAlchemyIpTenantResolver(db_router=db_router)


def create_ip_tenant_uow_provider(
    resolver: IpTenantResolverPort,
    db_router: DatabaseRouterPort,
    storage: TieredStoragePort | None = None,
    *,
    domain_repository_factories: Mapping[str, DomainRepositoryFactory] | None = None,
    reader_registry: CanonicalReaderRegistryPort | None = None,
) -> SqlAlchemyIpTenantUoWProvider:
    """Composition root factory assembling SqlAlchemyIpTenantUoWProvider."""
    return SqlAlchemyIpTenantUoWProvider(
        resolver=resolver,
        db_router=db_router,
        uow_factory=lambda session: create_ip_data_plane_uow(
            session,
            storage=storage,
            domain_repository_factories=domain_repository_factories,
            reader_registry=reader_registry,
        ),
    )


def create_ip_tiered_storage() -> TieredStoragePort:
    """Composition root factory assembling TieredStorageAdapter."""
    return TieredStorageAdapter()


def create_ip_columnar_batch_processor() -> ColumnarBatchProcessorPort:
    """Composition root factory assembling VectorizedIntervalBatchNormalizerAdapter."""
    return VectorizedIntervalBatchNormalizerAdapter()


def create_ip_interval_rollup_repository() -> IntervalRollupRepositoryPort:
    """Composition root factory assembling ColumnarIntervalRollupRepositoryAdapter."""
    return ColumnarIntervalRollupRepositoryAdapter()


def create_ip_inbound_verifier() -> InboundVerifierPort:
    """Composition root factory assembling default InboundVerifierPort."""
    return NoOpVerifier()


def create_ip_inbound_decoder() -> InboundPayloadDecoderPort:
    """Composition root factory assembling default InboundPayloadDecoderPort."""
    return StandardInboundPayloadDecoder()


def create_ip_inbound_ack() -> InboundAckPort:
    """Composition root factory assembling default InboundAckPort."""
    return StandardInboundAck()


def create_ip_token_refresh_lock(db_router: DatabaseRouterPort | None) -> TokenRefreshLockPort:
    """Composition root factory assembling SqlAlchemyTokenRefreshLockAdapter."""
    return SqlAlchemyTokenRefreshLockAdapter(db_router=db_router)


def create_ip_token_refresher(*, allow_private_ips: bool) -> OAuth2TokenRefresherPort:
    """Composition root factory assembling OAuth2StrategyTokenRefresher."""
    return OAuth2StrategyTokenRefresher(allow_private_ips=allow_private_ips)


def create_ip_workflow_uow(session: AsyncSession) -> WorkflowUnitOfWorkPort:
    """Composition root factory assembling SqlAlchemyWorkflowUnitOfWork with the IP outbox sink."""
    return create_workflow_uow(
        session,
        outbox_sink=lambda tid, et, ik, pl: stage_workflow_outbox_event(session, tid, et, ik, pl),
    )


def _unconfigured_engine_ports_factory(
    scope: HandlerExecutionScope,
    payload: Mapping[str, object],
) -> HandlerPorts:
    _ = payload
    raise RuntimeError(
        f"HandlerPortsFactory is not bound on this registry (handler='{scope.handler_id}')."
    )


def create_ip_handler_and_blueprint_registries(
    *,
    definition_registry: WorkflowDefinitionRegistryPort,
    ports_factory: HandlerPortsFactory | None = None,
) -> tuple[HandlerRegistryPort, BlueprintRegistryPort]:
    """Composition root factory assembling synchronized HandlerRegistryPort and BlueprintRegistryPort."""
    base_registry = InMemoryHandlerRegistry(definition_registry=definition_registry)
    ip_registry = IpHandlerRegistry(
        registry=base_registry,
        ports_factory=ports_factory or _unconfigured_engine_ports_factory,
    )
    register_engine_built_in_handlers(ip_registry)
    return base_registry, ip_registry


def create_ip_job_handler_registry(
    *,
    definition_registry: WorkflowDefinitionRegistryPort,
    ports_factory: HandlerPortsFactory | None = None,
) -> HandlerRegistryPort:
    """Composition root factory assembling InMemoryHandlerRegistry with engine built-in Blueprints."""
    base_registry, _ = create_ip_handler_and_blueprint_registries(
        definition_registry=definition_registry,
        ports_factory=ports_factory,
    )
    return base_registry


def create_ip_workflow_payload_blob_store(
    *,
    storage_client: PayloadStoragePort | None = None,
) -> PayloadBlobStorePort:
    """Composition root factory assembling StoragePayloadBlobStoreAdapter for >64 KB workflow spillover."""
    return StoragePayloadBlobStoreAdapter(storage_client=storage_client)


def create_ip_stitch_dispatcher(
    *,
    db_router: DatabaseRouterPort,
    dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    stitch_catalog: StitchCatalogRegistryPort,
    definition_registry: WorkflowDefinitionRegistryPort,
    payload_blob_store: PayloadBlobStorePort | None = None,
    runtime_config_registry: IpRuntimeConfigRegistryPort | None = None,
) -> IpStitchCanonicalDispatcherAdapter:
    """Composition root factory assembling IpStitchCanonicalDispatcherAdapter."""
    return IpStitchCanonicalDispatcherAdapter(
        db_router=db_router,
        dp_uow_provider=dp_uow_provider,
        stitch_catalog=stitch_catalog,
        definition_registry=definition_registry,
        workflow_uow_factory=create_ip_workflow_uow,
        routing_decision_repo_factory=SqlAlchemyStitchRoutingDecisionRepository,
        payload_blob_store=(
            payload_blob_store
            if payload_blob_store is not None
            else create_ip_workflow_payload_blob_store()
        ),
        runtime_config_registry=runtime_config_registry,
    )


def create_ip_stitch_worker_tick(
    *,
    db_router: DatabaseRouterPort,
    definition_registry: WorkflowDefinitionRegistryPort,
    job_handler_registry: HandlerRegistryPort,
    payload_blob_store: PayloadBlobStorePort | None = None,
) -> IpStitchWorkerTickExecutorPort:
    """Composition root factory assembling IpStitchWorkerTickAdapter."""
    return IpStitchWorkerTickAdapter(
        db_router=db_router,
        definition_registry=definition_registry,
        job_handler_registry=job_handler_registry,
        workflow_uow_factory=create_ip_workflow_uow,
        entity_map_repo_factory=SqlAlchemyGlobalEntityMapRepository,
        payload_blob_store=(
            payload_blob_store
            if payload_blob_store is not None
            else create_ip_workflow_payload_blob_store()
        ),
    )


def create_ip_gem_wakeup_executor(
    *,
    db_router: DatabaseRouterPort,
    dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    definition_registry: WorkflowDefinitionRegistryPort,
) -> IpGemWakeupExecutorPort:
    """Composition root factory assembling IpGemWakeupExecutorAdapter."""
    return IpGemWakeupExecutorAdapter(
        db_router=db_router,
        dp_uow_provider=dp_uow_provider,
        definition_registry=definition_registry,
        workflow_uow_factory=create_ip_workflow_uow,
    )


def create_ip_tenant_workflow_uow_resolver(
    *,
    db_router: DatabaseRouterPort,
    dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
) -> Callable[[str], Awaitable[Callable[[], WorkflowUnitOfWorkPort]]]:
    """Resolves a per-phase RLS-scoped WorkflowUnitOfWorkPort factory for a tenant's shard."""

    async def _resolve(tenant_id: str) -> Callable[[], WorkflowUnitOfWorkPort]:
        shard_res = await dp_uow_provider.resolve_shard_info(tenant_id)
        if shard_res.is_err:
            raise ValueError(
                f"Cannot resolve Data Plane shard for tenant '{tenant_id}': "
                f"{shard_res.unwrap_err().message}"
            )
        shard_id, shard_dsn = shard_res.unwrap()

        def _uow_factory() -> WorkflowUnitOfWorkPort:
            return PerPhaseTenantWorkflowUow(
                db_router=db_router,
                tenant_id=tenant_id,
                shard_id=shard_id,
                shard_dsn=shard_dsn,
                workflow_uow_factory=create_ip_workflow_uow,
            )

        return _uow_factory

    return _resolve


def create_ip_runtime_handler_ports_factory(
    *,
    db_router: DatabaseRouterPort,
    dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    definition_registry: WorkflowDefinitionRegistryPort,
    cipher: CipherPort,
    payload_storage: PayloadStoragePort,
    tiered_storage: TieredStoragePort | None = None,
    ledger: OutboundDeliveryLedgerService | None = None,
    runtime_config_registry: IpRuntimeConfigRegistryPort | None = None,
    auth_resolver: AuthStrategyResolverPort[HttpRequestAuthenticator] | None = None,
    token_refresh_lock: TokenRefreshLockPort | None = None,
    token_refresher: OAuth2TokenRefresherPort | None = None,
    connectors: Mapping[str, DestinationConnectorPort] | None = None,
    max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH,
    allow_private_ips: bool = False,
) -> ManagedHandlerPortsFactory:
    """Assembles the live Composition-Root HandlerPortsFactory for plain sync Python handlers."""
    return create_ip_handler_ports_factory(
        definition_registry=definition_registry,
        uow_factory_resolver=create_ip_tenant_workflow_uow_resolver(
            db_router=db_router,
            dp_uow_provider=dp_uow_provider,
        ),
        dp_uow_provider=dp_uow_provider,
        replica_lookup=TenantAwareReplicaLookupAdapter(dp_uow_provider),
        notification_outbox=TenantAwareNotificationOutboxAdapter(dp_uow_provider),
        runtime_config_registry=runtime_config_registry,
        db_router=db_router,
        cp_uow_factory=create_ip_control_plane_uow,
        cipher=cipher,
        auth_resolver=auth_resolver or AuthStrategyResolver(),
        token_refresh_lock=token_refresh_lock
        or SqlAlchemyTokenRefreshLockAdapter(db_router=db_router),
        token_refresher=token_refresher
        or OAuth2StrategyTokenRefresher(allow_private_ips=allow_private_ips),
        connectors=connectors,
        kafka_connector=KafkaConnector(client_factory=ConfluentKafkaProducerClientFactory()),
        sftp_connector=SftpConnector(allow_local=allow_private_ips),
        payload_storage=payload_storage,
        payload_blob_store=create_ip_workflow_payload_blob_store(storage_client=payload_storage),
        tiered_storage=tiered_storage,
        ledger=ledger,
        max_causation_depth=max_causation_depth,
        allow_private_ips=allow_private_ips,
    )


def create_ip_cp_outbox_components(
    *,
    db_router: DatabaseRouterPort,
    settings: IpEngineSettings,
    publisher: OutboxPublisherPort | None = None,
) -> tuple[OutboxRepositoryPort, OutboxCleanupRepositoryPort, OutboxPublisherPort]:
    """Composition root factory assembling IP Control Plane outbox repositories and publisher."""
    repo = SqlAlchemyGlobalOutboxRepository(
        session_factory=db_router.global_session_scope,
        model_cls=IpOutboxRecord,
        source=IpOutboxSource.CONTROL_PLANE.value,
    )
    resolved_publisher = publisher or create_ip_cp_outbox_publisher(
        settings, session_factory=db_router.global_session_scope
    )
    return repo, repo, resolved_publisher


def create_ip_cp_outbox_relay(
    *,
    processor: OutboxProcessorUseCase,
    poll_interval_seconds: float = 0.25,
    max_idle_poll_interval_seconds: float = 1.0,
) -> OutboxRelayPort:
    """Composition root factory assembling OutboxDrainRelay for IP Control Plane."""
    return OutboxDrainRelay(
        processor=processor,
        relay_name=IpOutboxSource.CONTROL_PLANE.value,
        poll_interval_seconds=poll_interval_seconds,
        max_idle_poll_interval_seconds=max_idle_poll_interval_seconds,
    )


def create_ip_dp_outbox_components(
    *,
    db_router: DatabaseRouterPort,
    settings: IpEngineSettings,
    publisher: OutboxPublisherPort | None = None,
) -> tuple[
    ShardOutboxDrainPort,
    OutboxRepositoryPort,
    OutboxCleanupRepositoryPort,
    TraceRetentionRepositoryPort,
    OutboxPublisherPort,
]:
    """Composition root factory assembling IP Data Plane sharded outbox and retention components."""
    dp_repo = SqlAlchemyShardedOutboxRepository(
        db_router,
        model_cls=IpDataPlaneOutboxRecord,
        app_slug="ip",
        source=IpOutboxSource.DATA_PLANE.value,
    )
    retention_repo = SqlAlchemyShardedTraceRetentionRepository(
        db_router,
        app_slug="ip",
        trace_event_model_cls=IpTraceEventModel,
        processed_event_model_cls=IpProcessedEventModel,
    )
    resolved_publisher = publisher or create_ip_dp_outbox_publisher(
        settings, session_factory=db_router.global_session_scope
    )
    return dp_repo, dp_repo, dp_repo, retention_repo, resolved_publisher


def create_ip_dp_filtered_outbox_drain_repo(
    *,
    db_router: DatabaseRouterPort,
    event_types: Sequence[str] | None = None,
    exclude_event_types: Sequence[str] | None = None,
    lanes: Sequence[str] | None = None,
) -> ShardOutboxDrainPort:
    """Composition root factory assembling a stage-filtered SqlAlchemyShardedOutboxRepository for direct Single-Queue worker draining."""
    return SqlAlchemyShardedOutboxRepository(
        db_router,
        model_cls=IpDataPlaneOutboxRecord,
        app_slug="ip",
        source=IpOutboxSource.DATA_PLANE.value,
        event_types=event_types,
        exclude_event_types=exclude_event_types,
        lanes=lanes,
    )


def create_ip_dp_outbox_relay(
    *,
    repository: ShardOutboxDrainPort,
    publisher: OutboxPublisherPort,
    batch_size: int,
    lock_lease_ms: int,
) -> OutboxRelayPort:
    """Composition root factory assembling MultiShardOutboxDrainRelay for IP Data Plane."""
    return MultiShardOutboxDrainRelay(
        repository=repository,
        publisher=publisher,
        batch_size=batch_size,
        lock_lease_ms=lock_lease_ms,
    )


class SessionScopedOutboundDeliveryExecutor(IpOutboundDeliveryExecutorPort):
    """Opens an isolated Control Plane GlobalSession per outbound delivery execution."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        ledger: OutboundDeliveryLedgerService,
        connectors: Mapping[str, DestinationConnectorPort],
        cipher: CipherPort,
        token_refresher: OAuth2TokenRefresherPort,
        lock_port: TokenRefreshLockPort,
        max_delivery_attempts: int = DEFAULT_MAX_DELIVERY_ATTEMPTS,
        max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH,
    ) -> None:
        self._db_router = db_router
        self._ledger = ledger
        self._connectors = connectors
        self._cipher = cipher
        self._token_refresher = token_refresher
        self._lock_port = lock_port
        self._max_delivery_attempts = max_delivery_attempts
        self._max_causation_depth = max_causation_depth

    async def execute(
        self,
        command: DeliverOutboundRecordCommand,
    ) -> Result[DeliverOutboundRecordResponse, IpError]:
        async with self._db_router.global_session_scope() as global_session:
            cp_uow = create_ip_control_plane_uow(global_session)
            token_mgr = TokenManagerService(
                control_plane_uow=cp_uow,
                cipher=self._cipher,
                token_refresher=self._token_refresher,
                lock_port=self._lock_port,
            )
            use_case = DeliverOutboundRecordUseCase(
                ledger=self._ledger,
                connectors=self._connectors,
                token_manager=token_mgr,
                max_delivery_attempts=self._max_delivery_attempts,
                max_causation_depth=self._max_causation_depth,
            )
            return await use_case.execute(command)


def create_default_stitch_catalog() -> InMemoryStitchCatalogRegistry:
    """Creates an empty domain-agnostic InMemoryStitchCatalogRegistry."""
    return InMemoryStitchCatalogRegistry()


def create_default_stage_replay_processors() -> dict[PipelineStage, StageReplayProcessorPort]:
    """Composition root factory assembling all per-stage StageReplayProcessorPort strategies."""
    processors: tuple[StageReplayProcessorPort, ...] = (
        IngestStageReplayProcessor(),
        NormalizeStageReplayProcessor(),
        StitchStageReplayProcessor(),
        DeliverStageReplayProcessor(),
    )
    return {processor.stage: processor for processor in processors}


class Container(containers.DeclarativeContainer):
    """Declarative IoC container for the Integration Platform Engine."""

    config = providers.Configuration(
        default={
            "allow_private_ips": False,
            "max_delivery_attempts": DEFAULT_MAX_DELIVERY_ATTEMPTS,
            "max_causation_depth": DEFAULT_MAX_CAUSATION_DEPTH,
        }
    )

    # -----------------------------------------------------------------------
    # External Adapters & Providers (Stateless singletons / factories)
    # -----------------------------------------------------------------------
    cipher = providers.Singleton(SecurityProvider.get_cipher)
    auth_resolver = providers.Singleton(AuthStrategyResolver)

    catalog_registry = providers.Singleton(
        create_engine_catalog_registry,
        allow_private_ips=config.allow_private_ips.as_(bool),
        auth_resolver=auth_resolver,
    )
    connector_mapping: providers.Factory[Mapping[str, ConnectorPort]] = providers.Factory(
        CatalogConnectorMapping,
        registry=catalog_registry,
    )

    extractor_registry = providers.Singleton(RecordExtractorRegistry)

    payload_storage = providers.Singleton(create_ip_payload_storage)

    tiered_storage = providers.Singleton(
        TieredStorageAdapter,
        storage_client=payload_storage,
    )

    # -----------------------------------------------------------------------
    # Repositories and Units of Work
    # -----------------------------------------------------------------------
    db_router: providers.Dependency[DatabaseRouterPort] = providers.Dependency()
    tenant_resolver: providers.Dependency[IpTenantResolverPort] = providers.Dependency()
    domain_repository_factories: providers.Object[Mapping[str, DomainRepositoryFactory]] = (
        providers.Object({})
    )
    reader_registry: providers.Singleton[CanonicalReaderRegistry[CanonicalReaderPort]] = (
        providers.Singleton(create_empty_canonical_reader_registry)
    )
    cp_uow = providers.Factory(create_ip_control_plane_uow)
    dp_uow = providers.Factory(
        create_ip_data_plane_uow,
        storage=tiered_storage,
        domain_repository_factories=domain_repository_factories,
        reader_registry=reader_registry,
    )
    dp_uow_provider = providers.Singleton(
        create_ip_tenant_uow_provider,
        resolver=tenant_resolver,
        db_router=db_router,
        storage=tiered_storage,
        domain_repository_factories=domain_repository_factories,
        reader_registry=reader_registry,
    )

    # -----------------------------------------------------------------------
    # Replication Use Cases (Layer 2)
    # -----------------------------------------------------------------------
    replicate_records_use_case = providers.Factory(
        ReplicateRecordsUseCase,
        extractor_registry=extractor_registry,
        tiered_storage=tiered_storage,
    )
    sweep_stale_replicas_use_case = providers.Factory(SweepStaleReplicasUseCase)

    # -----------------------------------------------------------------------
    # Normalization Registries & Use Cases (Layer 3)
    # -----------------------------------------------------------------------
    runtime_config_registry: providers.Singleton[IpRuntimeConfigRegistryPort] = providers.Singleton(
        InMemoryIpRuntimeConfigRegistry
    )
    normalizer_registry = providers.Singleton(create_empty_normalizer_registry)
    writer_registry: providers.Singleton[CanonicalWriterRegistry[CanonicalWriterPort]] = (
        providers.Singleton(create_empty_canonical_writer_registry)
    )
    entity_registry = providers.Singleton(CanonicalEntityRegistry)
    normalization_error_policy = providers.Singleton(DefaultNormalizationErrorPolicy)

    normalize_replica_record_use_case = providers.Factory(
        NormalizeReplicaRecordUseCase,
        data_plane_uow_provider=dp_uow_provider,
        normalizer_registry=normalizer_registry,
        writer_registry=writer_registry,
        entity_registry=entity_registry,
        error_policy=normalization_error_policy,
        runtime_config_registry=runtime_config_registry,
    )
    process_inbound_range_use_case = providers.Factory(
        ProcessInboundRangeUseCase,
        data_plane_uow_provider=dp_uow_provider,
        normalize_use_case=normalize_replica_record_use_case,
        runtime_config_registry=runtime_config_registry,
        extractor_registry=extractor_registry,
        tiered_storage=tiered_storage,
    )
    backfill_stream_normalization_use_case = providers.Factory(
        BackfillStreamNormalizationUseCase,
        data_plane_uow_provider=dp_uow_provider,
        normalize_use_case=normalize_replica_record_use_case,
    )

    # -----------------------------------------------------------------------
    # OAuth2 Token Refresh Manager & Ingestion/Delivery (Layer 0, Layer 1, Layer 5)
    # -----------------------------------------------------------------------
    token_refresh_lock = providers.Singleton(
        SqlAlchemyTokenRefreshLockAdapter,
        db_router=db_router,
    )
    oauth2_token_refresher = providers.Factory(
        OAuth2StrategyTokenRefresher,
        allow_private_ips=config.allow_private_ips.as_(bool),
    )
    token_manager = providers.Factory(
        TokenManagerService,
        control_plane_uow=cp_uow,
        cipher=cipher,
        token_refresher=oauth2_token_refresher,
        lock_port=token_refresh_lock,
    )
    discover_catalog_use_case = providers.Factory(
        DiscoverCatalogUseCase,
        uow=cp_uow,
        cipher=cipher,
        connectors=connector_mapping,
        token_manager=token_manager,
        normalizer_registry=normalizer_registry,
    )
    fetch_record_use_case = providers.Factory(
        FetchRecordUseCase,
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
        tiered_storage=tiered_storage,
        cipher=cipher,
        connectors=connector_mapping,
        token_manager=token_manager,
    )
    run_sync_use_case = providers.Factory(
        RunSyncUseCase,
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_uow_provider,
        tiered_storage=tiered_storage,
        cipher=cipher,
        connectors=connector_mapping,
        token_manager=token_manager,
    )
    outbound_delivery_ledger = providers.Singleton(
        OutboundDeliveryLedgerService,
        dp_uow_provider=dp_uow_provider,
        tiered_storage=tiered_storage,
    )
    deliver_outbound_record_use_case = providers.Factory(
        DeliverOutboundRecordUseCase,
        ledger=outbound_delivery_ledger,
        connectors=connector_mapping,
        token_manager=token_manager,
    )
    session_scoped_outbound_delivery = providers.Factory(
        SessionScopedOutboundDeliveryExecutor,
        db_router=db_router,
        ledger=outbound_delivery_ledger,
        connectors=connector_mapping,
        cipher=cipher,
        token_refresher=oauth2_token_refresher,
        lock_port=token_refresh_lock,
        max_delivery_attempts=config.max_delivery_attempts.as_(int),
        max_causation_depth=config.max_causation_depth.as_(int),
    )

    # -----------------------------------------------------------------------
    # Stitch / Durable Workflow Registries (Layer 4)
    # -----------------------------------------------------------------------
    stitch_catalog = providers.Singleton(create_default_stitch_catalog)
    workflow_definition_registry = providers.Singleton(create_empty_workflow_definition_registry)
    runtime_handler_ports_factory = providers.Singleton(
        ManagedHandlerPortsFactory,
        lazy_builder=providers.Callable(
            lambda db_router_p, dp_uow_p, wf_defs_p, cipher_p, payload_storage_p, tiered_storage_p, ledger_p, runtime_cfg_p, auth_resolver_p, token_lock_p, token_refresher_p, connectors_p, max_causation_p, allow_private_p: (
                lambda: create_ip_runtime_handler_ports_factory(
                    db_router=db_router_p(),
                    dp_uow_provider=dp_uow_p(),
                    definition_registry=wf_defs_p(),
                    cipher=cipher_p(),
                    payload_storage=payload_storage_p(),
                    tiered_storage=tiered_storage_p(),
                    ledger=ledger_p(),
                    runtime_config_registry=runtime_cfg_p(),
                    auth_resolver=auth_resolver_p(),
                    token_refresh_lock=token_lock_p(),
                    token_refresher=token_refresher_p(),
                    connectors=connectors_p(),
                    max_causation_depth=int(max_causation_p()),
                    allow_private_ips=bool(allow_private_p()),
                )
            ),
            db_router.provider,
            dp_uow_provider.provider,
            workflow_definition_registry.provider,
            cipher.provider,
            payload_storage.provider,
            tiered_storage.provider,
            outbound_delivery_ledger.provider,
            runtime_config_registry.provider,
            auth_resolver.provider,
            token_refresh_lock.provider,
            oauth2_token_refresher.provider,
            connector_mapping.provider,
            config.max_causation_depth.provider,
            config.allow_private_ips.provider,
        ),
    )
    _handler_and_blueprint_registries = providers.Singleton(
        create_ip_handler_and_blueprint_registries,
        definition_registry=workflow_definition_registry,
        ports_factory=runtime_handler_ports_factory,
    )
    job_handler_registry = providers.Callable(
        lambda pair: pair[0],
        _handler_and_blueprint_registries,
    )
    blueprint_registry = providers.Callable(
        lambda pair: pair[1],
        _handler_and_blueprint_registries,
    )

    # -----------------------------------------------------------------------
    # Support Timeline, Trace Lineage & Deterministic Replay (Phase 9)
    # -----------------------------------------------------------------------
    stage_replay_processors = providers.Singleton(create_default_stage_replay_processors)
    get_ip_trace_use_case = providers.Factory(
        GetIpTraceUseCase,
        uow_provider=dp_uow_provider,
    )
    get_ip_trace_lineage_use_case = providers.Factory(
        GetIpTraceLineageUseCase,
        uow_provider=dp_uow_provider,
    )
    replay_stage_use_case = providers.Factory(
        ReplayStageUseCase,
        uow_provider=dp_uow_provider,
        stage_processors=stage_replay_processors,
    )
    modify_and_replay_use_case = providers.Factory(
        ModifyAndReplayUseCase,
        uow_provider=dp_uow_provider,
        stage_processors=stage_replay_processors,
    )
    bulk_replay_stage_use_case = providers.Factory(
        BulkReplayStageUseCase,
        uow_provider=dp_uow_provider,
        stage_processors=stage_replay_processors,
    )

    # -----------------------------------------------------------------------
    # High-Frequency Columnar Interval Streams Engine
    # -----------------------------------------------------------------------
    columnar_batch_processor = providers.Singleton(create_ip_columnar_batch_processor)
    interval_rollup_repository = providers.Singleton(create_ip_interval_rollup_repository)

    buffer_raw_interval_batch_use_case = providers.Factory(
        BufferRawIntervalBatchUseCase,
        cp_uow=cp_uow,
        dp_uow_provider=dp_uow_provider,
        storage=tiered_storage,
    )
    process_interval_batch_use_case = providers.Factory(
        ProcessIntervalBatchUseCase,
        dp_uow_provider=dp_uow_provider,
        storage=tiered_storage,
        columnar_processor=columnar_batch_processor,
        rollup_repository=interval_rollup_repository,
        payload_storage=payload_storage,
    )
    get_batch_reconciliation_summary_use_case = providers.Factory(
        GetBatchReconciliationSummaryUseCase,
        dp_uow_provider=dp_uow_provider,
    )
    get_daily_completeness_use_case = providers.Factory(
        GetDailyCompletenessUseCase,
        rollup_repository=interval_rollup_repository,
    )
    get_daily_tou_rollups_use_case = providers.Factory(
        GetDailyTouRollupsUseCase,
        rollup_repository=interval_rollup_repository,
    )
    trace_interval_lineage_use_case = providers.Factory(
        TraceIntervalLineageUseCase,
        dp_uow_provider=dp_uow_provider,
        rollup_repository=interval_rollup_repository,
    )
    record_settlement_receipt_use_case = providers.Factory(
        RecordSettlementReceiptUseCase,
        dp_uow_provider=dp_uow_provider,
        rollup_repository=interval_rollup_repository,
    )


__all__ = [
    "Container",
    "DomainRepositoryFactory",
    "SessionScopedOutboundDeliveryExecutor",
    "create_default_stage_replay_processors",
    "create_default_stitch_catalog",
    "create_empty_canonical_reader_registry",
    "create_empty_canonical_writer_registry",
    "create_empty_normalizer_registry",
    "create_empty_workflow_definition_registry",
    "create_engine_catalog_registry",
    "create_ip_columnar_batch_processor",
    "create_ip_control_plane_uow",
    "create_ip_cp_outbox_components",
    "create_ip_cp_outbox_relay",
    "create_ip_data_plane_uow",
    "create_ip_dp_filtered_outbox_drain_repo",
    "create_ip_dp_outbox_components",
    "create_ip_dp_outbox_relay",
    "create_ip_gem_wakeup_executor",
    "create_ip_handler_and_blueprint_registries",
    "create_ip_inbound_ack",
    "create_ip_inbound_decoder",
    "create_ip_inbound_verifier",
    "create_ip_interval_rollup_repository",
    "create_ip_job_handler_registry",
    "create_ip_runtime_handler_ports_factory",
    "create_ip_scoped_tenant_repository",
    "create_ip_stitch_dispatcher",
    "create_ip_stitch_worker_tick",
    "create_ip_tenant_repository",
    "create_ip_tenant_resolver",
    "create_ip_tenant_uow_provider",
    "create_ip_tenant_workflow_uow_resolver",
    "create_ip_tiered_storage",
    "create_ip_token_refresh_lock",
    "create_ip_token_refresher",
    "create_ip_workflow_payload_blob_store",
    "create_ip_workflow_uow",
]
