"""Composition-Root async adapters and factory producing HandlerPorts for plain sync handlers."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import urljoin, urlsplit

import httpx
import structlog
from database.router import DatabaseRouterPort
from ip.engine.adapters.outbound.auth.oauth2_strategy import OAuth2StrategyTokenRefresher
from ip.engine.adapters.outbound.auth.resolver import AuthStrategyResolver
from ip.engine.adapters.outbound.auth.token_refresh_lock import SqlAlchemyTokenRefreshLockAdapter
from ip.engine.adapters.outbound.connectors.kafka_connector import KafkaConnector
from ip.engine.adapters.outbound.connectors.sftp_connector import SftpConnector
from ip.engine.adapters.outbound.stitches.sync_port_bridge import (
    AsyncBlobStoragePort,
    AsyncGemReaderPort,
    AsyncHttpClientPort,
    AsyncJobSpawnerPort,
    AsyncKafkaProducerPort,
    AsyncNotificationSenderPort,
    AsyncReplicaReaderPort,
    AsyncSftpClientPort,
    SyncBlobStorageBridge,
    SyncGemReaderBridge,
    SyncHttpClientBridge,
    SyncJobSpawnerBridge,
    SyncKafkaProducerBridge,
    SyncNotificationSenderBridge,
    SyncReplicaReaderBridge,
    SyncSftpClientBridge,
)
from ip.engine.application.use_cases.connections.token_manager_service import (
    GetValidCredentialsCommand,
    ResolvedConnectionCredentialsDTO,
    TokenManagerService,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    OutboundDeliveryLedgerService,
    RecordDeliveryRejectionCommand,
    RecordDeliverySuccessCommand,
    RecordDeliveryTransportFailureCommand,
    RecordHttpDeliveryOutcomeCommand,
    StageOutboundIntentCommand,
    StageOutboundIntentResult,
)
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.constants import DEFAULT_IDEMPOTENCY_HEADER, DEFAULT_SFTP_STREAM_NAME
from ip.engine.domain.dispatch.classifier import (
    parse_retry_after_seconds,
    redact_sensitive_query_params,
)
from ip.engine.domain.dispatch.enums import (
    FailureDisposition,
    HttpWriteOperation,
    OutboundFailureCategory,
    OutboundRejectionCode,
    OutboundTransportMethod,
    TokenRefreshPolicy,
)
from ip.engine.domain.enums import IpOutboxSource
from ip.engine.domain.exceptions import IpError, Result
from ip.engine.domain.mapping.mapping_spec import MappingSpec
from ip.engine.domain.normalization.enums import GemMatchStatus
from ip.engine.ports.outbound.auth_resolver_port import AuthStrategyResolverPort
from ip.engine.ports.outbound.connector_port import DestinationConnectorPort, WriteRecordCommand
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPortErrorCode,
    HandlerPorts,
    HandlerPortsFactory,
    MappingSpecReader,
    RetryablePortError,
    resolve_gem_source_connection_id,
)
from ip.engine.ports.outbound.notification_outbox_port import NotificationOutboxPort
from ip.engine.ports.outbound.replica_lookup_port import ReplicaLookupPort
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.token_refresh_lock_port import (
    OAuth2TokenRefresherPort,
    TokenRefreshLockPort,
)
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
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
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope, EventProcessingLane
from shttp import (
    HttpBackoffHandler,
    HttpError,
    HttpRequestAuthenticator,
    HttpTimeoutError,
    PassThroughPolicy,
    SsrfSecurityError,
    create_http_client,
)
from shttp import HttpClient as AsyncShttpClient
from sqlalchemy.ext.asyncio import AsyncSession
from storage.domain.exceptions import StorageError
from storage.ports.payload_storage_port import PayloadStoragePort

logger = structlog.get_logger(__name__)

ControlPlaneUowFromSession = Callable[[AsyncSession], IpControlPlaneUnitOfWorkPort]
WorkflowUowFromSession = Callable[[AsyncSession], WorkflowUnitOfWorkPort]
ClockFn = Callable[[], datetime]

_TERMINAL_SPAWN_ERROR_CODES: frozenset[WorkflowErrorCode] = frozenset(
    {
        WorkflowErrorCode.DAG_VALIDATION_FAILED,
        WorkflowErrorCode.INVALID_STATE_TRANSITION,
        WorkflowErrorCode.STEP_HANDLER_NOT_FOUND,
        WorkflowErrorCode.VERSION_UNAVAILABLE,
        WorkflowErrorCode.CODEC_ERROR,
    }
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _unwrap_staged_or_raise(
    staged_res: Result[StageOutboundIntentResult, IpError],
) -> StageOutboundIntentResult:
    if staged_res.is_ok and staged_res.value is not None:
        return staged_res.value
    err = staged_res.unwrap_err()
    if err.disposition is FailureDisposition.RETRY:
        raise RetryablePortError(
            err.message,
            error_code=HandlerPortErrorCode.CONNECTION_ERROR,
        )
    raise ValueError(err.message)


def _build_safe_target_url(base_url: str, path: str) -> str:
    """Combines `base_url` with relative `path`, rejecting any scheme or host origin escape."""
    base_parts = urlsplit(base_url.strip())
    if base_parts.scheme not in ("http", "https") or not base_parts.netloc:
        raise ValueError(f"Configured base_url '{base_url}' must include http(s) scheme and host.")
    raw_path = path.strip()
    # Reject explicit scheme or protocol-relative paths before joining so credentials can never leak.
    if "://" in raw_path or raw_path.startswith("//"):
        raise ValueError(f"Target path '{path}' cannot override configured origin '{base_url}'.")
    joined = urljoin(base_url.rstrip("/") + "/", raw_path.lstrip("/"))
    joined_parts = urlsplit(joined)
    if joined_parts.scheme != base_parts.scheme or joined_parts.netloc != base_parts.netloc:
        raise ValueError(f"Target URL '{joined}' deviates from configured origin '{base_url}'.")
    return joined


def _extract_retry_after(
    headers: httpx.Headers, *, now: datetime | None = None
) -> timedelta | None:
    seconds = parse_retry_after_seconds({str(k): str(v) for k, v in headers.items()}, now=now)
    return timedelta(seconds=seconds) if seconds is not None else None


def _extract_external_id(response: httpx.Response) -> str | None:
    try:
        parsed = response.json()
    except ValueError:
        return None
    if isinstance(parsed, dict):
        for key in ("id", "external_id", "job_id", "Id", "ID"):
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, int) and not isinstance(val, bool):
                return str(val)
    return None


def _enforce_synced_connection_guards(
    *,
    runtime_config_registry: IpRuntimeConfigRegistryPort | None,
    tenant_id: str,
    connection_id: str,
) -> None:
    if runtime_config_registry is None:
        return
    policy = runtime_config_registry.get_connection_policy(
        tenant_id=tenant_id,
        connection_id=connection_id,
    )
    if policy is not None and not policy.is_enabled:
        raise ValueError(f"Connection '{connection_id}' is disabled by ConnectionPolicy.")
    meta = runtime_config_registry.get_connection(
        tenant_id=tenant_id,
        connection_id=connection_id,
    )
    if meta is not None and meta.status is ConnectionStatus.DEACTIVATED:
        raise ValueError(f"Connection '{connection_id}' is deactivated.")
    if meta is not None and meta.status is ConnectionStatus.PENDING_AUTH:
        raise ValueError(f"Connection '{connection_id}' is pending authentication.")


class ConnectionCredentialsResolverPort(Protocol):
    """Port resolving and optionally rotating connection credentials for L5 delivery adapters."""

    async def resolve(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
        stale_access_token: str | None = None,
    ) -> ResolvedConnectionCredentialsDTO: ...


class _ControlPlaneCredentialsResolver:
    """Default Control-Plane-backed ConnectionCredentialsResolverPort implementation."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort | None,
        cp_uow_factory: ControlPlaneUowFromSession | None,
        cipher: CipherPort | None,
        token_refresh_lock: TokenRefreshLockPort | None,
        token_refresher: OAuth2TokenRefresherPort | None,
    ) -> None:
        self._db_router = db_router
        self._cp_uow_factory = cp_uow_factory
        self._cipher = cipher
        self._token_refresh_lock = token_refresh_lock
        self._token_refresher = token_refresher

    async def resolve(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
        stale_access_token: str | None = None,
    ) -> ResolvedConnectionCredentialsDTO:
        return await _resolve_connection_credentials(
            tenant_id=tenant_id,
            connection_id=connection_id,
            db_router=self._db_router,
            cp_uow_factory=self._cp_uow_factory,
            cipher=self._cipher,
            token_refresh_lock=self._token_refresh_lock,
            token_refresher=self._token_refresher,
            refresh_policy=refresh_policy,
            stale_access_token=stale_access_token,
        )


