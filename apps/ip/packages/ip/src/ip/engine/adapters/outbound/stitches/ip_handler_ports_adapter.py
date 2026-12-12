"""Composition-Root async adapters and factory producing HandlerPorts for plain sync handlers."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import timedelta
from typing import TypeVar

import structlog
from database.router import DatabaseRouterPort
from ip.engine.adapters.outbound.auth.oauth2_strategy import OAuth2StrategyTokenRefresher
from ip.engine.adapters.outbound.auth.resolver import AuthStrategyResolver
from ip.engine.adapters.outbound.auth.token_refresh_lock import SqlAlchemyTokenRefreshLockAdapter
from ip.engine.adapters.outbound.connectors.kafka_connector import KafkaConnector
from ip.engine.adapters.outbound.connectors.sftp_connector import SftpConnector
from ip.engine.adapters.outbound.stitches.delivery_support import (
    ClockFn,
    ConnectionCredentialsResolverPort,
    ControlPlaneCredentialsResolver,
    ControlPlaneUowFromSession,
    SharedRequestSequence,
    enforce_authorized_connection_binding,
    enforce_synced_connection_guards,
    next_scoped_idempotency_key,
    serialize_request_audit_payload,
    unwrap_staged_or_raise,
    utc_now,
)
from ip.engine.adapters.outbound.stitches.gem_client_adapter import EntityMapGemClientAdapter
from ip.engine.adapters.outbound.stitches.outbound_http_delivery_adapter import (
    OutboundHttpDeliveryAdapter,
)
from ip.engine.adapters.outbound.stitches.sync_port_bridge import (
    AsyncBlobStoragePort,
    AsyncGemClientPort,
    AsyncHttpClientPort,
    AsyncJobSpawnerPort,
    AsyncKafkaProducerPort,
    AsyncNotificationSenderPort,
    AsyncReplicaReaderPort,
    AsyncSftpClientPort,
    SyncBlobStorageBridge,
    SyncGemClientBridge,
    SyncHttpClientBridge,
    SyncJobSpawnerBridge,
    SyncKafkaProducerBridge,
    SyncNotificationSenderBridge,
    SyncReplicaReaderBridge,
    SyncSftpClientBridge,
)
from ip.engine.application.use_cases.connections.token_manager_service import (
    ResolvedConnectionCredentialsDTO,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    NO_RETURN_LEG_POLICY,
    OutboundDeliveryLedgerService,
    RecordDeliveryRejectionCommand,
    RecordDeliverySuccessCommand,
    RecordDeliveryTransportFailureCommand,
    ReturnLegEmissionPolicyPort,
    StageOutboundIntentCommand,
)
from ip.engine.domain.constants import DEFAULT_MAX_CAUSATION_DEPTH, DEFAULT_SFTP_STREAM_NAME
from ip.engine.domain.dispatch.enums import (
    FailureDisposition,
    HttpWriteOperation,
    OutboundFailureCategory,
    OutboundRejectionCode,
    OutboundTransportMethod,
)
from ip.engine.domain.enums import IpOutboxSource
from ip.engine.domain.mapping.mapping_spec import MappingSpec
from ip.engine.ports.outbound.auth_resolver_port import AuthStrategyResolverPort
from ip.engine.ports.outbound.connector_port import DestinationConnectorPort, WriteRecordCommand
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPortErrorCode,
    HandlerPorts,
    HandlerPortsFactory,
    HttpClient,
    KafkaProducer,
    MappingSpecReader,
    RetryablePortError,
    SftpClient,
    StitchBindingsView,
)
from ip.engine.ports.outbound.notification_outbox_port import NotificationOutboxPort
from ip.engine.ports.outbound.replica_lookup_port import ReplicaLookupPort
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.token_refresh_lock_port import (
    OAuth2TokenRefresherPort,
    TokenRefreshLockPort,
)
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort
from notification.facade import notify as build_notification_envelope
from orchestration.application.services import WorkflowStepSchedulerService
from orchestration.application.use_cases import StartRunCommand, StartRunUseCase
from orchestration.domain.constants import WorkflowErrorCode
from orchestration.domain.handler import HandlerExecutionScope
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort
from orchestration.ports.outbound.repository_ports import (
    PayloadBlobStorePort,
    WorkflowUnitOfWorkPort,
)
from security.ports.cipher_port import CipherPort
from seedwork.domain.types import JsonDict
from seedwork.events import EventEnvelope, EventProcessingLane
from shttp import (
    HttpBackoffHandler,
    HttpRequestAuthenticator,
    PassThroughPolicy,
    create_http_client,
)
from shttp import HttpClient as AsyncShttpClient
from sqlalchemy.ext.asyncio import AsyncSession
from storage.domain.exceptions import StorageError
from storage.ports.payload_storage_port import PayloadStoragePort

logger = structlog.get_logger(__name__)

WorkflowUowFromSession = Callable[[AsyncSession], WorkflowUnitOfWorkPort]

_TERMINAL_SPAWN_ERROR_CODES: frozenset[WorkflowErrorCode] = frozenset(
    {
        WorkflowErrorCode.DAG_VALIDATION_FAILED,
        WorkflowErrorCode.INVALID_STATE_TRANSITION,
        WorkflowErrorCode.STEP_HANDLER_NOT_FOUND,
        WorkflowErrorCode.VERSION_UNAVAILABLE,
        WorkflowErrorCode.CODEC_ERROR,
    }
)


class _WorkflowJobSpawnerAdapter(AsyncJobSpawnerPort):
    """Spawns immediate or durably delayed child handler runs onto the tenant's shard."""

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        uow_factory_resolver: Callable[[str], Awaitable[Callable[[], WorkflowUnitOfWorkPort]]],
        definition_registry: WorkflowDefinitionRegistryPort,
        step_scheduler: WorkflowStepSchedulerService,
        payload_blob_store: PayloadBlobStorePort | None = None,
        clock: ClockFn = utc_now,
    ) -> None:
        self._scope = scope
        self._uow_factory_resolver = uow_factory_resolver
        self._definition_registry = definition_registry
        self._step_scheduler = step_scheduler
        self._payload_blob_store = payload_blob_store
        self._clock = clock
        self._cached_uow_factory: Callable[[], WorkflowUnitOfWorkPort] | None = None
        self._spawn_seq = 0

    async def _resolve_uow_factory(self) -> Callable[[], WorkflowUnitOfWorkPort]:
        if self._cached_uow_factory is not None:
            return self._cached_uow_factory
        try:
            uow_factory = await self._uow_factory_resolver(self._scope.tenant_id)
        except Exception as exc:
            raise RetryablePortError(
                f"Shard resolution failed while spawning child job: {exc}",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            ) from exc
        self._cached_uow_factory = uow_factory
        return uow_factory

    async def _start_child_run(
        self,
        *,
        handler_id: str,
        payload: JsonDict,
        connection_id: str | None,
        idempotency_key: str,
        concurrency_key: str | None,
        delay: timedelta | None,
    ) -> str:
        self._spawn_seq += 1
        effective_idem = (
            idempotency_key.strip()
            if idempotency_key.strip()
            else f"{self._scope.run_id}:{handler_id}:{self._spawn_seq}"
        )
        uow_factory = await self._resolve_uow_factory()
        start_run = StartRunUseCase(
            uow_factory=uow_factory,
            definition_registry=self._definition_registry,
            step_scheduler=self._step_scheduler,
            payload_blob_store=self._payload_blob_store,
        )
        res = await start_run.execute(
            StartRunCommand(
                tenant_id=self._scope.tenant_id,
                workflow_id=handler_id,
                idempotency_key=effective_idem,
                input_payload=dict(payload),
                trace_id=self._scope.trace_id,
                correlation_id=self._scope.correlation_id,
                concurrency_key=concurrency_key,
                parent_run_id=self._scope.run_id,
                parent_step_run_id=None,
                trigger_id=self._scope.trigger_id,
                resource_scope_id=connection_id or self._scope.resource_scope_id,
                context_metadata=dict(self._scope.context_metadata),
                deduplicate_if_exists=True,
                delay=delay,
                now=self._clock(),
            )
        )
        if res.is_err:
            err = res.unwrap_err()
            logger.error(
                "ip_handler_job_spawn_failed",
                tenant_id=self._scope.tenant_id,
                parent_run_id=self._scope.run_id,
                handler_id=handler_id,
                error_code=err.code.value,
                message=err.message,
            )
            if err.code in _TERMINAL_SPAWN_ERROR_CODES:
                raise ValueError(f"Failed to spawn job handler '{handler_id}': {err.message}")
            raise RetryablePortError(
                f"Transient failure spawning job handler '{handler_id}': {err.message}",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            )
        return res.unwrap().run_id

    async def spawn(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        return await self._start_child_run(
            handler_id=handler_id,
            payload=payload,
            connection_id=connection_id,
            idempotency_key=idempotency_key,
            concurrency_key=concurrency_key,
            delay=None,
        )

    async def schedule_delayed(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        delay: timedelta,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        return await self._start_child_run(
            handler_id=handler_id,
            payload=payload,
            connection_id=connection_id,
            idempotency_key=idempotency_key,
            concurrency_key=concurrency_key,
            delay=delay,
        )


class _ReplicaReaderAdapter(AsyncReplicaReaderPort):
    """Tenant-scoped L2 replica_records reader & state-snapshot writer."""

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        replica_lookup: ReplicaLookupPort,
    ) -> None:
        self._scope = scope
        self._replica_lookup = replica_lookup

    async def get(
        self,
        *,
        stream: str,
        external_id: str,
        connection_id: str | None = None,
    ) -> JsonDict | None:
        explicit_conn = (connection_id or "").strip()
        if explicit_conn:
            record = await self._replica_lookup.get_by_key(
                tenant_id=self._scope.tenant_id,
                connection_id=explicit_conn,
                stream=stream,
                record_key=external_id,
            )
        else:
            record = await self._replica_lookup.get_latest_by_stream_key(
                tenant_id=self._scope.tenant_id,
                stream=stream,
                record_key=external_id,
            )
        if record is None:
            return None
        return dict(record.data)

    async def upsert(
        self,
        *,
        stream: str,
        external_id: str,
        data: JsonDict,
        connection_id: str | None = None,
    ) -> None:
        bindings = StitchBindingsView.from_context_metadata(self._scope.context_metadata)
        resolved_conn = (
            connection_id
            or self._scope.resource_scope_id
            or bindings.connection_id("destination")
            or ""
        ).strip()
        await self._replica_lookup.upsert_snapshot(
            tenant_id=self._scope.tenant_id,
            connection_id=resolved_conn,
            stream=stream,
            record_key=external_id,
            data=dict(data),
            trace_id=self._scope.trace_id,
            correlation_id=self._scope.correlation_id or self._scope.trace_id,
        )


class _SyncedMappingSpecReader(MappingSpecReader):
    """Tenant-scoped synchronous reader projecting locally synced MappingSpecs from Dynamic Watch."""

    def __init__(
        self,
        *,
        tenant_id: str,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None,
    ) -> None:
        self._tenant_id = tenant_id
        self._runtime_config_registry = runtime_config_registry

    def get_active_spec(self, mapping_spec_id: str) -> MappingSpec | None:
        if self._runtime_config_registry is None:
            return None
        synced = self._runtime_config_registry.get_mapping_spec(
            tenant_id=self._tenant_id,
            mapping_spec_id=mapping_spec_id,
        )
        if synced is None or not synced.is_active:
            return None
        return synced.to_domain()


class _NotificationSenderAdapter(AsyncNotificationSenderPort):
    """Stages Stage-1 Notification envelopes (`notification.triggered`) into the tenant shard outbox."""

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        notification_outbox: NotificationOutboxPort,
    ) -> None:
        self._scope = scope
        self._notification_outbox = notification_outbox
        self._emit_seq = 0

    async def emit(self, *, event_type: str, payload: JsonDict) -> None:
        self._emit_seq += 1
        idempotency_key = f"{self._scope.run_id}:{event_type}:{self._emit_seq}"
        base_envelope = build_notification_envelope(
            tenant_id=self._scope.tenant_id,
            source=IpOutboxSource.DATA_PLANE.value,
            notification_type=event_type,
            notification_data=dict(payload),
            idempotency_key=idempotency_key,
        )
        envelope = EventEnvelope(
            id=base_envelope.id,
            source=base_envelope.source,
            event_type=base_envelope.event_type,
            tenant_id=base_envelope.tenant_id,
            idempotency_key=base_envelope.idempotency_key,
            payload=base_envelope.payload,
            trace_id=self._scope.trace_id,
            correlation_id=self._scope.correlation_id or self._scope.trace_id,
            lane=EventProcessingLane.REALTIME,
        )
        await self._notification_outbox.publish_envelope(envelope)


