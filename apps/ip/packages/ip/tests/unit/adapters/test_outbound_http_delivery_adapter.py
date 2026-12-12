"""Unit tests for Layer-5 Outbound Delivery Adapters and Two-Phase Outbound Intent Ledger."""

from __future__ import annotations

import contextlib
import copy
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from typing import cast

import httpx
import pytest
from ip.engine.adapters.outbound.auth.resolver import AuthStrategyResolver
from ip.engine.adapters.outbound.connectors.sftp_connector import SftpConnector
from ip.engine.adapters.outbound.stitches.ip_handler_ports_adapter import (
    ConnectionCredentialsResolverPort,
    EntityMapGemClientAdapter,
    OutboundHttpDeliveryAdapter,
    OutboundKafkaDeliveryAdapter,
    OutboundSftpDeliveryAdapter,
)
from ip.engine.application.use_cases.connections.token_manager_service import (
    ResolvedConnectionCredentialsDTO,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    SUCCESS_RETURN_LEG_POLICY,
    OutboundDeliveryLedgerService,
    StageOutboundIntentCommand,
)
from ip.engine.application.use_cases.stitch.gem_dependency_coordinator import (
    format_gem_lock_key,
    promote_or_create_gem_link,
)
from ip.engine.domain.connection.enums import AuthType
from ip.engine.domain.constants import (
    DEFAULT_MAX_CAUSATION_DEPTH,
    MAX_OUTBOUND_HTTP_METHOD_LENGTH,
    MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH,
    MAX_OUTBOUND_STREAM_NAME_LENGTH,
    MAX_OUTBOUND_TARGET_URL_LENGTH,
    REDACTED_SECRET_VALUE,
    RETURN_LEG_STREAM_SUFFIX,
)
from ip.engine.domain.dispatch.enums import (
    HttpWriteOperation,
    OutboundDispatchStatus,
    OutboundFailureCategory,
    TokenRefreshPolicy,
)
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.exceptions import Result, TenantShardNotFoundError
from ip.engine.domain.normalization.enums import GemMatchStatus
from ip.engine.domain.normalization.events import GemMappingResolvedEvent
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.replication.enums import IngestionMode
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.ports.outbound.connector_port import (
    DestinationConnectorPort,
    WriteRecordCommand,
    WriteResultDTO,
)
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.handler_ports import RetryablePortError
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort, TieredStorageResultDTO
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
from orchestration.domain.handler import HandlerExecutionScope
from seedwork.domain.types import JsonDict
from shttp import HttpClient as AsyncShttpClient
from shttp import HttpTimeoutError


class _RecordingOutboundRepo:
    def __init__(
        self,
        timeline: list[str],
        *,
        fail_save_on_status: OutboundDispatchStatus | None = None,
    ) -> None:
        self._timeline = timeline
        self._fail_save_on_status = fail_save_on_status
        self.records_by_id: dict[str, OutboundRecord] = {}
        self.records_by_idem: dict[tuple[str, str, str], OutboundRecord] = {}
        self.last_record: OutboundRecord | None = None

    async def save(self, record: OutboundRecord) -> None:
        if self._fail_save_on_status is not None and record.status is self._fail_save_on_status:
            raise RuntimeError("Simulated database outage during Phase C")
        snapshot = copy.deepcopy(record)
        self.last_record = snapshot
        self.records_by_id[record.id] = snapshot
        if record.idempotency_key:
            self.records_by_idem[
                (record.tenant_id, record.connection_id, record.idempotency_key)
            ] = snapshot
        self._timeline.append(f"db.save:{record.status.value}")

    async def save_fenced(
        self,
        record: OutboundRecord,
        *,
        expected_attempt_number: int,
        expected_status: str = OutboundDispatchStatus.IN_FLIGHT.value,
    ) -> bool:
        existing = self.records_by_id.get(record.id)
        if (
            existing is None
            or existing.tenant_id != record.tenant_id
            or existing.sent_at != record.sent_at
            or existing.attempt_number != expected_attempt_number
            or existing.status != expected_status
        ):
            record.clear_trace_events()
            record.clear_domain_events()
            return False
        await self.save(record)
        return True

    async def get_by_idempotency_key(
        self,
        tenant_id: str,
        connection_id: str,
        idempotency_key: str,
    ) -> OutboundRecord | None:
        existing = self.records_by_idem.get((tenant_id, connection_id, idempotency_key))
        return copy.deepcopy(existing) if existing is not None else None


class _RecordingInboundRepo:
    def __init__(self) -> None:
        self.batches: list[tuple[InboundRecord, ...]] = []

    async def save_batch(self, records: tuple[InboundRecord, ...]) -> None:
        self.batches.append(tuple(records))


class _RecordingQuarantineRepo:
    def __init__(self) -> None:
        self.saved: list[object] = []

    async def save(self, record: object) -> None:
        self.saved.append(record)


class _RecordingEntityMapRepo:
    def __init__(self) -> None:
        self.saved: list[GlobalEntityMap] = []
        self.emitted_events: list[object] = []

    async def save(self, entity_map: GlobalEntityMap) -> None:
        self.saved = [item for item in self.saved if item.id != entity_map.id]
        self.saved.append(entity_map)
        self.emitted_events.extend(entity_map.domain_events)

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        for item in self.saved:
            if (
                item.tenant_id == tenant_id
                and item.entity_domain == entity_domain
                and item.source_connection_id == source_connection_id
                and item.source_entity_id == source_entity_id
            ):
                return item
        return None

    async def get_by_source_and_dest(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str,
    ) -> GlobalEntityMap | None:
        for item in self.saved:
            if (
                item.tenant_id == tenant_id
                and item.entity_domain == entity_domain
                and item.source_connection_id == source_connection_id
                and item.source_entity_id == source_entity_id
                and item.dest_connection_id == dest_connection_id
            ):
                return item
        return None