async def _resolve_connection_credentials(
    *,
    tenant_id: str,
    connection_id: str,
    db_router: DatabaseRouterPort | None,
    cp_uow_factory: ControlPlaneUowFromSession | None,
    cipher: CipherPort | None,
    token_refresh_lock: TokenRefreshLockPort | None,
    token_refresher: OAuth2TokenRefresherPort | None,
    refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
    stale_access_token: str | None = None,
) -> ResolvedConnectionCredentialsDTO:
    if db_router is None or cp_uow_factory is None or cipher is None:
        raise ValueError(
            "Connection credential resolution requires db_router, cp_uow_factory, and cipher."
        )
    async with db_router.global_session_scope() as global_session:
        cp_uow = cp_uow_factory(global_session)
        token_mgr = TokenManagerService(
            control_plane_uow=cp_uow,
            cipher=cipher,
            lock_port=token_refresh_lock,
            token_refresher=token_refresher,
        )
        res = await token_mgr.get_valid_credentials(
            GetValidCredentialsCommand(
                tenant_id=tenant_id,
                connection_id=connection_id,
                refresh_policy=refresh_policy,
                stale_access_token=stale_access_token,
            )
        )
        if res.is_err or res.value is None:
            err = res.error
            if err is not None and err.disposition is FailureDisposition.RETRY:
                raise RetryablePortError(
                    err.message,
                    error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                )
            raise ValueError(
                err.message
                if err is not None
                else f"Failed to resolve connection '{connection_id}'."
            )
        return res.value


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
        clock: ClockFn = _utc_now,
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