class OutboundKafkaDeliveryAdapter(AsyncKafkaProducerPort):
    """Layer-5 Kafka batch delivery adapter backed by the Two-Phase Outbound Intent Ledger."""

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        ledger: OutboundDeliveryLedgerService,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None,
        db_router: DatabaseRouterPort | None,
        cp_uow_factory: ControlPlaneUowFromSession | None,
        cipher: CipherPort | None,
        token_refresh_lock: TokenRefreshLockPort | None,
        token_refresher: OAuth2TokenRefresherPort | None,
        kafka_connector: DestinationConnectorPort | None,
        credentials_resolver: ConnectionCredentialsResolverPort | None = None,
        default_connection_id: str | None = None,
        request_sequence: SharedRequestSequence | None = None,
    ) -> None:
        self._scope = scope
        self._ledger = ledger
        self._runtime_config_registry = runtime_config_registry
        self._credentials_resolver: ConnectionCredentialsResolverPort = (
            credentials_resolver
            or ControlPlaneCredentialsResolver(
                db_router=db_router,
                cp_uow_factory=cp_uow_factory,
                cipher=cipher,
                token_refresh_lock=token_refresh_lock,
                token_refresher=token_refresher,
            )
        )
        self._kafka_connector = kafka_connector
        self._default_connection_id = (
            default_connection_id.strip() if default_connection_id else None
        )
        self._request_sequence = request_sequence or SharedRequestSequence()

    async def _dispatch_kafka_commands(
        self,
        *,
        topic: str,
        commands: Sequence[WriteRecordCommand],
        resolved: ResolvedConnectionCredentialsDTO,
        target_conn_id: str,
    ) -> tuple[bool, int, str | None, str | None]:
        connector = self._kafka_connector
        if connector is None:
            raise ValueError("OutboundKafkaDelivery requires a configured kafka_connector.")
        if isinstance(connector, KafkaConnector):
            batch_res = await connector.write_batch(
                stream_name=topic,
                commands=commands,
                public_config=resolved.public_config,
                credentials=resolved.credentials,
                tenant_id=self._scope.tenant_id,
                connection_id=target_conn_id,
            )
            if not batch_res.success:
                if batch_res.failure_category == OutboundFailureCategory.TRANSIENT.value:
                    raise RetryablePortError(
                        batch_res.error_message or f"Transient Kafka batch error on '{topic}'.",
                        error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                    )
                return False, 0, batch_res.error_code, batch_res.error_message
            return True, len(commands), None, None

        published = 0
        for write_cmd in commands:
            write_res = await connector.write_record(
                stream_name=topic,
                command=write_cmd,
                public_config=resolved.public_config,
                credentials=resolved.credentials,
                tenant_id=self._scope.tenant_id,
                connection_id=target_conn_id,
            )
            if not write_res.success:
                if write_res.failure_category == OutboundFailureCategory.TRANSIENT.value:
                    raise RetryablePortError(
                        write_res.error_message or f"Transient Kafka publish error on '{topic}'.",
                        error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                    )
                return False, published, write_res.error_code, write_res.error_message
            published += 1
        return True, published, None, None

    async def publish_batch(
        self,
        *,
        topic: str,
        partition_key_field: str,
        records: Sequence[JsonDict],
        headers: JsonDict | None = None,
    ) -> DeliveryResult:
        target_conn_id = (
            self._default_connection_id or self._scope.resource_scope_id or ""
        ).strip()
        if not target_conn_id:
            raise ValueError("OutboundKafkaDelivery requires a target connection_id on scope.")
        if self._kafka_connector is None:
            raise ValueError("OutboundKafkaDelivery requires a configured kafka_connector.")

        enforce_authorized_connection_binding(
            scope=self._scope,
            target_connection_id=target_conn_id,
        )
        enforce_synced_connection_guards(
            runtime_config_registry=self._runtime_config_registry,
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )
        resolved = await self._credentials_resolver.resolve(
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )

        str_headers: dict[str, str] = {
            "x-tenant-id": self._scope.tenant_id,
            "x-trace-id": self._scope.trace_id,
            **{str(k): str(v) for k, v in (headers or {}).items() if v is not None},
        }
        commands = [
            WriteRecordCommand(
                stream_name=topic,
                operation=HttpWriteOperation.UPSERT.value,
                record_id=str(rec.get(partition_key_field) or f"{self._scope.run_id}:{idx}"),
                payload=dict(rec),
                idempotency_key=f"{self._scope.run_id}:{idx}",
                correlation_id=self._scope.correlation_id or self._scope.trace_id,
                trace_id=self._scope.trace_id,
                headers={
                    **str_headers,
                    "x-partition-key": str(
                        rec.get(partition_key_field) or f"{self._scope.run_id}:{idx}"
                    ),
                },
            )
            for idx, rec in enumerate(records)
        ]

        seq = self._request_sequence.next_seq()
        idempotency_key = next_scoped_idempotency_key(
            self._scope,
            seq,
            connection_id=target_conn_id if self._default_connection_id else None,
        )
        audit_body: JsonDict = {
            "topic": topic,
            "partition_key_field": partition_key_field,
            "record_count": len(commands),
        }
        req_bytes, parsed_req_body = serialize_request_audit_payload(audit_body)

        # Phase A: Stage IN_FLIGHT intent (or short-circuit already DELIVERED batch).
        staged = unwrap_staged_or_raise(
            await self._ledger.stage_in_flight(
                StageOutboundIntentCommand(
                    tenant_id=self._scope.tenant_id,
                    connection_id=target_conn_id,
                    app_id=resolved.app_id,
                    stream_name=topic,
                    target_url=f"kafka://{topic}",
                    http_method=OutboundTransportMethod.PUBLISH.value,
                    operation=HttpWriteOperation.UPSERT.value,
                    trace_id=self._scope.trace_id,
                    correlation_id=self._scope.correlation_id,
                    idempotency_key=idempotency_key,
                    attempt_number=self._scope.retry_count + 1,
                    request_headers=str_headers,
                    request_bytes=req_bytes,
                    parsed_request_body=parsed_req_body,
                )
            )
        )
        if staged.short_circuited_delivery is not None:
            return staged.short_circuited_delivery

        # Phase B: Broker publish with zero open DB transaction.
        started_at = time.monotonic()
        try:
            ok, published, error_code, error_msg = await self._dispatch_kafka_commands(
                topic=topic,
                commands=commands,
                resolved=resolved,
                target_conn_id=target_conn_id,
            )
        except Exception as exc:
            duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
            logger.exception(
                "outbound_kafka_delivery.transport_failed",
                tenant_id=self._scope.tenant_id,
                trace_id=self._scope.trace_id,
                connection_id=target_conn_id,
                outbound_record_id=staged.record.id,
                topic=topic,
            )
            failure_category = (
                OutboundFailureCategory.TRANSIENT
                if isinstance(exc, RetryablePortError)
                else OutboundFailureCategory.TERMINAL
            )
            await self._ledger.record_transport_failure_safe(
                RecordDeliveryTransportFailureCommand(
                    record=staged.record,
                    error_message=str(exc),
                    duration_ms=duration_ms,
                    failure_category=failure_category,
                    shard_info=staged.resolved_shard,
                )
            )
            raise

        # Phase C: Commit broker outcome.
        duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
        if not ok:
            rejection_code = error_code or OutboundRejectionCode.KAFKA_REJECTED.value
            return await self._ledger.record_delivery_rejection(
                RecordDeliveryRejectionCommand(
                    record=staged.record,
                    status_code=400,
                    duration_ms=duration_ms,
                    response_body={
                        "error_code": rejection_code,
                        "published_count": published,
                        "topic": topic,
                    },
                    error_message=error_msg or f"Kafka publish rejected on '{topic}'.",
                    failure_category=OutboundFailureCategory.VALIDATION_ERROR,
                    metadata={
                        "error_code": rejection_code,
                        "published_count": published,
                        "topic": topic,
                    },
                    shard_info=staged.resolved_shard,
                )
            )
        return await self._ledger.record_delivery_success(
            RecordDeliverySuccessCommand(
                record=staged.record,
                status_code=200,
                duration_ms=duration_ms,
                response_body={"published_count": published, "topic": topic},
                metadata={
                    "published_count": published,
                    "topic": topic,
                    "trace_id": self._scope.trace_id,
                },
                shard_info=staged.resolved_shard,
            )
        )