class _RecordingDataPlaneUow:
    def __init__(
        self,
        repo: _RecordingOutboundRepo,
        inbound_repo: _RecordingInboundRepo,
        entity_map_repo: _RecordingEntityMapRepo,
        timeline: list[str],
        quarantine_repo: _RecordingQuarantineRepo | None = None,
    ) -> None:
        self.outbound_records = repo
        self.inbound_records = inbound_repo
        self.entity_maps = entity_map_repo
        self.quarantine_records = quarantine_repo or _RecordingQuarantineRepo()
        self._timeline = timeline
        self.acquired_locks: list[str] = []

    async def acquire_advisory_xact_lock(self, lock_key: str) -> None:
        self.acquired_locks.append(lock_key)

    async def commit(self) -> None:
        self._timeline.append("db.commit")


class _RecordingDataPlaneUowProvider:
    def __init__(
        self,
        timeline: list[str],
        *,
        fail_save_on_status: OutboundDispatchStatus | None = None,
    ) -> None:
        self._timeline = timeline
        self.repo = _RecordingOutboundRepo(timeline, fail_save_on_status=fail_save_on_status)
        self.inbound_repo = _RecordingInboundRepo()
        self.entity_map_repo = _RecordingEntityMapRepo()
        self.acquired_locks: list[str] = []
        self.active_tx_count = 0
        self.uow_open_count = 0

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        _ = tenant_id
        return Result.ok(("shard_01", "postgresql+asyncpg://localhost/shard_01"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (tenant_id, shard_id, shard_dsn)
        self.active_tx_count += 1
        self.uow_open_count += 1
        uow = _RecordingDataPlaneUow(
            self.repo,
            self.inbound_repo,
            self.entity_map_repo,
            self._timeline,
        )
        uow.acquired_locks = self.acquired_locks
        try:
            yield cast(IpDataPlaneUnitOfWorkPort, uow)
        finally:
            self.active_tx_count -= 1


class _FakeShttpClient:
    def __init__(
        self,
        *,
        timeline: list[str],
        uow_provider: _RecordingDataPlaneUowProvider,
        responses: list[httpx.Response] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._timeline = timeline
        self._uow_provider = uow_provider
        self._responses = list(responses or [])
        self._error = error
        self.call_count = 0
        self.active_tx_during_http: int | None = None
        self.captured_headers: list[dict[str, str]] = []

    async def request(
        self,
        *,
        method: str,
        url: str,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        _ = (method, url, params, content)
        self.call_count += 1
        self.active_tx_during_http = self._uow_provider.active_tx_count
        self.captured_headers.append({str(k): str(v) for k, v in (headers or {}).items()})
        self._timeline.append("http.send")
        if self._error is not None:
            raise self._error
        assert self._responses
        return self._responses.pop(0)


class _FakeConnector:
    def __init__(
        self,
        *,
        timeline: list[str],
        uow_provider: _RecordingDataPlaneUowProvider,
        result: WriteResultDTO,
    ) -> None:
        self._timeline = timeline
        self._uow_provider = uow_provider
        self._result = result
        self.active_tx_during_send: int | None = None

    async def write_record(
        self,
        stream_name: str,
        command: WriteRecordCommand,
        public_config: JsonDict,
        credentials: JsonDict,
        *,
        tenant_id: str = "",
        connection_id: str = "",
    ) -> WriteResultDTO:
        _ = (stream_name, command, public_config, credentials, tenant_id, connection_id)
        self.active_tx_during_send = self._uow_provider.active_tx_count
        self._timeline.append("connector.send")
        return self._result


def _make_scope(*, retry_count: int = 0) -> HandlerExecutionScope:
    return HandlerExecutionScope(
        tenant_id="ten_01",
        run_id="wfr_01",
        step_run_id="wfs_01",
        handler_id="workflow.sync_record_alpha",
        trace_id="ip_trc_01",
        correlation_id="REC-100",
        resource_scope_id="conn_target_sink",
        idempotency_key="idem_rec_100",
        retry_count=retry_count,
    )


def _make_resolved_target_credentials(
    *,
    app_id: str = "http",
    public_config: JsonDict | None = None,
) -> ResolvedConnectionCredentialsDTO:
    return ResolvedConnectionCredentialsDTO(
        tenant_id="ten_01",
        connection_id="conn_target_sink",
        app_id=app_id,
        auth_type=AuthType.NO_AUTH,
        public_config=public_config or {"base_url": "https://dest.example.com/api"},
        credentials={},
    )


class _FakeCredentialsResolver(ConnectionCredentialsResolverPort):
    def __init__(self, resolved: ResolvedConnectionCredentialsDTO) -> None:
        self._resolved = resolved

    async def resolve(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
        stale_access_token: str | None = None,
    ) -> ResolvedConnectionCredentialsDTO:
        _ = (tenant_id, connection_id, refresh_policy, stale_access_token)
        return self._resolved


def _build_http_adapter(
    *,
    uow_provider: _RecordingDataPlaneUowProvider,
    fake_http: _FakeShttpClient,
    retry_count: int = 0,
    fixed_now: datetime | None = None,
    tiered_storage: TieredStoragePort | None = None,
    credentials_resolver: ConnectionCredentialsResolverPort | None = None,
) -> OutboundHttpDeliveryAdapter:
    clock = (lambda: fixed_now) if fixed_now is not None else (lambda: datetime.now(UTC))
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider),
        tiered_storage=tiered_storage,
        clock=clock,
    )
    return OutboundHttpDeliveryAdapter(
        scope=_make_scope(retry_count=retry_count),
        http_client=cast(AsyncShttpClient, fake_http),
        auth_resolver=AuthStrategyResolver(),
        ledger=ledger,
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        credentials_resolver=credentials_resolver,
        clock=clock,
    )


def test_create_in_flight_records_redacted_intent_without_outbox_event() -> None:
    fixed_time = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
    long_stream = "s" * (MAX_OUTBOUND_STREAM_NAME_LENGTH + 40)
    long_url = "https://dest.example.com/" + ("p" * (MAX_OUTBOUND_TARGET_URL_LENGTH + 40))
    long_idem = "k" * (MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH + 40)
    long_method = "M" * (MAX_OUTBOUND_HTTP_METHOD_LENGTH + 10)

    record = OutboundRecord.create_in_flight(
        tenant_id="ten_01",
        connection_id="conn_target_sink",
        app_id="http",
        stream_name=long_stream,
        target_url=long_url,
        http_method=long_method,
        payload_bytes=b'{"record_id":"REC-01"}',
        is_inlined=True,
        trace_id="ip_trc_01",
        idempotency_key=long_idem,
        request_headers={"Authorization": "Bearer secret-token", "X-Custom": "ok"},
        request_body={"record_id": "REC-01"},
        sent_at=fixed_time,
    )

    assert record.status == OutboundDispatchStatus.IN_FLIGHT
    assert record.sent_at == fixed_time
    assert len(record.stream_name) == MAX_OUTBOUND_STREAM_NAME_LENGTH
    assert len(record.target_url) == MAX_OUTBOUND_TARGET_URL_LENGTH
    assert record.idempotency_key is not None
    assert len(record.idempotency_key) == MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH
    assert len(record.http_method) == MAX_OUTBOUND_HTTP_METHOD_LENGTH
    assert record.request_headers["Authorization"] == REDACTED_SECRET_VALUE
    assert record.request_headers["X-Custom"] == "ok"
    assert record.request_body == {"record_id": "REC-01"}
    assert len(record.request_sha256) == 64
    assert len(record.trace_events) == 1
    assert record.domain_events == []


@pytest.mark.asyncio
async def test_outbound_http_delivery_persists_intent_before_network_send() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    response = httpx.Response(
        status_code=200,
        json={"id": "EXT-DOC-991", "status": "POSTED"},
        headers={"X-Request-Id": "req_ext_991", "Set-Cookie": "sid=secret"},
    )
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[response],
    )

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    result = await adapter.upsert("/records", {"record_id": "REC-100", "amount": 42.5})

    assert timeline == [
        "db.save:IN_FLIGHT",
        "db.commit",
        "http.send",
        "db.save:DELIVERED",
        "db.commit",
    ]
    assert uow_provider.uow_open_count == 2  # Exactly 1 UoW for Phase A + 1 UoW for Phase C
    assert fake_http.active_tx_during_http == 0
    assert fake_http.captured_headers[0]["idempotency-key"] == "idem_rec_100"
    assert result.status_code == 200
    assert result.external_id == "EXT-DOC-991"
    assert result.metadata["request_id"] == "req_ext_991"
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert result.metadata["outbound_record_id"] == saved.id
    assert saved.status == OutboundDispatchStatus.DELIVERED
    assert saved.request_body == {"record_id": "REC-100", "amount": 42.5}
    assert saved.response_status_code == 200
    assert saved.response_body == {"id": "EXT-DOC-991", "status": "POSTED"}
    assert saved.response_headers is not None
    assert saved.response_headers["set-cookie"] == REDACTED_SECRET_VALUE
    assert saved.external_record_id == "EXT-DOC-991"
    assert saved.duration_ms is not None


@pytest.mark.asyncio
async def test_outbound_http_delivery_short_circuits_delivered_duplicate() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    existing = OutboundRecord.create_in_flight(
        tenant_id="ten_01",
        connection_id="conn_target_sink",
        app_id="http",
        stream_name="records",
        target_url="https://dest.example.com/api/records",
        http_method="POST",
        payload_bytes=b'{"record_id":"REC-100"}',
        is_inlined=True,
        trace_id="ip_trc_01",
        idempotency_key="idem_rec_100",
    )
    existing.mark_delivered(response_status_code=201, external_record_id="EXT-EXISTING-1")
    await uow_provider.repo.save(existing)
    timeline.clear()

    fake_http = _FakeShttpClient(timeline=timeline, uow_provider=uow_provider, responses=[])
    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        retry_count=1,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    result = await adapter.upsert("/records", {"record_id": "REC-100"})

    assert fake_http.call_count == 0
    assert result.status_code == 201
    assert result.external_id == "EXT-EXISTING-1"
    assert result.metadata["outbound_record_id"] == existing.id
    assert result.metadata["deduplicated"] is True


@pytest.mark.asyncio
async def test_outbound_http_delivery_reuses_record_on_retry() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[
            httpx.Response(
                status_code=429, json={"error": "slow_down"}, headers={"Retry-After": "15"}
            ),
            httpx.Response(status_code=200, json={"id": "EXT-RETRY-OK"}),
        ],
    )
    creds_resolver = _FakeCredentialsResolver(_make_resolved_target_credentials())

    attempt_one = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        retry_count=0,
        credentials_resolver=creds_resolver,
    )
    first_res = await attempt_one.upsert("/records", {"record_id": "REC-100"})
    first_record_id = first_res.metadata["outbound_record_id"]

    attempt_two = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        retry_count=1,
        credentials_resolver=creds_resolver,
    )
    second_res = await attempt_two.upsert("/records", {"record_id": "REC-100"})

    assert second_res.metadata["outbound_record_id"] == first_record_id
    assert len(uow_provider.repo.records_by_id) == 1
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.status == OutboundDispatchStatus.DELIVERED
    assert saved.attempt_number == 2
    assert saved.external_record_id == "EXT-RETRY-OK"


