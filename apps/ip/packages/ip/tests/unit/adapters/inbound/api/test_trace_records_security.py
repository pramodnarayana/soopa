"""Unit tests for Wave 1A/1B IP trace redaction, replay RBAC, record lookups, and sync state."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from fastapi import FastAPI
from helpers.pdp_fakes import wire_test_pdp_runtime
from helpers.worker_fakes import FakeDataPlaneUoW, FakeNormalizedRecordRepo, FakeTieredStorage
from httpx import ASGITransport, AsyncClient
from identity.domain.authorization import Capability
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_cancel_sync_run_use_case,
    get_effective_ucp_tenant_id,
    get_ip_data_plane_uow_provider,
    get_ip_stage_replay_processors,
    get_tiered_storage,
    require_flows_write,
    require_tenant_member,
)
from ip.engine.adapters.inbound.api.dtos.trace_dtos import (
    TraceProjectionPolicy,
    map_inbound_record_to_http,
    map_ip_trace_dto_to_http,
    map_outbound_record_to_http,
)
from ip.engine.adapters.inbound.api.routers.records_router import router as records_router
from ip.engine.adapters.inbound.api.routers.replay_router import router as replay_router
from ip.engine.adapters.inbound.api.routers.sync_runs_router import router as sync_runs_router
from ip.engine.adapters.inbound.api.routers.trace_router import router as trace_router
from ip.engine.application.responses import IpTraceDTO
from ip.engine.application.use_cases.records.get_record_use_cases import (
    GetNormalizedRecordQuery,
    GetNormalizedRecordUseCase,
    GetReplicaRecordQuery,
    GetReplicaRecordUseCase,
)
from ip.engine.application.use_cases.trace.get_ip_trace_use_case import (
    GetIpTraceQuery,
    GetIpTraceUseCase,
)
from ip.engine.domain.dispatch.enums import HttpWriteOperation, OutboundDispatchStatus
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.exceptions import IpErrorCode, Result, TenantShardNotFoundError
from ip.engine.domain.normalization.enums import NormalizationOutcome
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap, NormalizedRecord
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import IngestionMode, SyncMode, SyncRunKind, SyncRunStatus
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.domain.trace.enums import IpTraceStatus
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)


class _FakeProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(self, uow: FakeDataPlaneUoW) -> None:
        self._uow = uow

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        return Result.ok(("shard_01", "sqlite+aiosqlite:///:memory:"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self, tenant_id: str, shard_id: str, shard_dsn: str
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        yield self._uow


def _make_inbound() -> InboundRecord:
    return InboundRecord(
        id="inb_sec_01",
        tenant_id="ten_01",
        trace_id="trc_sec_01",
        correlation_id="corr_01",
        parent_trace_id=None,
        original_trace_id="trc_sec_01",
        replay_count=0,
        connection_id="conn_01",
        app_id="acme_source",
        stream_name="records_alpha",
        ingestion_mode=IngestionMode.PULL_INCREMENTAL,
        sync_run_id="srun_01",
        generation_id=1,
        external_event_id=None,
        request_headers={"Authorization": "Bearer top-secret"},
        request_body={"raw_secret": "do-not-leak"},
        request_s3_key="s3://bucket/inb.json",
        request_size_bytes=512,
        request_sha256="a" * 64,
        response_status_code=200,
        response_headers={"X-Internal-Host": "node-1"},
        response_body={"internal": True},
        response_s3_key="s3://bucket/inb_resp.json",
        duration_ms=25,
        received_at=datetime.now(UTC),
    )


def _make_outbound(
    *,
    record_id: str = "out_sec_01",
    status: OutboundDispatchStatus = OutboundDispatchStatus.DELIVERED,
    http_status: int | None = 200,
) -> OutboundRecord:
    return OutboundRecord(
        id=record_id,
        tenant_id="ten_01",
        trace_id="trc_sec_01",
        correlation_id="corr_01",
        parent_trace_id=None,
        original_trace_id="trc_sec_01",
        replay_count=0,
        connection_id="conn_dest",
        app_id="dest_erp",
        stream_name="records_alpha",
        operation=HttpWriteOperation.UPSERT,
        external_record_id="EXT-01",
        idempotency_key="idem-01",
        http_method="POST",
        target_url="https://dest.example/v1/items",
        request_headers={"X-Api-Key": "secret-outbound-key"},
        request_body={"payload": "sensitive"},
        request_s3_key="s3://bucket/out_req.json",
        request_size_bytes=256,
        request_sha256="b" * 64,
        response_status_code=http_status,
        response_headers={"X-Dest-Node": "dest-1"},
        response_body={"detail": "secret-resp"},
        response_s3_key="s3://bucket/out_resp.json",
        duration_ms=40,
        attempt_number=1,
        status=status,
        failure_category=None,
        retry_after_seconds=None,
        error_message=None,
        sent_at=datetime.now(UTC),
    )


def _make_replica() -> ReplicaRecord:
    now = datetime.now(UTC)
    return ReplicaRecord(
        id="rep_sec_01",
        tenant_id="ten_01",
        connection_id="conn_01",
        stream="records_alpha",
        record_key="PK-1",
        primary_key_values=("PK-1",),
        cursor_value=None,
        cursor_kind=None,
        data={"raw_field": "secret"},
        data_hash="h" * 64,
        version=1,
        generation_id=1,
        last_seen_generation=1,
        first_seen_at=now,
        extracted_at=now,
        updated_at=now,
        deleted_at=None,
        source_inbound_record_id="inb_sec_01",
        trace_id="trc_sec_01",
        correlation_id="corr_01",
        parent_trace_id=None,
        original_trace_id="trc_sec_01",
        replay_count=0,
    )


def test_inbound_http_mapper_strips_raw_wire_fields_when_disallowed() -> None:
    http_dto = map_inbound_record_to_http(_make_inbound(), include_raw_wire=False)

    assert http_dto.request_headers == {}
    assert http_dto.request_body is None
    assert http_dto.request_s3_key is None
    assert http_dto.response_headers is None
    assert http_dto.response_body is None
    assert http_dto.response_s3_key is None
    assert http_dto.request_size_bytes == 512


def test_outbound_http_mapper_strips_raw_wire_fields_when_disallowed() -> None:
    http_dto = map_outbound_record_to_http(_make_outbound(), include_raw_wire=False)

    assert http_dto.request_headers == {}
    assert http_dto.request_body is None
    assert http_dto.request_s3_key is None
    assert http_dto.response_headers is None
    assert http_dto.response_body is None
    assert http_dto.response_s3_key is None
    assert http_dto.response_status_code == 200


def test_trace_http_mapper_hides_replicas_when_raw_wire_disallowed() -> None:
    trace_dto = IpTraceDTO(
        trace_id="trc_sec_01",
        tenant_id="ten_01",
        correlation_id="corr_01",
        parent_trace_id=None,
        original_trace_id="trc_sec_01",
        replay_count=0,
        status=IpTraceStatus.DELIVERED,
        inbound_record=_make_inbound(),
        replica_records=(_make_replica(),),
        replica_rejections=(),
        canonical_refs=(),
        normalization_rejections=(),
        entity_mappings=(),
        stitch_routing_decisions=(),
        outbound_records=(_make_outbound(),),
        trace_events=(),
    )

    http_trace = map_ip_trace_dto_to_http(
        trace_dto,
        policy=TraceProjectionPolicy(can_read_raw=False, can_read_canonical=True),
    )

    assert http_trace.replica_records == []
    assert http_trace.inbound_record is not None
    assert http_trace.inbound_record.request_body is None
    assert http_trace.outbound_records[0].request_headers == {}


def test_derive_overall_status_prioritizes_failed_sync_run() -> None:
    sync_run = SyncRun.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        stream="records_alpha",
        kind=SyncRunKind.INCREMENTAL,
        generation_id=1,
        trace_id="trc_sec_01",
        correlation_id="corr_01",
    )
    sync_run.status = SyncRunStatus.FAILED

    status = GetIpTraceUseCase.derive_overall_status(
        outbound_records=[_make_outbound(status=OutboundDispatchStatus.DELIVERED, http_status=200)],
        normalization_rejections=[],
        canonical_refs=[],
        replica_rejections=[],
        replica_records=[],
        inbound_record=_make_inbound(),
        sync_runs=[sync_run],
    )

    assert status == IpTraceStatus.FAILED


def test_derive_overall_status_detects_earlier_failed_outbound() -> None:
    status = GetIpTraceUseCase.derive_overall_status(
        outbound_records=[
            _make_outbound(
                record_id="out_fail",
                status=OutboundDispatchStatus.FAILED,
                http_status=502,
            ),
            _make_outbound(
                record_id="out_ok",
                status=OutboundDispatchStatus.DELIVERED,
                http_status=200,
            ),
        ],
        normalization_rejections=[],
        canonical_refs=[],
        replica_rejections=[],
        replica_records=[],
        inbound_record=_make_inbound(),
    )

    assert status == IpTraceStatus.FAILED


def test_stream_sync_state_resets_count_on_new_generation() -> None:
    state = StreamSyncState.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        stream_name="records_alpha",
    )
    state.advance_checkpoint(
        new_cursor_value="2026-12-01T00:00:00Z", records_in_batch=50, generation_id=1
    )
    assert state.records_synced_count == 50

    state.advance_checkpoint(
        new_cursor_value="2026-12-02T00:00:00Z", records_in_batch=12, generation_id=2
    )
    assert state.latest_generation_id == 2
    assert state.records_synced_count == 12


def test_connection_entity_clears_canonical_type_on_empty_string() -> None:
    created = ConnectionEntity.try_create(
        tenant_id="ten_01",
        connection_id="conn_01",
        stream_name="records_alpha",
        sync_mode=SyncMode.INCREMENTAL,
        canonical_entity_type="records_alpha_v1",
    )
    assert created.is_ok
    entity = created.unwrap()
    assert entity.canonical_entity_type == "records_alpha_v1"

    entity.update_configuration(canonical_entity_type="")
    assert entity.canonical_entity_type is None


async def test_get_normalized_record_use_case_returns_not_found_for_missing_id() -> None:
    uow = FakeDataPlaneUoW()
    use_case = GetNormalizedRecordUseCase(_FakeProvider(uow))

    res = await use_case.execute(
        GetNormalizedRecordQuery(tenant_id="ten_01", record_id="norm_missing")
    )

    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.RECORD_NOT_FOUND


async def test_get_normalized_record_use_case_returns_existing_record() -> None:
    uow = FakeDataPlaneUoW()
    rec = NormalizedRecord.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        canonical_type="records_alpha",
        source_id="SRC-01",
        canonical_data={"code": "A1"},
        trace_id="trc_sec_01",
        correlation_id="corr_01",
    )
    await uow.normalized_records.save(rec)
    use_case = GetNormalizedRecordUseCase(_FakeProvider(uow))

    res = await use_case.execute(
        GetNormalizedRecordQuery(
            tenant_id="ten_01",
            record_id=rec.id,
            canonical_type="records_alpha",
        )
    )

    assert res.is_ok
    assert res.unwrap().id == rec.id


async def test_get_replica_record_use_case_returns_not_found_for_missing_id() -> None:
    uow = FakeDataPlaneUoW()
    use_case = GetReplicaRecordUseCase(_FakeProvider(uow))

    res = await use_case.execute(GetReplicaRecordQuery(tenant_id="ten_01", record_id="rep_missing"))

    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.RECORD_NOT_FOUND


async def test_replay_router_rejects_modify_retry_ingest_without_raw_read_capability() -> None:
    app = FastAPI()
    app.include_router(replay_router)
    uow = FakeDataPlaneUoW()
    identity = IdentityContext(
        subject="usr_operator",
        claims={"sub": "usr_operator"},
        tenant_id="ten_01",
        roles=("MEMBER",),
    )
    wire_test_pdp_runtime(
        app,
        user_id="usr_operator",
        tenant_id="ten_01",
        capabilities=(Capability.IP_FLOWS_WRITE.value,),
    )

    def _empty_processors() -> dict[str, object]:
        return {}

    app.dependency_overrides[get_ip_data_plane_uow_provider] = lambda: _FakeProvider(uow)
    app.dependency_overrides[get_ip_stage_replay_processors] = _empty_processors
    app.dependency_overrides[require_flows_write] = lambda: identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = lambda: "ten_01"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tenants/ten_01/ip/traces/trc_sec_01/modify-and-replay",
            json={
                "stage": "RETRY_INGEST",
                "modified_payload": {"amount": 42},
            },
        )

    assert response.status_code == 403


def test_outbound_record_mark_in_flight_attempt_preserves_sent_at_pk() -> None:
    record = _make_outbound(status=OutboundDispatchStatus.RETRY_SCHEDULED, http_status=503)
    original_sent_at = record.sent_at

    record.mark_in_flight_attempt(attempt_number=2)

    assert record.attempt_number == 2
    assert record.status == OutboundDispatchStatus.IN_FLIGHT
    assert record.sent_at == original_sent_at


def _make_identity(*capabilities: Capability) -> IdentityContext:
    return IdentityContext(
        subject="usr_rbac_test",
        claims={"sub": "usr_rbac_test"},
        tenant_id="ten_01",
        roles=(),
        capabilities={c.value for c in capabilities},
    )


async def test_replay_router_rejects_replay_without_flows_write_capability() -> None:
    app = FastAPI()
    app.include_router(replay_router)
    uow = FakeDataPlaneUoW()
    identity = _make_identity(Capability.IP_TRACES_READ)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(Capability.IP_TRACES_READ.value,),
    )

    def _identity() -> IdentityContext:
        return identity

    def _tenant() -> str:
        return "ten_01"

    def _provider() -> IpDataPlaneUnitOfWorkProviderPort:
        return _FakeProvider(uow)

    def _empty_processors() -> dict[str, object]:
        return {}

    app.dependency_overrides[require_tenant_member] = _identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = _tenant
    app.dependency_overrides[get_ip_data_plane_uow_provider] = _provider
    app.dependency_overrides[get_ip_stage_replay_processors] = _empty_processors

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tenants/ten_01/ip/traces/trc_sec_01/replay",
            json={"stage": "RETRY_DELIVERY"},
        )

    assert response.status_code == 403


async def test_trace_router_rejects_get_trace_without_traces_read_capability() -> None:
    app = FastAPI()
    app.include_router(trace_router)
    uow = FakeDataPlaneUoW()
    identity = _make_identity(Capability.IP_RECORDS_CANONICAL_READ)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(Capability.IP_RECORDS_CANONICAL_READ.value,),
    )

    def _identity() -> IdentityContext:
        return identity

    def _tenant() -> str:
        return "ten_01"

    def _provider() -> IpDataPlaneUnitOfWorkProviderPort:
        return _FakeProvider(uow)

    def _storage() -> FakeTieredStorage:
        return FakeTieredStorage()

    app.dependency_overrides[require_tenant_member] = _identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = _tenant
    app.dependency_overrides[get_ip_data_plane_uow_provider] = _provider
    app.dependency_overrides[get_tiered_storage] = _storage

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/traces/trc_sec_01")

    assert response.status_code == 403


async def test_trace_router_redacts_raw_wire_without_raw_read_capability() -> None:
    app = FastAPI()
    app.include_router(trace_router)
    uow = FakeDataPlaneUoW()
    await uow.inbound_records.save(_make_inbound())
    await uow.replica_records.save(_make_replica())
    await uow.outbound_records.save(_make_outbound())
    await uow.normalization_ledger.record_entry(
        NormalizationLedgerEntry.create(
            tenant_id="ten_01",
            replica_record_id="rep_sec_01",
            replica_version=1,
            normalizer_id="norm.records_alpha",
            produced_canonical_refs=(
                ProducedCanonicalRef(
                    canonical_type="records_alpha",
                    record_id="norm_sec_01",
                    source_id="PK-1",
                ),
            ),
            outcome=NormalizationOutcome.NORMALIZED,
            trace_id="trc_sec_01",
            correlation_id="corr_01",
        )
    )

    identity = _make_identity(
        Capability.IP_TRACES_READ,
        Capability.IP_RECORDS_CANONICAL_READ,
    )
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(
            Capability.IP_TRACES_READ.value,
            Capability.IP_RECORDS_CANONICAL_READ.value,
        ),
    )

    def _identity() -> IdentityContext:
        return identity

    def _tenant() -> str:
        return "ten_01"

    def _provider() -> IpDataPlaneUnitOfWorkProviderPort:
        return _FakeProvider(uow)

    def _storage() -> FakeTieredStorage:
        return FakeTieredStorage()

    app.dependency_overrides[require_tenant_member] = _identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = _tenant
    app.dependency_overrides[get_ip_data_plane_uow_provider] = _provider
    app.dependency_overrides[get_tiered_storage] = _storage

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/tenants/ten_01/ip/traces/trc_sec_01?hydrate_payloads=true"
        )

    assert response.status_code == 200
    body = response.json()
    assert body["replica_records"] == []
    assert body["inbound_record"]["request_body"] is None
    assert body["inbound_record"]["request_headers"] == {}
    assert body["outbound_records"][0]["request_headers"] == {}
    assert body["outbound_records"][0]["request_body"] is None
    assert "normalized_records" not in body
    assert len(body["canonical_refs"]) == 1
    assert body["canonical_refs"][0]["record_id"] == "norm_sec_01"


async def test_trace_router_redacts_entity_mappings_without_canonical_read_capability() -> None:
    app = FastAPI()
    app.include_router(trace_router)
    uow = FakeDataPlaneUoW()
    await uow.inbound_records.save(_make_inbound())
    await uow.entity_maps.save(
        GlobalEntityMap.create(
            tenant_id="ten_01",
            entity_domain="records_alpha",
            canonical_id="norm_sec_01",
            source_connection_id="conn_01",
            source_entity_id="PK-1",
            dest_connection_id="conn_dest",
            dest_entity_id="EXT-01",
            trace_id="trc_sec_01",
            correlation_id="corr_01",
        )
    )

    identity = _make_identity(Capability.IP_TRACES_READ)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(Capability.IP_TRACES_READ.value,),
    )

    def _identity() -> IdentityContext:
        return identity

    def _tenant() -> str:
        return "ten_01"

    def _provider() -> IpDataPlaneUnitOfWorkProviderPort:
        return _FakeProvider(uow)

    def _storage() -> FakeTieredStorage:
        return FakeTieredStorage()

    app.dependency_overrides[require_tenant_member] = _identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = _tenant
    app.dependency_overrides[get_ip_data_plane_uow_provider] = _provider
    app.dependency_overrides[get_tiered_storage] = _storage

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/traces/trc_sec_01")

    assert response.status_code == 200
    body = response.json()
    assert "normalized_records" not in body
    assert body["entity_mappings"] == []


async def test_get_ip_trace_use_case_never_queries_canonical_business_tables() -> None:
    class _ForbiddenCanonicalRepo(FakeNormalizedRecordRepo):
        async def get_by_trace_id(
            self,
            trace_id: str,
            tenant_id: str,
            *,
            canonical_types: object = None,
            limit: int | None = None,
        ) -> list[NormalizedRecord]:
            _ = (trace_id, tenant_id, canonical_types, limit)
            raise AssertionError("GetIpTraceUseCase must never query L3 canonical business tables")

    uow = FakeDataPlaneUoW(normalized_records=_ForbiddenCanonicalRepo())
    await uow.inbound_records.save(_make_inbound())
    await uow.normalization_ledger.record_entry(
        NormalizationLedgerEntry.create(
            tenant_id="ten_01",
            replica_record_id="rep_sec_01",
            replica_version=1,
            normalizer_id="norm.records_alpha",
            produced_canonical_refs=(
                ProducedCanonicalRef(
                    canonical_type="records_alpha",
                    record_id="norm_sec_01",
                    source_id="PK-1",
                ),
            ),
            outcome=NormalizationOutcome.NORMALIZED,
            trace_id="trc_sec_01",
            correlation_id="corr_01",
        )
    )

    use_case = GetIpTraceUseCase(_FakeProvider(uow))
    result = await use_case.execute(GetIpTraceQuery(tenant_id="ten_01", trace_id="trc_sec_01"))

    assert result.is_ok
    trace = result.unwrap()
    assert len(trace.canonical_refs) == 1
    assert trace.canonical_refs[0].record_id == "norm_sec_01"


async def test_records_router_rejects_replica_detail_without_raw_read_capability() -> None:
    app = FastAPI()
    app.include_router(records_router)
    uow = FakeDataPlaneUoW()
    await uow.replica_records.save(_make_replica())
    identity = _make_identity(Capability.IP_RECORDS_CANONICAL_READ)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(Capability.IP_RECORDS_CANONICAL_READ.value,),
    )

    def _identity() -> IdentityContext:
        return identity

    def _tenant() -> str:
        return "ten_01"

    def _provider() -> IpDataPlaneUnitOfWorkProviderPort:
        return _FakeProvider(uow)

    app.dependency_overrides[require_tenant_member] = _identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = _tenant
    app.dependency_overrides[get_ip_data_plane_uow_provider] = _provider

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/records/replica/rep_sec_01")

    assert response.status_code == 403


async def test_records_router_redacts_outbound_detail_without_raw_read_capability() -> None:
    app = FastAPI()
    app.include_router(records_router)
    uow = FakeDataPlaneUoW()
    await uow.outbound_records.save(_make_outbound())
    identity = _make_identity(Capability.IP_RECORDS_CANONICAL_READ)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(Capability.IP_RECORDS_CANONICAL_READ.value,),
    )

    def _identity() -> IdentityContext:
        return identity

    def _tenant() -> str:
        return "ten_01"

    def _provider() -> IpDataPlaneUnitOfWorkProviderPort:
        return _FakeProvider(uow)

    def _storage() -> FakeTieredStorage:
        return FakeTieredStorage()

    app.dependency_overrides[require_tenant_member] = _identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = _tenant
    app.dependency_overrides[get_ip_data_plane_uow_provider] = _provider
    app.dependency_overrides[get_tiered_storage] = _storage

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/tenants/ten_01/ip/records/outbound/out_sec_01?hydrate_payloads=true"
        )

    assert response.status_code == 200
    body = response.json()
    assert body["request_body"] is None
    assert body["request_headers"] == {}
    assert body["response_body"] is None
    assert body["response_status_code"] == 200


async def test_sync_runs_router_rejects_cancel_without_sync_trigger_capability() -> None:
    app = FastAPI()
    app.include_router(sync_runs_router)
    identity = _make_identity(Capability.IP_FLOWS_READ)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(Capability.IP_FLOWS_READ.value,),
    )

    def _identity() -> IdentityContext:
        return identity

    def _tenant() -> str:
        return "ten_01"

    def _unused_cancel_use_case() -> object:
        raise AssertionError("cancel use case must not run without sync trigger capability")

    app.dependency_overrides[require_tenant_member] = _identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = _tenant
    app.dependency_overrides[get_cancel_sync_run_use_case] = _unused_cancel_use_case

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tenants/ten_01/ip/connections/conn_01/sync-runs/srun_01/cancel",
            json={"reason": "operator stop"},
        )

    assert response.status_code == 403


async def test_trace_router_fails_closed_503_without_pdp_runtime() -> None:
    app = FastAPI()
    app.include_router(trace_router)
    uow = FakeDataPlaneUoW()
    identity = _make_identity(Capability.IP_TRACES_READ)
    app.dependency_overrides[require_tenant_member] = lambda: identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = lambda: "ten_01"
    app.dependency_overrides[get_ip_data_plane_uow_provider] = lambda: _FakeProvider(uow)
    app.dependency_overrides[get_tiered_storage] = lambda: FakeTieredStorage()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/traces/trc_sec_01")

    assert response.status_code == 503


async def test_replay_router_rejects_retry_stitch_without_canonical_read_capability() -> None:
    app = FastAPI()
    app.include_router(replay_router)
    uow = FakeDataPlaneUoW()
    identity = _make_identity(Capability.IP_FLOWS_WRITE)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(Capability.IP_FLOWS_WRITE.value,),
    )
    app.dependency_overrides[require_tenant_member] = lambda: identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = lambda: "ten_01"
    app.dependency_overrides[get_ip_data_plane_uow_provider] = lambda: _FakeProvider(uow)

    def _empty_processors() -> dict[str, object]:
        return {}

    app.dependency_overrides[get_ip_stage_replay_processors] = _empty_processors

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tenants/ten_01/ip/traces/trc_sec_01/replay",
            json={"stage": "RETRY_STITCH"},
        )

    assert response.status_code == 403


def test_trace_http_mapper_sanitizes_target_url_query_params() -> None:
    outbound = _make_outbound()
    outbound.target_url = "https://partner.example/v1/orders?api_key=secret-123#frag"
    http_outbound = map_outbound_record_to_http(outbound, include_raw_wire=False)
    assert http_outbound.target_url == "https://partner.example/v1/orders"
    assert "api_key" not in http_outbound.target_url


def test_trace_http_mapper_strips_target_url_userinfo_credentials() -> None:
    outbound = _make_outbound()
    outbound.target_url = "https://apiuser:supersecret@partner.example:8443/v1/orders?token=abc"
    http_outbound = map_outbound_record_to_http(outbound, include_raw_wire=False)
    assert http_outbound.target_url == "https://partner.example:8443/v1/orders"
    assert "supersecret" not in http_outbound.target_url
    assert "apiuser" not in http_outbound.target_url


async def test_replay_router_rejects_retry_normalize_without_raw_read_capability() -> None:
    app = FastAPI()
    app.include_router(replay_router)
    uow = FakeDataPlaneUoW()
    identity = _make_identity(Capability.IP_FLOWS_WRITE, Capability.IP_RECORDS_CANONICAL_READ)
    wire_test_pdp_runtime(
        app,
        user_id=identity.subject,
        tenant_id="ten_01",
        capabilities=(
            Capability.IP_FLOWS_WRITE.value,
            Capability.IP_RECORDS_CANONICAL_READ.value,
        ),
    )
    app.dependency_overrides[require_tenant_member] = lambda: identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = lambda: "ten_01"
    app.dependency_overrides[get_ip_data_plane_uow_provider] = lambda: _FakeProvider(uow)

    def _empty_processors() -> dict[str, object]:
        return {}

    app.dependency_overrides[get_ip_stage_replay_processors] = _empty_processors

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/tenants/ten_01/ip/traces/trc_sec_01/replay",
            json={"stage": "RETRY_NORMALIZE"},
        )

    assert response.status_code == 403