class OutboundSftpDeliveryAdapter(AsyncSftpClientPort):
    """Layer-5 SFTP delivery adapter backed by the Two-Phase Outbound Intent Ledger."""

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        ledger: OutboundDeliveryLedgerService,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None,
        db_router: DatabaseRouterPort | None,
        cp_uow_factory: ControlPlaneUowFromSession | None,
        cipher: CipherPort | None,
        token_refresh_lock: TokenRefreshLockPort | None,
        token_refresher: OAuth2TokenRefresherPort | None,
        sftp_connector: SftpConnector,
        credentials_resolver: ConnectionCredentialsResolverPort | None = None,
        default_connection_id: str | None = None,
        request_sequence: SharedRequestSequence | None = None,
    ) -> None:
        self._scope = scope
        self._ledger = ledger
        self._runtime_config_registry = runtime_config_registry
        self._credentials_resolver: ConnectionCredentialsResolverPort = (
            credentials_resolver
            or ControlPlaneCredentialsResolver(
                db_router=db_router,
                cp_uow_factory=cp_uow_factory,
                cipher=cipher,
                token_refresh_lock=token_refresh_lock,
                token_refresher=token_refresher,
            )
        )
        self._sftp_connector = sftp_connector
        self._default_connection_id = (
            default_connection_id.strip() if default_connection_id else None
        )
        self._request_sequence = request_sequence or SharedRequestSequence()

    async def _resolve_target_credentials(self) -> tuple[str, ResolvedConnectionCredentialsDTO]:
        target_conn_id = (
            self._default_connection_id or self._scope.resource_scope_id or ""
        ).strip()
        if not target_conn_id:
            raise ValueError("OutboundSftpDelivery requires a target connection_id on scope.")
        enforce_authorized_connection_binding(
            scope=self._scope,
            target_connection_id=target_conn_id,
        )
        enforce_synced_connection_guards(
            runtime_config_registry=self._runtime_config_registry,
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )
        resolved = await self._credentials_resolver.resolve(
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )
        return target_conn_id, resolved

    async def upload(self, bundle: JsonDict) -> DeliveryResult:
        target_conn_id, resolved = await self._resolve_target_credentials()
        filename = str(bundle.get("filename") or "").strip()
        if not filename:
            raise ValueError("OutboundSftpDelivery.upload requires a non-empty 'filename'.")

        seq = self._request_sequence.next_seq()
        idempotency_key = next_scoped_idempotency_key(
            self._scope,
            seq,
            connection_id=target_conn_id if self._default_connection_id else None,
        )
        host = str(resolved.public_config.get("host") or target_conn_id)
        target_url = f"sftp://{host}/{filename.lstrip('/')}"
        req_bytes, parsed_req_body = serialize_request_audit_payload(bundle)

        # Phase A: Stage IN_FLIGHT intent (or short-circuit already DELIVERED upload).
        staged = unwrap_staged_or_raise(
            await self._ledger.stage_in_flight(
                StageOutboundIntentCommand(
                    tenant_id=self._scope.tenant_id,
                    connection_id=target_conn_id,
                    app_id=resolved.app_id,
                    stream_name=DEFAULT_SFTP_STREAM_NAME,
                    target_url=target_url,
                    http_method=OutboundTransportMethod.UPLOAD.value,
                    operation=HttpWriteOperation.UPSERT.value,
                    trace_id=self._scope.trace_id,
                    correlation_id=self._scope.correlation_id,
                    idempotency_key=idempotency_key,
                    attempt_number=self._scope.retry_count + 1,
                    request_headers={},
                    request_bytes=req_bytes,
                    parsed_request_body=parsed_req_body,
                )
            )
        )
        if staged.short_circuited_delivery is not None:
            return staged.short_circuited_delivery

        write_cmd = WriteRecordCommand(
            stream_name=DEFAULT_SFTP_STREAM_NAME,
            operation=HttpWriteOperation.UPSERT.value,
            record_id=filename,
            payload=dict(bundle),
            idempotency_key=idempotency_key,
            correlation_id=self._scope.correlation_id or self._scope.trace_id,
            trace_id=self._scope.trace_id,
        )

        # Phase B: SFTP transfer with zero open DB transaction.
        started_at = time.monotonic()
        try:
            write_res = await self._sftp_connector.write_record(
                stream_name=DEFAULT_SFTP_STREAM_NAME,
                command=write_cmd,
                public_config=resolved.public_config,
                credentials=resolved.credentials,
                tenant_id=self._scope.tenant_id,
                connection_id=target_conn_id,
            )
            if (
                not write_res.success
                and write_res.failure_category == OutboundFailureCategory.TRANSIENT.value
            ):
                raise RetryablePortError(
                    write_res.error_message or f"Transient SFTP upload failure for '{filename}'.",
                    error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                )
        except Exception as exc:
            duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
            logger.exception(
                "outbound_sftp_delivery.transport_failed",
                tenant_id=self._scope.tenant_id,
                trace_id=self._scope.trace_id,
                connection_id=target_conn_id,
                outbound_record_id=staged.record.id,
                filename=filename,
            )
            failure_category = (
                OutboundFailureCategory.TRANSIENT
                if isinstance(exc, RetryablePortError)
                else OutboundFailureCategory.TERMINAL
            )
            await self._ledger.record_transport_failure_safe(
                RecordDeliveryTransportFailureCommand(
                    record=staged.record,
                    error_message=str(exc),
                    duration_ms=duration_ms,
                    failure_category=failure_category,
                    shard_info=staged.resolved_shard,
                )
            )
            raise

        # Phase C: Commit SFTP delivery outcome.
        duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
        if not write_res.success:
            rejection_code = write_res.error_code or OutboundRejectionCode.SFTP_REJECTED.value
            return await self._ledger.record_delivery_rejection(
                RecordDeliveryRejectionCommand(
                    record=staged.record,
                    status_code=400,
                    duration_ms=duration_ms,
                    response_body={"error_code": rejection_code},
                    error_message=write_res.error_message
                    or f"SFTP upload rejected for '{filename}'.",
                    failure_category=OutboundFailureCategory.VALIDATION_ERROR,
                    metadata={"error_code": rejection_code},
                    shard_info=staged.resolved_shard,
                )
            )
        destination = write_res.destination_id or filename
        return await self._ledger.record_delivery_success(
            RecordDeliverySuccessCommand(
                record=staged.record,
                status_code=200,
                duration_ms=duration_ms,
                external_record_id=destination,
                response_body={"filename": filename, "destination": destination},
                metadata={"filename": filename, "destination": destination},
                shard_info=staged.resolved_shard,
            )
        )

    async def download(self, path: str) -> bytes:
        _, resolved = await self._resolve_target_credentials()
        read_res = await self._sftp_connector.read_file(
            path=path,
            public_config=resolved.public_config,
            credentials=resolved.credentials,
        )
        if read_res.is_err or read_res.value is None:
            err = read_res.error
            if err is not None and err.disposition is FailureDisposition.RETRY:
                raise RetryablePortError(
                    err.message,
                    error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                )
            raise ValueError(
                err.message if err is not None else f"Failed to read SFTP path '{path}'."
            )
        return read_res.value