@pytest.mark.asyncio
async def test_outbound_http_delivery_assigns_distinct_idempotency_keys_per_call() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[
            httpx.Response(status_code=200, json={"id": "EXT-1"}),
            httpx.Response(status_code=200, json={"id": "EXT-2"}),
        ],
    )

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    await adapter.upsert("/records", {"record_id": "REC-1"})
    await adapter.upsert("/records", {"record_id": "REC-2"})

    assert fake_http.captured_headers[0]["idempotency-key"] == "idem_rec_100"
    assert fake_http.captured_headers[1]["idempotency-key"] == "idem_rec_100:2"
    assert len(uow_provider.repo.records_by_id) == 2


@pytest.mark.asyncio
async def test_outbound_http_delivery_maps_get_to_read_with_redacted_query() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[httpx.Response(status_code=200, json={"items": []})],
    )

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    await adapter.send(
        {
            "method": "GET",
            "path": "/records",
            "params": {"status": "open", "api_key": "super-secret-value"},
        }
    )

    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.operation == HttpWriteOperation.READ.value
    assert "status=open" in saved.target_url
    assert "super-secret-value" not in saved.target_url
    assert "api_key=" in saved.target_url


@pytest.mark.asyncio
async def test_outbound_http_delivery_records_rate_limited_response() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[
            httpx.Response(
                status_code=429,
                json={"error": "rate_limit_exceeded"},
                headers={"Retry-After": "30"},
            )
        ],
    )

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    result = await adapter.upsert("/records", {"record_id": "REC-100"})
    assert result.status_code == 429
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.status == OutboundDispatchStatus.RATE_LIMITED
    assert saved.failure_category == OutboundFailureCategory.RATE_LIMITED.value
    assert saved.retry_after_seconds == 30
    assert saved.response_body == {"error": "rate_limit_exceeded"}