class _EntityMapGemReaderAdapter(AsyncGemReaderPort):
    """Read-only GEM crosswalk resolver scoped to the tenant and target connection."""

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        payload: JsonDict,
        dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._scope = scope
        self._payload = payload
        self._dp_uow_provider = dp_uow_provider

    async def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
    ) -> str | None:
        resolved_source = resolve_gem_source_connection_id(source_connection_id, self._payload)
        if not resolved_source:
            raise ValueError(
                f"GemReader.get_id('{entity}', '{source_id}') requires a non-empty source_connection_id."
            )
        dest_conn = (self._scope.resource_scope_id or "").strip() or None
        shard_res = await self._dp_uow_provider.resolve_shard_info(self._scope.tenant_id)
        if shard_res.is_err:
            raise RetryablePortError(
                f"Shard resolution failed for GEM lookup: {shard_res.unwrap_err().message}",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            )
        shard_id, shard_dsn = shard_res.unwrap()
        async with self._dp_uow_provider.get_data_plane_uow(
            self._scope.tenant_id, shard_id, shard_dsn
        ) as uow:
            if dest_conn is not None:
                entry = await uow.entity_maps.get_by_source_and_dest(
                    tenant_id=self._scope.tenant_id,
                    entity_domain=entity,
                    source_connection_id=resolved_source,
                    source_entity_id=source_id,
                    dest_connection_id=dest_conn,
                )
            else:
                entry = await uow.entity_maps.get_by_source(
                    tenant_id=self._scope.tenant_id,
                    entity_domain=entity,
                    source_connection_id=resolved_source,
                    source_entity_id=source_id,
                )
            if (
                entry is None
                or entry.match_status is GemMatchStatus.UNMATCHED
                or entry.dest_entity_id is None
            ):
                return None
            return entry.dest_entity_id.strip() or None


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
        resolved_conn = (connection_id or self._scope.resource_scope_id or "").strip()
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