class _PayloadBlobStorageAdapter(AsyncBlobStoragePort):
    """BlobStorage adapter backed by centralized platform PayloadStoragePort."""

    def __init__(self, *, storage: PayloadStoragePort | None) -> None:
        self._storage = storage

    async def merge_pdfs(self, *, urls: Sequence[str], filename: str) -> JsonDict:
        _ = (urls, filename)
        raise NotImplementedError(
            "BlobStorage.merge_pdfs is not implemented on this runtime; "
            "bind a dedicated PDF merge adapter when required."
        )

    async def get_bytes(self, uri: str) -> bytes:
        if self._storage is None:
            raise ValueError("BlobStorage adapter requires a configured PayloadStoragePort.")
        try:
            data = await self._storage.download(storage_uri=uri, decompress=False)
        except (StorageError, OSError, ConnectionError) as exc:
            raise RetryablePortError(
                f"Blob download failed for '{uri}': {exc}",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            ) from exc
        if data is None:
            raise ValueError(f"Blob not found at '{uri}'.")
        return data

    async def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> str:
        if self._storage is None:
            raise ValueError("BlobStorage adapter requires a configured PayloadStoragePort.")
        try:
            return await self._storage.upload_key(
                key=key,
                payload=data,
                content_type=content_type,
            )
        except (StorageError, OSError, ConnectionError) as exc:
            raise RetryablePortError(
                f"Blob upload failed for '{key}': {exc}",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            ) from exc