@pytest.mark.asyncio
async def test_outbound_http_delivery_records_failed_transport_timeout() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        error=HttpTimeoutError("Destination HTTP read timed out"),
    )

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    with pytest.raises(RetryablePortError):
        await adapter.upsert("/records", {"record_id": "REC-100"})

    assert timeline == [
        "db.save:IN_FLIGHT",
        "db.commit",
        "http.send",
        "db.save:FAILED",
        "db.commit",
    ]
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.status == OutboundDispatchStatus.FAILED
    assert saved.failure_category == OutboundFailureCategory.TRANSIENT.value
    assert saved.error_message is not None
    assert "timed out" in saved.error_message


@pytest.mark.asyncio
async def test_outbound_http_delivery_preserves_transport_error_on_phase_c_db_failure() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(
        timeline, fail_save_on_status=OutboundDispatchStatus.FAILED
    )
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        error=HttpTimeoutError("Original timeout error"),
    )

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    with pytest.raises(RetryablePortError, match=r"timed out \(HttpTimeoutError\)"):
        await adapter.upsert("/records", {"record_id": "REC-100"})


@pytest.mark.asyncio
async def test_outbound_kafka_delivery_persists_two_phase_outbound_record() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_connector = _FakeConnector(
        timeline=timeline,
        uow_provider=uow_provider,
        result=WriteResultDTO(record_id="REC-1", success=True, destination_id="offset:42"),
    )

    adapter = OutboundKafkaDeliveryAdapter(
        scope=_make_scope(),
        ledger=OutboundDeliveryLedgerService(
            dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider),
        ),
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        kafka_connector=cast(DestinationConnectorPort, fake_connector),
        credentials_resolver=_FakeCredentialsResolver(
            _make_resolved_target_credentials(app_id="kafka", public_config={"brokers": "k:9092"})
        ),
    )

    result = await adapter.publish_batch(
        topic="events.alpha",
        partition_key_field="record_id",
        records=[{"record_id": "REC-1", "value": 10}],
    )

    assert timeline == [
        "db.save:IN_FLIGHT",
        "db.commit",
        "connector.send",
        "db.save:DELIVERED",
        "db.commit",
    ]
    assert fake_connector.active_tx_during_send == 0
    assert result.status_code == 200
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.target_url == "kafka://events.alpha"
    assert saved.http_method == "PUBLISH"
    assert saved.status == OutboundDispatchStatus.DELIVERED
    assert saved.response_body == {"published_count": 1, "topic": "events.alpha"}


@pytest.mark.asyncio
async def test_outbound_sftp_delivery_persists_two_phase_outbound_record() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_connector = _FakeConnector(
        timeline=timeline,
        uow_provider=uow_provider,
        result=WriteResultDTO(
            record_id="batch_01.csv", success=True, destination_id="/out/batch_01.csv"
        ),
    )

    adapter = OutboundSftpDeliveryAdapter(
        scope=_make_scope(),
        ledger=OutboundDeliveryLedgerService(
            dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider),
        ),
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        sftp_connector=cast(SftpConnector, fake_connector),
        credentials_resolver=_FakeCredentialsResolver(
            _make_resolved_target_credentials(
                app_id="sftp", public_config={"host": "sftp.example.com"}
            )
        ),
    )

    result = await adapter.upload({"filename": "batch_01.csv", "rows": 5})

    assert timeline == [
        "db.save:IN_FLIGHT",
        "db.commit",
        "connector.send",
        "db.save:DELIVERED",
        "db.commit",
    ]
    assert fake_connector.active_tx_during_send == 0
    assert result.status_code == 200
    assert result.external_id == "/out/batch_01.csv"
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.target_url == "sftp://sftp.example.com/batch_01.csv"
    assert saved.http_method == "UPLOAD"
    assert saved.status == OutboundDispatchStatus.DELIVERED
    assert saved.external_record_id == "/out/batch_01.csv"