def _serialize_request_audit_payload(
    body: JsonValue | str | bytes | None,
) -> tuple[bytes, JsonDict | None]:
    if body is None:
        return b"", None
    if isinstance(body, bytes):
        try:
            decoded = json.loads(body.decode("utf-8"))
            if isinstance(decoded, dict):
                return body, dict(decoded)
            return body, {"payload": decoded}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body, {"raw_text": body.decode("utf-8", errors="replace")}
    if isinstance(body, str):
        raw_bytes = body.encode("utf-8")
        try:
            decoded = json.loads(body)
            if isinstance(decoded, dict):
                return raw_bytes, dict(decoded)
            return raw_bytes, {"payload": decoded}
        except json.JSONDecodeError:
            return raw_bytes, {"raw_text": body}
    raw_bytes = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if isinstance(body, dict):
        return raw_bytes, dict(body)
    return raw_bytes, {"payload": body}


def _parse_response_audit_payload(response: httpx.Response) -> tuple[bytes, JsonDict | None]:
    raw_bytes = response.content or b""
    if not raw_bytes:
        return b"", None
    try:
        parsed = response.json()
        if isinstance(parsed, dict):
            return raw_bytes, dict(parsed)
        return raw_bytes, {"payload": parsed}
    except (ValueError, UnicodeDecodeError):
        return raw_bytes, {"raw_text": raw_bytes.decode("utf-8", errors="replace")}


def _resolve_http_write_operation(method: str) -> str:
    upper = method.strip().upper()
    if upper in ("GET", "HEAD", "OPTIONS"):
        return HttpWriteOperation.READ.value
    if upper in ("PUT", "PATCH"):
        return HttpWriteOperation.UPSERT.value
    if upper == "DELETE":
        return HttpWriteOperation.DELETE.value
    return HttpWriteOperation.CREATE.value


def _split_http_body(
    body: JsonValue | str | bytes | None,
) -> tuple[bytes | None, JsonValue | None]:
    if isinstance(body, bytes):
        return body, None
    if isinstance(body, str):
        return body.encode("utf-8"), None
    if body is not None:
        return None, body
    return None, None


def _next_scoped_idempotency_key(
    scope: HandlerExecutionScope,
    seq: int,
) -> str:
    base_key = scope.idempotency_key.strip() or f"{scope.run_id}:{scope.step_run_id}"
    return base_key if seq == 1 else f"{base_key}:{seq}"