class ManagedHandlerPortsFactory:
    """HandlerPortsFactory with deterministic async teardown for owned HTTP client pools."""

    def __init__(
        self,
        factory: HandlerPortsFactory | None = None,
        *,
        owned_http_client: AsyncShttpClient | None = None,
        lazy_builder: Callable[[], ManagedHandlerPortsFactory] | None = None,
    ) -> None:
        self._factory = factory
        self._owned_http_client = owned_http_client
        self._lazy_builder = lazy_builder
        self._built: ManagedHandlerPortsFactory | None = None

    def __call__(self, scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
        if self._factory is not None:
            return self._factory(scope, payload)
        if self._built is None:
            if self._lazy_builder is None:
                raise RuntimeError("ManagedHandlerPortsFactory requires a factory or lazy_builder.")
            self._built = self._lazy_builder()
        return self._built(scope, payload)

    async def aclose(self) -> None:
        if self._built is not None:
            await self._built.aclose()
            self._built = None
        if self._owned_http_client is not None:
            await self._owned_http_client.aclose()
            self._owned_http_client = None


_PortT = TypeVar("_PortT")


def _resolve_port_override(
    override: Callable[[HandlerExecutionScope], _PortT] | None,
    scope: HandlerExecutionScope,
    default_fn: Callable[[], _PortT],
) -> _PortT:
    return override(scope) if override is not None else default_fn()


def _resolve_optional_lock(
    token_refresh_lock: TokenRefreshLockPort | None,
    db_router: DatabaseRouterPort | None,
) -> TokenRefreshLockPort | None:
    if token_refresh_lock is not None:
        return token_refresh_lock
    if db_router is not None:
        return SqlAlchemyTokenRefreshLockAdapter(db_router=db_router)
    return None


def _resolve_shared_http_client(
    http_client: AsyncShttpClient | None,
    *,
    allow_private_ips: bool,
) -> tuple[AsyncShttpClient, AsyncShttpClient | None]:
    if http_client is not None:
        return http_client, None
    owned = AsyncShttpClient(
        client=create_http_client(),
        backoff_handler=HttpBackoffHandler(max_retries=0),
        allow_private_ips=allow_private_ips,
        response_policy=PassThroughPolicy(),
    )
    return owned, owned


def _resolve_transport_override(
    override: Callable[[HandlerExecutionScope], _PortT] | None,
    scope: HandlerExecutionScope,
    conn_id: str | None,
    default_fn: Callable[[], _PortT],
) -> _PortT:
    if override is not None and conn_id is None:
        return override(scope)
    return default_fn()


def create_ip_handler_ports_factory(
    *,
    definition_registry: WorkflowDefinitionRegistryPort,
    uow_factory_resolver: Callable[[str], Awaitable[Callable[[], WorkflowUnitOfWorkPort]]],
    dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    replica_lookup: ReplicaLookupPort,
    notification_outbox: NotificationOutboxPort,
    runtime_config_registry: IpRuntimeConfigRegistryPort | None = None,
    db_router: DatabaseRouterPort | None = None,
    cp_uow_factory: ControlPlaneUowFromSession | None = None,
    cipher: CipherPort | None = None,
    auth_resolver: AuthStrategyResolverPort[HttpRequestAuthenticator] | None = None,
    token_refresh_lock: TokenRefreshLockPort | None = None,
    token_refresher: OAuth2TokenRefresherPort | None = None,
    credentials_resolver: ConnectionCredentialsResolverPort | None = None,
    http_client: AsyncShttpClient | None = None,
    connectors: Mapping[str, DestinationConnectorPort] | None = None,
    kafka_connector: DestinationConnectorPort | None = None,
    sftp_connector: SftpConnector | None = None,
    payload_storage: PayloadStoragePort | None = None,
    payload_blob_store: PayloadBlobStorePort | None = None,
    tiered_storage: TieredStoragePort | None = None,
    ledger: OutboundDeliveryLedgerService | None = None,
    max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH,
    return_leg_policy: ReturnLegEmissionPolicyPort = NO_RETURN_LEG_POLICY,
    allow_private_ips: bool = False,
    clock: ClockFn = utc_now,
    http_client_factory: Callable[[HandlerExecutionScope], AsyncHttpClientPort] | None = None,
    kafka_producer_factory: Callable[[HandlerExecutionScope], AsyncKafkaProducerPort] | None = None,
    sftp_client_factory: Callable[[HandlerExecutionScope], AsyncSftpClientPort] | None = None,
    blob_storage_factory: Callable[[HandlerExecutionScope], AsyncBlobStoragePort] | None = None,
    job_spawner_factory: Callable[[HandlerExecutionScope], AsyncJobSpawnerPort] | None = None,
    gem_client_factory: Callable[[HandlerExecutionScope], AsyncGemClientPort] | None = None,
    replica_reader_factory: Callable[[HandlerExecutionScope], AsyncReplicaReaderPort] | None = None,
    notification_sender_factory: Callable[[HandlerExecutionScope], AsyncNotificationSenderPort]
    | None = None,
) -> ManagedHandlerPortsFactory:
    """Build a Composition-Root HandlerPortsFactory binding sync bridges to the active asyncio loop."""
    step_scheduler = WorkflowStepSchedulerService()
    resolved_auth_resolver = auth_resolver or AuthStrategyResolver()
    resolved_lock = _resolve_optional_lock(token_refresh_lock, db_router)
    resolved_refresher = token_refresher or OAuth2StrategyTokenRefresher(
        allow_private_ips=allow_private_ips
    )
    shared_http_client, owned_http_client = _resolve_shared_http_client(
        http_client,
        allow_private_ips=allow_private_ips,
    )
    resolved_sftp_connector = sftp_connector or SftpConnector(allow_local=allow_private_ips)
    shared_ledger = ledger or OutboundDeliveryLedgerService(
        dp_uow_provider=dp_uow_provider,
        tiered_storage=tiered_storage,
        clock=clock,
    )

    def _build_ports(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
        loop = asyncio.get_running_loop()
        timeout_seconds = max(1.0, scope.timeout.total_seconds())
        cancel_event = scope.cancel_event
        bindings = StitchBindingsView.from_context_metadata(scope.context_metadata)
        shared_seq = SharedRequestSequence()

        def _make_async_http(conn_id: str | None = None) -> AsyncHttpClientPort:
            return _resolve_transport_override(
                http_client_factory,
                scope,
                conn_id,
                lambda: OutboundHttpDeliveryAdapter(
                    scope=scope,
                    http_client=shared_http_client,
                    auth_resolver=resolved_auth_resolver,
                    ledger=shared_ledger,
                    runtime_config_registry=runtime_config_registry,
                    db_router=db_router,
                    cp_uow_factory=cp_uow_factory,
                    cipher=cipher,
                    token_refresh_lock=resolved_lock,
                    token_refresher=resolved_refresher,
                    credentials_resolver=credentials_resolver,
                    connectors=connectors,
                    payload=payload,
                    max_causation_depth=max_causation_depth,
                    return_leg_policy=return_leg_policy,
                    allow_private_ips=allow_private_ips,
                    clock=clock,
                    default_connection_id=conn_id,
                    request_sequence=shared_seq,
                ),
            )

        def _make_async_kafka(conn_id: str | None = None) -> AsyncKafkaProducerPort:
            return _resolve_transport_override(
                kafka_producer_factory,
                scope,
                conn_id,
                lambda: OutboundKafkaDeliveryAdapter(
                    scope=scope,
                    ledger=shared_ledger,
                    runtime_config_registry=runtime_config_registry,
                    db_router=db_router,
                    cp_uow_factory=cp_uow_factory,
                    cipher=cipher,
                    token_refresh_lock=resolved_lock,
                    token_refresher=resolved_refresher,
                    kafka_connector=kafka_connector,
                    credentials_resolver=credentials_resolver,
                    default_connection_id=conn_id,
                    request_sequence=shared_seq,
                ),
            )

        def _make_async_sftp(conn_id: str | None = None) -> AsyncSftpClientPort:
            return _resolve_transport_override(
                sftp_client_factory,
                scope,
                conn_id,
                lambda: OutboundSftpDeliveryAdapter(
                    scope=scope,
                    ledger=shared_ledger,
                    runtime_config_registry=runtime_config_registry,
                    db_router=db_router,
                    cp_uow_factory=cp_uow_factory,
                    cipher=cipher,
                    token_refresh_lock=resolved_lock,
                    token_refresher=resolved_refresher,
                    sftp_connector=resolved_sftp_connector,
                    credentials_resolver=credentials_resolver,
                    default_connection_id=conn_id,
                    request_sequence=shared_seq,
                ),
            )

        def _http_for(conn_id: str) -> HttpClient:
            return SyncHttpClientBridge(
                _make_async_http(conn_id),
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            )

        def _sftp_for(conn_id: str) -> SftpClient:
            return SyncSftpClientBridge(
                _make_async_sftp(conn_id),
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            )

        def _kafka_for(conn_id: str) -> KafkaProducer:
            return SyncKafkaProducerBridge(
                _make_async_kafka(conn_id),
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            )

        async_http = _make_async_http()
        async_kafka = _make_async_kafka()
        async_sftp = _make_async_sftp()
        async_blobs = _resolve_port_override(
            blob_storage_factory,
            scope,
            lambda: _PayloadBlobStorageAdapter(storage=payload_storage),
        )
        async_jobs = _resolve_port_override(
            job_spawner_factory,
            scope,
            lambda: _WorkflowJobSpawnerAdapter(
                scope=scope,
                uow_factory_resolver=uow_factory_resolver,
                definition_registry=definition_registry,
                step_scheduler=step_scheduler,
                payload_blob_store=payload_blob_store,
                clock=clock,
            ),
        )
        async_gem = _resolve_port_override(
            gem_client_factory,
            scope,
            lambda: EntityMapGemClientAdapter(
                scope=scope,
                payload=payload,
                dp_uow_provider=dp_uow_provider,
            ),
        )
        async_replicas = _resolve_port_override(
            replica_reader_factory,
            scope,
            lambda: _ReplicaReaderAdapter(
                scope=scope,
                replica_lookup=replica_lookup,
            ),
        )
        async_notify = _resolve_port_override(
            notification_sender_factory,
            scope,
            lambda: _NotificationSenderAdapter(
                scope=scope,
                notification_outbox=notification_outbox,
            ),
        )

        return HandlerPorts(
            http=SyncHttpClientBridge(
                async_http,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            gem=SyncGemClientBridge(
                async_gem,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            sftp=SyncSftpClientBridge(
                async_sftp,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            kafka=SyncKafkaProducerBridge(
                async_kafka,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            blobs=SyncBlobStorageBridge(
                async_blobs,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            jobs=SyncJobSpawnerBridge(
                async_jobs,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            replicas=SyncReplicaReaderBridge(
                async_replicas,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            notify=SyncNotificationSenderBridge(
                async_notify,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            mapping_specs=_SyncedMappingSpecReader(
                tenant_id=scope.tenant_id,
                runtime_config_registry=runtime_config_registry,
            ),
            bindings=bindings,
            _http_for_fn=_http_for,
            _sftp_for_fn=_sftp_for,
            _kafka_for_fn=_kafka_for,
        )

    return ManagedHandlerPortsFactory(
        _build_ports,
        owned_http_client=owned_http_client,
    )


__all__ = [
    "ClockFn",
    "ConnectionCredentialsResolverPort",
    "ControlPlaneUowFromSession",
    "EntityMapGemClientAdapter",
    "ManagedHandlerPortsFactory",
    "OutboundHttpDeliveryAdapter",
    "OutboundKafkaDeliveryAdapter",
    "OutboundSftpDeliveryAdapter",
    "WorkflowUowFromSession",
    "create_ip_handler_ports_factory",
]