@pytest.mark.asyncio
async def test_outbound_http_delivery_rejects_concurrent_in_flight_attempt() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    in_flight = OutboundRecord.create_in_flight(
        tenant_id="ten_01",
        connection_id="conn_target_sink",
        app_id="http",
        stream_name="records",
        target_url="https://dest.example.com/api/records",
        http_method="POST",
        payload_bytes=b'{"record_id":"REC-100"}',
        is_inlined=True,
        trace_id="ip_trc_01",
        idempotency_key="idem_rec_100",
    )
    await uow_provider.repo.save(in_flight)
    timeline.clear()

    fake_http = _FakeShttpClient(timeline=timeline, uow_provider=uow_provider, responses=[])

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        retry_count=0,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    with pytest.raises(RetryablePortError):
        await adapter.upsert("/records", {"record_id": "REC-100"})
    assert fake_http.call_count == 0


@pytest.mark.asyncio
async def test_outbound_http_delivery_schedules_retry_on_server_503() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[httpx.Response(status_code=503, json={"error": "upstream_unavailable"})],
    )

    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        retry_count=0,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    result = await adapter.upsert("/records", {"record_id": "REC-503"})

    assert result.status_code == 503
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.status == OutboundDispatchStatus.RETRY_SCHEDULED
    assert saved.attempt_number == 2


class _RecordingTieredStorage(TieredStoragePort):
    def __init__(
        self,
        *,
        uow_provider: _RecordingDataPlaneUowProvider,
        on_store_hook: object | None = None,
        threshold_bytes: int = 65536,
    ) -> None:
        self._uow_provider = uow_provider
        self._on_store_hook = on_store_hook
        self._threshold_bytes = threshold_bytes
        self.active_tx_during_store: list[int] = []
        self.store_calls = 0

    def should_offload(self, payload_size_bytes: int) -> bool:
        return payload_size_bytes >= self._threshold_bytes

    async def store(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        payload_bytes: bytes,
        parsed_payload: JsonDict | None = None,
    ) -> TieredStorageResultDTO:
        self.store_calls += 1
        self.active_tx_during_store.append(self._uow_provider.active_tx_count)
        if callable(self._on_store_hook):
            await self._on_store_hook()
        if self.should_offload(len(payload_bytes)):
            return TieredStorageResultDTO(
                is_inlined=False,
                raw_payload=None,
                s3_key=f"s3://ip-offload/{tenant_id}/{trace_id}/payload.json",
                payload_size_bytes=len(payload_bytes),
                payload_sha256="0" * 64,
            )
        return TieredStorageResultDTO(
            is_inlined=True,
            raw_payload=parsed_payload,
            s3_key=None,
            payload_size_bytes=len(payload_bytes),
            payload_sha256="0" * 64,
        )

    async def retrieve(self, s3_key: str) -> bytes | None:
        _ = s3_key
        return None


@pytest.mark.asyncio
async def test_outbound_ledger_offloads_large_payload_outside_db_transaction() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    tiered = _RecordingTieredStorage(uow_provider=uow_provider, threshold_bytes=65536)
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[httpx.Response(status_code=201, json={"id": "EXT-LARGE-1"})],
    )
    adapter = _build_http_adapter(
        uow_provider=uow_provider,
        fake_http=fake_http,
        tiered_storage=tiered,
        credentials_resolver=_FakeCredentialsResolver(_make_resolved_target_credentials()),
    )
    large_blob = "X" * 70000

    result = await adapter.upsert("/records", {"record_id": "REC-BIG", "blob": large_blob})

    assert result.status_code == 201
    assert result.external_id == "EXT-LARGE-1"
    assert tiered.store_calls >= 1
    assert tiered.active_tx_during_store[0] == 0
    saved = uow_provider.repo.last_record
    assert saved is not None
    assert saved.request_s3_key is not None
    assert saved.request_body is None


@pytest.mark.asyncio
async def test_outbound_ledger_large_payload_tx2_recheck_short_circuits_concurrent_delivery() -> (
    None
):
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)

    async def _simulate_concurrent_delivery() -> None:
        concurrent_record = OutboundRecord.create_in_flight(
            tenant_id="ten_01",
            connection_id="conn_target_sink",
            app_id="http",
            stream_name="records",
            target_url="https://dest.example.com/api/records",
            http_method="POST",
            payload_bytes=b'{"record_id":"REC-RACE"}',
            is_inlined=True,
            trace_id="ip_trc_other",
            idempotency_key="idem_race_large",
        )
        concurrent_record.mark_delivered(
            response_status_code=200,
            external_record_id="EXT-WINNER-99",
            duration_ms=12,
        )
        await uow_provider.repo.save(concurrent_record)

    tiered = _RecordingTieredStorage(
        uow_provider=uow_provider,
        on_store_hook=_simulate_concurrent_delivery,
        threshold_bytes=65536,
    )
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider),
        tiered_storage=tiered,
    )
    large_bytes = ("{" + '"blob":"' + ("Z" * 70000) + '"}').encode("utf-8")

    staged_res = await ledger.stage_in_flight(
        StageOutboundIntentCommand(
            tenant_id="ten_01",
            connection_id="conn_target_sink",
            app_id="http",
            stream_name="records",
            target_url="https://dest.example.com/api/records",
            http_method="POST",
            operation=HttpWriteOperation.CREATE.value,
            trace_id="ip_trc_01",
            correlation_id=None,
            idempotency_key="idem_race_large",
            attempt_number=1,
            request_headers={},
            request_bytes=large_bytes,
            parsed_request_body={"blob": "Z"},
        )
    )

    assert staged_res.is_ok
    staged = staged_res.unwrap()
    assert staged.was_deduplicated is True
    assert staged.short_circuited_delivery is not None
    assert staged.short_circuited_delivery.external_id == "EXT-WINNER-99"
    assert tiered.active_tx_during_store == [0]