class OutboundHttpDeliveryAdapter(AsyncHttpClientPort):
    """Layer-5 outbound HTTP delivery adapter delegating ledger orchestration to OutboundDeliveryLedgerService.

    1. Phase A: Short-circuit DELIVERED duplicates, reuse existing row on retry, or commit IN_FLIGHT
       before opening external network I/O.
    2. Phase B: Execute authenticated HTTP delivery with origin pinning, idempotency header injection,
       and transparent OAuth2 401 rotation (zero DB connection held open).
    3. Phase C: Commit DELIVERED / RATE_LIMITED / FAILED with response status, redacted headers,
       response body/S3 key, external ID, and latency without ever masking transport exceptions.
    """

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        http_client: AsyncShttpClient,
        auth_resolver: AuthStrategyResolverPort[HttpRequestAuthenticator],
        ledger: OutboundDeliveryLedgerService,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None,
        db_router: DatabaseRouterPort | None,
        cp_uow_factory: ControlPlaneUowFromSession | None,
        cipher: CipherPort | None,
        token_refresh_lock: TokenRefreshLockPort | None,
        token_refresher: OAuth2TokenRefresherPort | None,
        credentials_resolver: ConnectionCredentialsResolverPort | None = None,
        allow_private_ips: bool = False,
        clock: ClockFn = _utc_now,
    ) -> None:
        self._scope = scope
        self._http_client = http_client
        self._auth_resolver = auth_resolver
        self._ledger = ledger
        self._runtime_config_registry = runtime_config_registry
        self._credentials_resolver: ConnectionCredentialsResolverPort = (
            credentials_resolver
            or _ControlPlaneCredentialsResolver(
                db_router=db_router,
                cp_uow_factory=cp_uow_factory,
                cipher=cipher,
                token_refresh_lock=token_refresh_lock,
                token_refresher=token_refresher,
            )
        )
        self._allow_private_ips = allow_private_ips
        self._clock = clock
        self._request_seq = 0

    def _resolve_idempotency_key(self, headers: dict[str, str]) -> str:
        for key, val in headers.items():
            if key.lower() == DEFAULT_IDEMPOTENCY_HEADER.lower() and val.strip():
                return val.strip()
        self._request_seq += 1
        idempotency_key = _next_scoped_idempotency_key(self._scope, self._request_seq)
        headers[DEFAULT_IDEMPOTENCY_HEADER] = idempotency_key
        return idempotency_key

    async def _send_authenticated_request(
        self,
        *,
        target_conn_id: str,
        resolved: ResolvedConnectionCredentialsDTO,
        method: str,
        target_url: str,
        audited_target_url: str,
        headers: dict[str, str],
        params: dict[str, str] | None,
        raw_content: bytes | None,
        json_payload: JsonValue | None,
    ) -> httpx.Response:
        authenticator = self._auth_resolver.resolve(
            resolved.auth_type,
            resolved.credentials,
            allow_private_ips=self._allow_private_ips,
        )
        req = httpx.Request(
            method=method.upper(),
            url=target_url,
            headers=dict(headers),
            params=params,
            content=raw_content,
            json=json_payload,
        )
        req = authenticator.authenticate_request(req)
        url_without_query = str(req.url).split("?")[0]
        effective_params = dict(req.url.params) if req.url.params else None
        try:
            return await self._http_client.request(
                method=req.method,
                url=url_without_query,
                headers=dict(req.headers),
                params=effective_params,
                content=req.content,
            )
        except SsrfSecurityError as exc:
            raise ValueError(
                f"SSRF security violation for connection '{target_conn_id}' "
                f"({audited_target_url}): {type(exc).__name__}"
            ) from exc
        except (HttpTimeoutError, httpx.TimeoutException) as exc:
            raise RetryablePortError(
                f"HTTP request to '{target_conn_id}' ({audited_target_url}) "
                f"timed out ({type(exc).__name__}).",
                error_code=HandlerPortErrorCode.TIMEOUT,
            ) from exc
        except (HttpError, httpx.HTTPError) as exc:
            raise RetryablePortError(
                f"HTTP transport error for '{target_conn_id}' ({audited_target_url}) "
                f"({type(exc).__name__}).",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            ) from exc

    async def _send_with_oauth_retry(
        self,
        *,
        target_conn_id: str,
        resolved: ResolvedConnectionCredentialsDTO,
        method: str,
        target_url: str,
        audited_target_url: str,
        headers: dict[str, str],
        params: dict[str, str] | None,
        raw_content: bytes | None,
        json_payload: JsonValue | None,
    ) -> httpx.Response:
        response = await self._send_authenticated_request(
            target_conn_id=target_conn_id,
            resolved=resolved,
            method=method,
            target_url=target_url,
            audited_target_url=audited_target_url,
            headers=headers,
            params=params,
            raw_content=raw_content,
            json_payload=json_payload,
        )
        if response.status_code != 401 or resolved.auth_type not in (
            AuthType.OAUTH2,
            AuthType.OAUTH2_CLIENT_CREDENTIALS,
        ):
            return response

        logger.warning(
            "outbound_http_delivery.oauth_token_rotated",
            tenant_id=self._scope.tenant_id,
            trace_id=self._scope.trace_id,
            connection_id=target_conn_id,
            http_method=method.upper(),
        )
        stale_token = str(resolved.credentials.get("access_token") or "")
        rotated = await self._credentials_resolver.resolve(
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
            refresh_policy=TokenRefreshPolicy.FORCE_ROTATION,
            stale_access_token=stale_token or None,
        )
        return await self._send_authenticated_request(
            target_conn_id=target_conn_id,
            resolved=rotated,
            method=method,
            target_url=target_url,
            audited_target_url=audited_target_url,
            headers=headers,
            params=params,
            raw_content=raw_content,
            json_payload=json_payload,
        )

    async def _execute_request(
        self,
        *,
        method: str,
        path: str,
        body: JsonValue | str | bytes | None,
        headers: dict[str, str],
        params: dict[str, str] | None,
        connection_id: str | None,
    ) -> DeliveryResult:
        target_conn_id = (connection_id or self._scope.resource_scope_id or "").strip()
        if not target_conn_id:
            raise ValueError(
                "OutboundHttpDelivery requires a target connection_id on scope or request."
            )

        _enforce_synced_connection_guards(
            runtime_config_registry=self._runtime_config_registry,
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )

        resolved = await self._credentials_resolver.resolve(
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )
        base_url = str(
            resolved.public_config.get("base_url") or resolved.public_config.get("endpoint") or ""
        )
        if not base_url:
            raise ValueError(f"Connection '{target_conn_id}' has no configured base_url.")
        target_url = _build_safe_target_url(base_url, path)
        audited_target_url = redact_sensitive_query_params(target_url, params)

        effective_headers = dict(headers)
        idempotency_key = self._resolve_idempotency_key(effective_headers)
        raw_content, json_payload = _split_http_body(body)
        req_bytes, parsed_req_body = _serialize_request_audit_payload(body)

        # Phase A: Short TX #1 — idempotency short-circuit, retry reuse, or fresh IN_FLIGHT intent.
        staged = _unwrap_staged_or_raise(
            await self._ledger.stage_in_flight(
                StageOutboundIntentCommand(
                    tenant_id=self._scope.tenant_id,
                    connection_id=target_conn_id,
                    app_id=resolved.app_id,
                    stream_name=path.strip("/") or self._scope.handler_id,
                    target_url=audited_target_url,
                    http_method=method.upper(),
                    operation=_resolve_http_write_operation(method),
                    trace_id=self._scope.trace_id,
                    correlation_id=self._scope.correlation_id,
                    idempotency_key=idempotency_key,
                    attempt_number=self._scope.retry_count + 1,
                    request_headers=effective_headers,
                    request_bytes=req_bytes,
                    parsed_request_body=parsed_req_body,
                )
            )
        )
        if staged.short_circuited_delivery is not None:
            return staged.short_circuited_delivery

        # Phase B: External HTTP delivery with zero DB transaction held open.
        started_at = time.monotonic()
        try:
            response = await self._send_with_oauth_retry(
                target_conn_id=target_conn_id,
                resolved=resolved,
                method=method,
                target_url=target_url,
                audited_target_url=audited_target_url,
                headers=effective_headers,
                params=params,
                raw_content=raw_content,
                json_payload=json_payload,
            )
        except Exception as exc:
            duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
            logger.exception(
                "outbound_http_delivery.transport_failed",
                tenant_id=self._scope.tenant_id,
                trace_id=self._scope.trace_id,
                connection_id=target_conn_id,
                outbound_record_id=staged.record.id,
                duration_ms=duration_ms,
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

        # Phase C: Short TX #2 — persist received HTTP response and final delivery status.
        duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
        resp_bytes, parsed_resp_body = _parse_response_audit_payload(response)
        req_id = response.headers.get("X-Request-Id") or response.headers.get("x-request-id")
        return await self._ledger.record_http_outcome(
            RecordHttpDeliveryOutcomeCommand(
                record=staged.record,
                target_url=audited_target_url,
                status_code=response.status_code,
                response_headers={str(k): str(v) for k, v in response.headers.items()},
                response_bytes=resp_bytes,
                parsed_response_body=parsed_resp_body,
                duration_ms=duration_ms,
                external_record_id=_extract_external_id(response),
                retry_after=_extract_retry_after(response.headers, now=self._clock()),
                request_id=req_id,
                shard_info=staged.resolved_shard,
            )
        )

    async def upsert(self, path: str, body: JsonDict) -> DeliveryResult:
        return await self._execute_request(
            method="POST",
            path=path,
            body=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            params=None,
            connection_id=None,
        )

    async def send(self, request: JsonDict) -> DeliveryResult:
        method = str(request.get("method", "POST"))
        path = str(request.get("path", "/"))
        raw_headers = request.get("headers")
        headers = (
            {str(k): str(v) for k, v in raw_headers.items()}
            if isinstance(raw_headers, dict)
            else {}
        )
        raw_params = request.get("params")
        params = (
            {str(k): str(v) for k, v in raw_params.items()}
            if isinstance(raw_params, dict)
            else None
        )
        raw_conn = request.get("connection_id")
        conn_id = raw_conn.strip() if isinstance(raw_conn, str) and raw_conn.strip() else None
        return await self._execute_request(
            method=method,
            path=path,
            body=request.get("body"),
            headers=headers,
            params=params,
            connection_id=conn_id,
        )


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
    ) -> None:
        self._scope = scope
        self._ledger = ledger
        self._runtime_config_registry = runtime_config_registry
        self._credentials_resolver: ConnectionCredentialsResolverPort = (
            credentials_resolver
            or _ControlPlaneCredentialsResolver(
                db_router=db_router,
                cp_uow_factory=cp_uow_factory,
                cipher=cipher,
                token_refresh_lock=token_refresh_lock,
                token_refresher=token_refresher,
            )
        )
        self._kafka_connector = kafka_connector
        self._request_seq = 0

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
        target_conn_id = (self._scope.resource_scope_id or "").strip()
        if not target_conn_id:
            raise ValueError("OutboundKafkaDelivery requires a target connection_id on scope.")
        if self._kafka_connector is None:
            raise ValueError("OutboundKafkaDelivery requires a configured kafka_connector.")

        _enforce_synced_connection_guards(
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

        self._request_seq += 1
        idempotency_key = _next_scoped_idempotency_key(self._scope, self._request_seq)
        audit_body: JsonDict = {
            "topic": topic,
            "partition_key_field": partition_key_field,
            "record_count": len(commands),
        }
        req_bytes, parsed_req_body = _serialize_request_audit_payload(audit_body)

        # Phase A: Stage IN_FLIGHT intent (or short-circuit already DELIVERED batch).
        staged = _unwrap_staged_or_raise(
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
    ) -> None:
        self._scope = scope
        self._ledger = ledger
        self._runtime_config_registry = runtime_config_registry
        self._credentials_resolver: ConnectionCredentialsResolverPort = (
            credentials_resolver
            or _ControlPlaneCredentialsResolver(
                db_router=db_router,
                cp_uow_factory=cp_uow_factory,
                cipher=cipher,
                token_refresh_lock=token_refresh_lock,
                token_refresher=token_refresher,
            )
        )
        self._sftp_connector = sftp_connector
        self._request_seq = 0

    async def _resolve_target_credentials(self) -> tuple[str, ResolvedConnectionCredentialsDTO]:
        target_conn_id = (self._scope.resource_scope_id or "").strip()
        if not target_conn_id:
            raise ValueError("OutboundSftpDelivery requires a target connection_id on scope.")
        _enforce_synced_connection_guards(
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

        self._request_seq += 1
        idempotency_key = _next_scoped_idempotency_key(self._scope, self._request_seq)
        host = str(resolved.public_config.get("host") or target_conn_id)
        target_url = f"sftp://{host}/{filename.lstrip('/')}"
        req_bytes, parsed_req_body = _serialize_request_audit_payload(bundle)

        # Phase A: Stage IN_FLIGHT intent (or short-circuit already DELIVERED upload).
        staged = _unwrap_staged_or_raise(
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
    kafka_connector: DestinationConnectorPort | None = None,
    sftp_connector: SftpConnector | None = None,
    payload_storage: PayloadStoragePort | None = None,
    payload_blob_store: PayloadBlobStorePort | None = None,
    tiered_storage: TieredStoragePort | None = None,
    ledger: OutboundDeliveryLedgerService | None = None,
    allow_private_ips: bool = False,
    clock: ClockFn = _utc_now,
    http_client_factory: Callable[[HandlerExecutionScope], AsyncHttpClientPort] | None = None,
    kafka_producer_factory: Callable[[HandlerExecutionScope], AsyncKafkaProducerPort] | None = None,
    sftp_client_factory: Callable[[HandlerExecutionScope], AsyncSftpClientPort] | None = None,
    blob_storage_factory: Callable[[HandlerExecutionScope], AsyncBlobStoragePort] | None = None,
    job_spawner_factory: Callable[[HandlerExecutionScope], AsyncJobSpawnerPort] | None = None,
    gem_reader_factory: Callable[[HandlerExecutionScope], AsyncGemReaderPort] | None = None,
    replica_reader_factory: Callable[[HandlerExecutionScope], AsyncReplicaReaderPort] | None = None,
    notification_sender_factory: Callable[[HandlerExecutionScope], AsyncNotificationSenderPort]
    | None = None,
) -> ManagedHandlerPortsFactory:
    """Build a Composition-Root HandlerPortsFactory binding sync bridges to the active asyncio loop."""
    step_scheduler = WorkflowStepSchedulerService()
    resolved_auth_resolver = auth_resolver or AuthStrategyResolver()
    resolved_lock = token_refresh_lock or (
        SqlAlchemyTokenRefreshLockAdapter(db_router=db_router) if db_router is not None else None
    )
    resolved_refresher = token_refresher or OAuth2StrategyTokenRefresher(
        allow_private_ips=allow_private_ips
    )
    owned_http_client: AsyncShttpClient | None = None
    if http_client is None:
        owned_http_client = AsyncShttpClient(
            client=create_http_client(),
            backoff_handler=HttpBackoffHandler(max_retries=0),
            allow_private_ips=allow_private_ips,
            response_policy=PassThroughPolicy(),
        )
        shared_http_client = owned_http_client
    else:
        shared_http_client = http_client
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

        async_http = (
            http_client_factory(scope)
            if http_client_factory is not None
            else OutboundHttpDeliveryAdapter(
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
                allow_private_ips=allow_private_ips,
                clock=clock,
            )
        )
        async_kafka = (
            kafka_producer_factory(scope)
            if kafka_producer_factory is not None
            else OutboundKafkaDeliveryAdapter(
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
            )
        )
        async_sftp = (
            sftp_client_factory(scope)
            if sftp_client_factory is not None
            else OutboundSftpDeliveryAdapter(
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
            )
        )
        async_blobs = (
            blob_storage_factory(scope)
            if blob_storage_factory is not None
            else _PayloadBlobStorageAdapter(storage=payload_storage)
        )
        async_jobs = (
            job_spawner_factory(scope)
            if job_spawner_factory is not None
            else _WorkflowJobSpawnerAdapter(
                scope=scope,
                uow_factory_resolver=uow_factory_resolver,
                definition_registry=definition_registry,
                step_scheduler=step_scheduler,
                payload_blob_store=payload_blob_store,
                clock=clock,
            )
        )
        async_gem = (
            gem_reader_factory(scope)
            if gem_reader_factory is not None
            else _EntityMapGemReaderAdapter(
                scope=scope,
                payload=payload,
                dp_uow_provider=dp_uow_provider,
            )
        )
        async_replicas = (
            replica_reader_factory(scope)
            if replica_reader_factory is not None
            else _ReplicaReaderAdapter(
                scope=scope,
                replica_lookup=replica_lookup,
            )
        )
        async_notify = (
            notification_sender_factory(scope)
            if notification_sender_factory is not None
            else _NotificationSenderAdapter(
                scope=scope,
                notification_outbox=notification_outbox,
            )
        )

        return HandlerPorts(
            http=SyncHttpClientBridge(
                async_http,
                loop,
                timeout_seconds=timeout_seconds,
                cancel_event=cancel_event,
            ),
            gem=SyncGemReaderBridge(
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
        )

    return ManagedHandlerPortsFactory(
        _build_ports,
        owned_http_client=owned_http_client,
    )


__all__ = [
    "ClockFn",
    "ConnectionCredentialsResolverPort",
    "ControlPlaneUowFromSession",
    "ManagedHandlerPortsFactory",
    "OutboundHttpDeliveryAdapter",
    "OutboundKafkaDeliveryAdapter",
    "OutboundSftpDeliveryAdapter",
    "WorkflowUowFromSession",
    "create_ip_handler_ports_factory",
]