class _StubDestinationConnector:
    def __init__(self, result: WriteResultDTO) -> None:
        self._result = result
        self.commands: list[tuple[str, WriteRecordCommand]] = []

    async def write_record(
        self,
        stream_name: str,
        command: WriteRecordCommand,
        public_config: JsonDict,
        credentials: JsonDict,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> WriteResultDTO:
        _ = (public_config, credentials, tenant_id, connection_id)
        self.commands.append((stream_name, command))
        return self._result


@pytest.mark.asyncio
async def test_outbound_http_delivery_routes_to_destination_connector_without_base_url() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider)
    )
    fake_http = _FakeShttpClient(timeline=timeline, uow_provider=uow_provider)
    stub_connector = _StubDestinationConnector(
        WriteResultDTO(
            success=True,
            record_id="SRC-42",
            destination_id="DEST-SIM-42",
            target_url="simulator://target_entity",
            response_status_code=200,
            response_body={"status": "ACCEPTED", "destination_id": "DEST-SIM-42"},
            duration_ms=7,
        )
    )
    creds = ResolvedConnectionCredentialsDTO(
        tenant_id="ten_01",
        connection_id="conn_target_sim",
        app_id="sandbox_target",
        auth_type=AuthType.NO_AUTH,
        public_config={},
        credentials={},
    )
    adapter = OutboundHttpDeliveryAdapter(
        scope=HandlerExecutionScope(
            tenant_id="ten_01",
            run_id="wf_run_01",
            step_run_id="wf_step_01",
            handler_id="ip.deliver_mapped_record",
            trace_id="ip_trc_sim",
            correlation_id="SRC-42",
            resource_scope_id="conn_target_sim",
            idempotency_key="idem_sim_42",
        ),
        http_client=cast(AsyncShttpClient, fake_http),
        auth_resolver=AuthStrategyResolver(),
        ledger=ledger,
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        credentials_resolver=_FakeCredentialsResolver(creds),
        connectors={"sandbox_target": cast(DestinationConnectorPort, stub_connector)},
        payload={"source_id": "SRC-42", "causation_depth": 0},
    )

    result = await adapter.upsert("/target_entity", {"serial": "SN-42", "value": 12.5})

    assert fake_http.call_count == 0
    assert len(stub_connector.commands) == 1
    assert stub_connector.commands[0][0] == "target_entity"
    assert stub_connector.commands[0][1].record_id == "SRC-42"
    assert result.status_code == 200
    assert result.external_id == "DEST-SIM-42"
    assert result.response_body == {"status": "ACCEPTED", "destination_id": "DEST-SIM-42"}
    assert uow_provider.repo.last_record is not None
    assert uow_provider.repo.last_record.status is OutboundDispatchStatus.DELIVERED


@pytest.mark.asyncio
async def test_outbound_http_delivery_extracts_nested_external_id_via_response_id_path() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider)
    )
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[
            httpx.Response(
                201,
                json={"d": {"document_ref": "ERP-DOC-7788"}, "ok": True},
            )
        ],
    )
    creds = ResolvedConnectionCredentialsDTO(
        tenant_id="ten_01",
        connection_id="conn_target_erp",
        app_id="http",
        auth_type=AuthType.NO_AUTH,
        public_config={"base_url": "https://erp.example.com/odata"},
        credentials={},
    )
    adapter = OutboundHttpDeliveryAdapter(
        scope=HandlerExecutionScope(
            tenant_id="ten_01",
            run_id="wf_run_02",
            step_run_id="wf_step_02",
            handler_id="solution.sync_doc",
            trace_id="ip_trc_erp",
            correlation_id="SRC-77",
            resource_scope_id="conn_target_erp",
            idempotency_key="idem_erp_77",
        ),
        http_client=cast(AsyncShttpClient, fake_http),
        auth_resolver=AuthStrategyResolver(),
        ledger=ledger,
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        credentials_resolver=_FakeCredentialsResolver(creds),
    )

    result = await adapter.upsert(
        "/documents",
        {"doc_no": "77"},
        response_id_path="d.document_ref",
    )

    assert result.status_code == 201
    assert result.external_id == "ERP-DOC-7788"
    assert result.response_body == {"d": {"document_ref": "ERP-DOC-7788"}, "ok": True}


@pytest.mark.asyncio
async def test_outbound_http_delivery_persists_return_leg_inbound_record_incrementing_causation_depth() -> (
    None
):
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider)
    )
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[httpx.Response(200, json={"id": "EXT-RET-1"})],
    )
    creds = ResolvedConnectionCredentialsDTO(
        tenant_id="ten_01",
        connection_id="conn_target_sink",
        app_id="http",
        auth_type=AuthType.NO_AUTH,
        public_config={"base_url": "https://dest.example.com/api"},
        credentials={},
    )
    adapter = OutboundHttpDeliveryAdapter(
        scope=HandlerExecutionScope(
            tenant_id="ten_01",
            run_id="wf_run_03",
            step_run_id="wf_step_03",
            handler_id="ip.deliver_mapped_record",
            trace_id="ip_trc_ret",
            correlation_id="SRC-RET-1",
            resource_scope_id="conn_target_sink",
            idempotency_key="idem_ret_1",
        ),
        http_client=cast(AsyncShttpClient, fake_http),
        auth_resolver=AuthStrategyResolver(),
        ledger=ledger,
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        credentials_resolver=_FakeCredentialsResolver(creds),
        payload={"source_id": "SRC-RET-1", "causation_depth": 1},
        return_leg_policy=SUCCESS_RETURN_LEG_POLICY,
    )

    await adapter.upsert("/orders", {"code": "ORD-1"})

    assert len(uow_provider.inbound_repo.batches) == 1
    return_leg = uow_provider.inbound_repo.batches[0][0]
    assert return_leg.causation_depth == 2
    assert return_leg.stream_name == f"orders{RETURN_LEG_STREAM_SUFFIX}"
    assert return_leg.ingestion_mode is IngestionMode.RETURN_LEG_CALLBACK


@pytest.mark.asyncio
async def test_outbound_http_delivery_defaults_to_no_return_leg_emission() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider)
    )
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[httpx.Response(200, json={"id": "EXT-ONEWAY-1"})],
    )
    creds = ResolvedConnectionCredentialsDTO(
        tenant_id="ten_01",
        connection_id="conn_target_sink",
        app_id="http",
        auth_type=AuthType.NO_AUTH,
        public_config={"base_url": "https://dest.example.com/api"},
        credentials={},
    )
    adapter = OutboundHttpDeliveryAdapter(
        scope=HandlerExecutionScope(
            tenant_id="ten_01",
            run_id="wf_run_oneway",
            step_run_id="wf_step_oneway",
            handler_id="ip.deliver_mapped_record",
            trace_id="ip_trc_oneway",
            correlation_id="SRC-ONEWAY-1",
            resource_scope_id="conn_target_sink",
            idempotency_key="idem_oneway_1",
        ),
        http_client=cast(AsyncShttpClient, fake_http),
        auth_resolver=AuthStrategyResolver(),
        ledger=ledger,
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        credentials_resolver=_FakeCredentialsResolver(creds),
        payload={"source_id": "SRC-ONEWAY-1", "causation_depth": 0},
    )

    result = await adapter.upsert("/orders", {"code": "ORD-ONEWAY"})

    assert result.external_id == "EXT-ONEWAY-1"
    assert len(uow_provider.inbound_repo.batches) == 0


@pytest.mark.asyncio
async def test_outbound_http_delivery_suppresses_return_leg_at_max_causation_depth() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider)
    )
    fake_http = _FakeShttpClient(
        timeline=timeline,
        uow_provider=uow_provider,
        responses=[httpx.Response(200, json={"id": "EXT-LOOP-1"})],
    )
    creds = ResolvedConnectionCredentialsDTO(
        tenant_id="ten_01",
        connection_id="conn_target_sink",
        app_id="http",
        auth_type=AuthType.NO_AUTH,
        public_config={"base_url": "https://dest.example.com/api"},
        credentials={},
    )
    adapter = OutboundHttpDeliveryAdapter(
        scope=HandlerExecutionScope(
            tenant_id="ten_01",
            run_id="wf_run_04",
            step_run_id="wf_step_04",
            handler_id="ip.deliver_mapped_record",
            trace_id="ip_trc_loop",
            correlation_id="SRC-LOOP-1",
            resource_scope_id="conn_target_sink",
            idempotency_key="idem_loop_1",
        ),
        http_client=cast(AsyncShttpClient, fake_http),
        auth_resolver=AuthStrategyResolver(),
        ledger=ledger,
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        credentials_resolver=_FakeCredentialsResolver(creds),
        payload={"source_id": "SRC-LOOP-1", "causation_depth": DEFAULT_MAX_CAUSATION_DEPTH},
        max_causation_depth=DEFAULT_MAX_CAUSATION_DEPTH,
        return_leg_policy=SUCCESS_RETURN_LEG_POLICY,
    )

    result = await adapter.upsert("/orders", {"code": "ORD-LOOP"})

    assert result.external_id == "EXT-LOOP-1"
    assert len(uow_provider.inbound_repo.batches) == 0


@pytest.mark.asyncio
async def test_entity_map_gem_adapter_links_source_to_destination_promoting_unmatched_row() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    unmatched = GlobalEntityMap.create(
        tenant_id="ten_01",
        trace_id="ip_trc_src",
        entity_domain="canonical.record",
        canonical_id="ip_norm_101",
        source_connection_id="conn_src_a",
        source_entity_id="SRC-101",
        natural_key="NK-101",
    )
    await uow_provider.entity_map_repo.save(unmatched)

    gem_adapter = EntityMapGemClientAdapter(
        scope=HandlerExecutionScope(
            tenant_id="ten_01",
            run_id="wf_run_gem",
            step_run_id="wf_step_gem",
            handler_id="solution.custom_sync",
            trace_id="ip_trc_gem",
            resource_scope_id="conn_dest_b",
        ),
        payload={"source_connection_id": "conn_src_a"},
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider),
    )

    gem_id = await gem_adapter.link(
        "canonical.record",
        "SRC-101",
        "DEST-DOC-999",
    )

    assert gem_id == unmatched.id
    expected_lock = format_gem_lock_key(
        "ten_01", "canonical.record", "conn_src_a", "SRC-101", "conn_dest_b"
    )
    assert expected_lock in uow_provider.acquired_locks
    assert len(uow_provider.entity_map_repo.saved) == 1
    persisted = uow_provider.entity_map_repo.saved[0]
    assert persisted.canonical_id == "ip_norm_101"
    assert persisted.dest_connection_id == "conn_dest_b"
    assert persisted.dest_entity_id == "DEST-DOC-999"
    assert persisted.match_status is GemMatchStatus.AUTO_MATCHED
    assert any(
        isinstance(ev, GemMappingResolvedEvent)
        for ev in uow_provider.entity_map_repo.emitted_events
    )
    resolved_dest = await gem_adapter.get_id("canonical.record", "SRC-101")
    assert resolved_dest == "DEST-DOC-999"


@pytest.mark.asyncio
async def test_promote_or_create_gem_link_inherits_canonical_id_on_multi_target_fanout() -> None:
    repo = _RecordingEntityMapRepo()
    first_target = GlobalEntityMap.create(
        tenant_id="ten_01",
        trace_id="ip_trc_1",
        entity_domain="canonical.record",
        canonical_id="ip_norm_fanout_1",
        source_connection_id="conn_src_a",
        source_entity_id="SRC-500",
        dest_connection_id="conn_dest_1",
        dest_entity_id="DEST-1-500",
        natural_key="NK-500",
    )
    await repo.save(first_target)

    second_target = await promote_or_create_gem_link(
        cast(GlobalEntityMapRepositoryPort, repo),
        tenant_id="ten_01",
        entity_domain="canonical.record",
        source_connection_id="conn_src_a",
        source_entity_id="SRC-500",
        dest_connection_id="conn_dest_2",
        dest_entity_id="DEST-2-500",
        trace_id="ip_trc_2",
    )

    assert second_target.id != first_target.id
    assert second_target.canonical_id == "ip_norm_fanout_1"
    assert second_target.natural_key == "NK-500"
    assert second_target.dest_connection_id == "conn_dest_2"
    assert second_target.dest_entity_id == "DEST-2-500"


class _RotatingCredentialsResolver(ConnectionCredentialsResolverPort):
    def __init__(
        self,
        initial: ResolvedConnectionCredentialsDTO,
        rotated: ResolvedConnectionCredentialsDTO,
    ) -> None:
        self._initial = initial
        self._rotated = rotated
        self.policies: list[TokenRefreshPolicy] = []

    async def resolve(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
        stale_access_token: str | None = None,
    ) -> ResolvedConnectionCredentialsDTO:
        _ = (tenant_id, connection_id, stale_access_token)
        self.policies.append(refresh_policy)
        if refresh_policy is TokenRefreshPolicy.FORCE_ROTATION:
            return self._rotated
        return self._initial


class _SequencedDestinationConnector:
    def __init__(self, results: list[WriteResultDTO]) -> None:
        self._results = list(results)
        self.seen_tokens: list[str] = []

    async def write_record(
        self,
        stream_name: str,
        command: WriteRecordCommand,
        public_config: JsonDict,
        credentials: JsonDict,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> WriteResultDTO:
        _ = (stream_name, command, public_config, tenant_id, connection_id)
        self.seen_tokens.append(str(credentials.get("access_token") or ""))
        return self._results.pop(0)


@pytest.mark.asyncio
async def test_outbound_connector_delivery_rotates_oauth_token_on_401() -> None:
    timeline: list[str] = []
    uow_provider = _RecordingDataPlaneUowProvider(timeline)
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=cast(IpDataPlaneUnitOfWorkProviderPort, uow_provider)
    )
    fake_http = _FakeShttpClient(timeline=timeline, uow_provider=uow_provider)
    connector = _SequencedDestinationConnector(
        [
            WriteResultDTO(
                success=False,
                record_id="SRC-401",
                response_status_code=401,
                error_message="Expired token",
            ),
            WriteResultDTO(
                success=True,
                record_id="SRC-401",
                destination_id="DEST-401-OK",
                response_status_code=200,
                response_body={"destination_id": "DEST-401-OK"},
            ),
        ]
    )
    resolver = _RotatingCredentialsResolver(
        initial=ResolvedConnectionCredentialsDTO(
            tenant_id="ten_01",
            connection_id="conn_native_oauth",
            app_id="native_oauth",
            auth_type=AuthType.OAUTH2,
            public_config={},
            credentials={"access_token": "stale_tok"},
        ),
        rotated=ResolvedConnectionCredentialsDTO(
            tenant_id="ten_01",
            connection_id="conn_native_oauth",
            app_id="native_oauth",
            auth_type=AuthType.OAUTH2,
            public_config={},
            credentials={"access_token": "fresh_tok"},
        ),
    )
    adapter = OutboundHttpDeliveryAdapter(
        scope=HandlerExecutionScope(
            tenant_id="ten_01",
            run_id="wf_run_401",
            step_run_id="wf_step_401",
            handler_id="ip.deliver_mapped_record",
            trace_id="ip_trc_401",
            correlation_id="SRC-401",
            resource_scope_id="conn_native_oauth",
            idempotency_key="idem_401",
        ),
        http_client=cast(AsyncShttpClient, fake_http),
        auth_resolver=AuthStrategyResolver(),
        ledger=ledger,
        runtime_config_registry=None,
        db_router=None,
        cp_uow_factory=None,
        cipher=None,
        token_refresh_lock=None,
        token_refresher=None,
        credentials_resolver=resolver,
        connectors={"native_oauth": cast(DestinationConnectorPort, connector)},
    )

    result = await adapter.upsert("/records", {"code": "R-401"})

    assert result.status_code == 200
    assert result.external_id == "DEST-401-OK"
    assert connector.seen_tokens == ["stale_tok", "fresh_tok"]
    assert resolver.policies == [
        TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
        TokenRefreshPolicy.FORCE_ROTATION,
    ]
