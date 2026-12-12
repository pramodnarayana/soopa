"""Zero-mock adapter unit tests for Data-Plane ORM-to-Domain Mappers and IP trace stage specs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from database.provider import DatabaseProvider, get_async_engine
from ip.engine.adapters.outbound.database.data_plane import uow as dp_uow_module
from ip.engine.adapters.outbound.database.data_plane.mappers import (
    entity_map_to_domain,
    inbound_record_to_domain,
    normalization_rejection_to_domain,
    outbound_record_to_domain,
    replica_record_to_domain,
    replica_rejection_to_domain,
    trace_event_to_domain,
)
from ip.engine.adapters.outbound.database.data_plane.trace_specs import (
    IP_TRACE_EVENT_SPEC,
    IP_TRACE_STAGE_SPECS,
)
from ip.engine.adapters.outbound.database.data_plane.uow import (
    build_ip_outbox_record_from_envelope,
)
from ip.engine.adapters.outbound.database.models.base import IpTenantBase
from ip.engine.adapters.outbound.database.models.data_plane import (
    BatchManifestModel,
    GlobalEntityMapModel,
    InboundRecordModel,
    IpDataPlaneOutboxRecord,
    IpTraceEventModel,
    NormalizationLedgerModel,
    NormalizationRejectionModel,
    OutboundRecordModel,
    QuarantineRecordModel,
    ReplicaRecordModel,
    ReplicaRejectionModel,
    SyncRunModel,
)
from ip.engine.application.responses import CanonicalRecordRefDTO
from ip.engine.application.use_cases.trace.get_ip_trace_use_case import (
    GetIpTraceUseCase,
)
from ip.engine.bootstrap.container import create_ip_data_plane_uow
from ip.engine.domain.constants import REDACTED_SECRET_VALUE
from ip.engine.domain.dispatch.enums import OutboundDispatchStatus
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.exceptions import PayloadNotFoundError, Result
from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.domain.trace import IpTraceStatus as TraceStatus
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort, TieredStorageResultDTO
from seedwork.domain.types import JsonValue
from seedwork.events import EventEnvelope, EventProcessingLane
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from strace.adapters.sqlalchemy_trace_repository import SqlAlchemyTraceRepository
from strace.domain import (
    TraceStageAttemptRow,
    aggregate_trace_lineage_attempts,
)


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(_type: JSONB, _compiler: object, **_kw: object) -> str:
    return "JSON"


class _StubTieredStorage(TieredStoragePort):
    async def store(
        self,
        tenant_id: str,
        trace_id: str,
        payload_bytes: bytes,
        parsed_payload: JsonValue | None = None,
    ) -> TieredStorageResultDTO:
        _ = (tenant_id, trace_id, payload_bytes, parsed_payload)
        raise AssertionError("Unexpected store call")

    async def retrieve(self, result: TieredStorageResultDTO) -> Result[bytes, PayloadNotFoundError]:
        return Result.err(PayloadNotFoundError(s3_key=result.s3_key, message="Not used"))


def test_data_plane_mappers_redact_secret_headers() -> None:
    now = datetime.now(UTC)
    inb_orm = InboundRecordModel(
        id="ip_inb_01",
        tenant_id="ten_01",
        connection_id="conn_01",
        app_id="acme_source",
        trace_id="ip_trc_01",
        correlation_id="REC-100",
        parent_trace_id=None,
        original_trace_id="ip_trc_01",
        replay_count=0,
        stream_name="records_alpha",
        ingestion_mode="PUSH_FULL",
        request_headers={"Authorization": "Bearer secret-jwt", "X-Custom": "ok"},
        request_body={"record_id": "REC-100"},
        request_s3_key=None,
        request_size_bytes=128,
        request_sha256="abc123",
        received_at=now,
    )
    inb = inbound_record_to_domain(inb_orm)
    assert inb.id == "ip_inb_01"
    assert inb.request_headers["Authorization"] == REDACTED_SECRET_VALUE
    assert inb.request_headers["X-Custom"] == "ok"

    rep_orm = ReplicaRecordModel(
        id="ip_rep_01",
        tenant_id="ten_01",
        connection_id="conn_01",
        stream="records_alpha",
        record_key="rk_01",
        primary_key_values=["REC-100"],
        data={"record_id": "REC-100", "amount": 42.5},
        data_hash="hash_01",
        version=1,
        generation_id=1,
        last_seen_generation=1,
        first_seen_at=now,
        extracted_at=now,
        updated_at=now,
        source_inbound_record_id="ip_inb_01",
        trace_id="ip_trc_01",
        correlation_id="REC-100",
    )
    rep = replica_record_to_domain(rep_orm)
    assert rep.id == "ip_rep_01"
    assert rep.primary_key_values == ("REC-100",)

    rep_rej_orm = ReplicaRejectionModel(
        id="ip_rej_01",
        tenant_id="ten_01",
        connection_id="conn_01",
        stream="records_alpha",
        inbound_record_id="ip_inb_01",
        record_index=0,
        reason="MISSING_PRIMARY_KEY",
        detail="Primary key record_id is null",
        trace_id="ip_trc_01",
        created_at=now,
    )
    rep_rej = replica_rejection_to_domain(rep_rej_orm)
    assert rep_rej.id == "ip_rej_01"

    nrm = NormalizedRecord(
        id="ip_nrm_01",
        tenant_id="ten_01",
        connection_id="conn_01",
        canonical_type="canonical.record_alpha.v1",
        source_id="REC-100",
        canonical_data={"record_id": "REC-100", "amount": 42.5},
        trace_id="ip_trc_01",
        correlation_id="REC-100",
        parent_trace_id=None,
        original_trace_id="ip_trc_01",
        replay_count=0,
        normalized_at=now,
    )
    assert nrm.id == "ip_nrm_01"
    assert nrm.canonical_type == "canonical.record_alpha.v1"

    nrm_rej_orm = NormalizationRejectionModel(
        id="ip_nrj_01",
        tenant_id="ten_01",
        replica_record_id="ip_rep_01",
        stream="records_alpha",
        normalizer_id="synthetic.record_alpha",
        reason_code="SCHEMA_VALIDATION_FAILED",
        field_path="amount",
        detail="Must be non-negative",
        trace_id="ip_trc_01",
        correlation_id="REC-100",
        created_at=now,
    )
    nrm_rej = normalization_rejection_to_domain(nrm_rej_orm)
    assert nrm_rej.id == "ip_nrj_01"

    gem_orm = GlobalEntityMapModel(
        id="ip_gem_01",
        tenant_id="ten_01",
        trace_id="ip_trc_01",
        correlation_id="REC-100",
        parent_trace_id=None,
        original_trace_id="ip_trc_01",
        replay_count=0,
        entity_domain="canonical.record_alpha.v1",
        canonical_id="ip_canon_01",
        source_connection_id="conn_01",
        source_entity_id="REC-100",
        dest_connection_id="conn_dest_01",
        dest_entity_id="DST-INV-100",
        match_status="AUTO_MATCHED",
        created_at=now,
        updated_at=now,
    )
    gem = entity_map_to_domain(gem_orm)
    assert gem.canonical_id == "ip_canon_01"

    out_orm = OutboundRecordModel(
        id="ip_out_01",
        tenant_id="ten_01",
        connection_id="conn_dest_01",
        app_id="globex_dest",
        trace_id="ip_trc_01",
        correlation_id="REC-100",
        parent_trace_id=None,
        original_trace_id="ip_trc_01",
        replay_count=0,
        stream_name="invoices",
        operation="CREATE",
        idempotency_key="ip_trc_01:invoices:CREATE",
        external_record_id="DST-INV-100",
        target_url="https://api.globex.example.com/v1/invoices",
        http_method="POST",
        request_headers={"X-API-Key": "super-secret-key"},
        request_body={"record_id": "REC-100"},
        request_s3_key=None,
        request_size_bytes=64,
        request_sha256="def456",
        response_status_code=201,
        response_headers={"Content-Type": "application/json"},
        response_body={"id": "DST-INV-100"},
        response_s3_key=None,
        duration_ms=145,
        attempt_number=1,
        status="DELIVERED",
        sent_at=now,
    )
    out = outbound_record_to_domain(out_orm)
    assert out.request_headers["X-API-Key"] == REDACTED_SECRET_VALUE

    evt_orm = IpTraceEventModel(
        id="ip_trace_evt_01",
        tenant_id="ten_01",
        trace_id="ip_trc_01",
        correlation_id="REC-100",
        event_type="L5_DISPATCH_DELIVERED",
        actor="SYSTEM",
        metadata_={"layer": "L5_DELIVER", "status": "SUCCESS"},
        created_at=now,
    )
    evt = trace_event_to_domain(evt_orm)
    assert evt.event_type == "L5_DISPATCH_DELIVERED"

    canonical_ref = CanonicalRecordRefDTO(
        canonical_type=nrm.canonical_type,
        record_id=nrm.id,
        replica_record_id=rep.id,
        normalizer_id="synthetic.record_alpha",
        outcome="NORMALIZED",
        trace_id=nrm.trace_id,
        correlation_id=nrm.correlation_id,
        created_at=now,
    )

    # Verify derive_overall_status and extract_lineage_context
    status = GetIpTraceUseCase.derive_overall_status(
        outbound_records=(out,),
        normalization_rejections=(),
        canonical_refs=(canonical_ref,),
        replica_rejections=(),
        replica_records=(rep,),
        inbound_record=inb,
    )
    assert status == TraceStatus.DELIVERED

    rej_status = GetIpTraceUseCase.derive_overall_status(
        outbound_records=(),
        normalization_rejections=(nrm_rej,),
        canonical_refs=(),
        replica_rejections=(rep_rej,),
        replica_records=(),
        inbound_record=None,
    )
    assert rej_status == TraceStatus.REJECTED

    lineage_ctx = GetIpTraceUseCase.extract_lineage_context(
        trace_id="ip_trc_01",
        outbound_records=(out,),
        inbound_record=inb,
        replica_records=(rep,),
        trace_events=(evt,),
        canonical_refs=(canonical_ref,),
    )
    assert lineage_ctx.original_trace_id == "ip_trc_01"
    assert lineage_ctx.correlation_id == "REC-100"


def test_aggregate_lineage_items_preserves_replay_order() -> None:
    t0 = datetime.now(UTC)
    t1 = t0 + timedelta(seconds=10)

    root_inb = TraceStageAttemptRow(
        trace_id="ip_trc_root",
        correlation_id="REC-777",
        status=TraceStatus.INGESTED,
        primary_layer=PipelineStage.INGEST,
        created_at=t0,
        replay_count=0,
        parent_trace_id=None,
        original_trace_id="ip_trc_root",
    )
    root_out = TraceStageAttemptRow(
        trace_id="ip_trc_root",
        correlation_id="REC-777",
        status=TraceStatus.FAILED,
        primary_layer=PipelineStage.DELIVER,
        created_at=t0,
        replay_count=0,
        parent_trace_id=None,
        original_trace_id="ip_trc_root",
    )
    child_out = TraceStageAttemptRow(
        trace_id="ip_trc_child_1",
        correlation_id="REC-777",
        status=TraceStatus.DELIVERED,
        primary_layer=PipelineStage.DELIVER,
        created_at=t1,
        replay_count=1,
        parent_trace_id="ip_trc_root",
        original_trace_id="ip_trc_root",
    )

    items = aggregate_trace_lineage_attempts(
        stage_batches_in_pipeline_order=((root_inb,), (), (root_out, child_out)),
        fallback_root_trace_id="ip_trc_root",
    )
    assert len(items) == 2
    assert items[0].trace_id == "ip_trc_root"
    assert items[0].status == TraceStatus.FAILED
    assert items[0].primary_layer == PipelineStage.DELIVER.value
    assert items[1].trace_id == "ip_trc_child_1"
    assert items[1].status == TraceStatus.DELIVERED
    assert items[1].replay_count == 1


@pytest.mark.asyncio
async def test_trace_stage_specs_map_in_flight_outbound_status_with_deduplicated_outbox() -> None:
    assert hasattr(dp_uow_module, "build_ip_outbox_record_from_envelope")

    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: IpTenantBase.metadata.create_all(
                    sync_conn,
                    tables=[
                        SyncRunModel.__table__,
                        InboundRecordModel.__table__,
                        ReplicaRecordModel.__table__,
                        ReplicaRejectionModel.__table__,
                        NormalizationLedgerModel.__table__,
                        NormalizationRejectionModel.__table__,
                        OutboundRecordModel.__table__,
                        QuarantineRecordModel.__table__,
                        BatchManifestModel.__table__,
                        IpTraceEventModel.__table__,
                        IpDataPlaneOutboxRecord.__table__,
                    ],
                )
            )

        async with provider.session() as session:
            now = datetime.now(UTC)
            session.add(
                OutboundRecordModel(
                    id="ip_out_inflight_01",
                    tenant_id="ten_01",
                    connection_id="conn_dest_01",
                    app_id="salesforce",
                    stream_name="orders",
                    trace_id="ip_trc_inflight_01",
                    correlation_id="MTR-INFLIGHT-99",
                    parent_trace_id=None,
                    original_trace_id="ip_trc_inflight_01",
                    replay_count=0,
                    target_url="https://api.partner.example/v1/orders",
                    http_method="POST",
                    operation="CREATE",
                    idempotency_key="idem_inflight_01",
                    request_headers={},
                    request_body={"order_id": "99"},
                    request_size_bytes=18,
                    request_sha256="sha256_99",
                    status=OutboundDispatchStatus.IN_FLIGHT.value,
                    attempt_number=1,
                    sent_at=now,
                )
            )
            await session.flush()

            repo = SqlAlchemyTraceRepository(
                session,
                event_spec=IP_TRACE_EVENT_SPEC,
                stage_specs=IP_TRACE_STAGE_SPECS,
            )
            pending_items = await repo.list_recent_traces(
                "ten_01",
                status=TraceStatus.PENDING,
                limit=10,
            )
            assert len(pending_items) == 1
            assert pending_items[0].trace_id == "ip_trc_inflight_01"
            assert pending_items[0].status == TraceStatus.PENDING

            correlated = await repo.find_traces_by_correlation_id("ten_01", "MTR-INFLIGHT-99")
            assert len(correlated) == 1
            assert correlated[0].status == TraceStatus.PENDING

            uow = create_ip_data_plane_uow(session, storage=_StubTieredStorage())
            envelope = EventEnvelope(
                id="evt_01",
                event_type="notification.triggered",
                source="soopa.ip",
                tenant_id="ten_01",
                trace_id="ip_trc_inflight_01",
                correlation_id="MTR-INFLIGHT-99",
                idempotency_key="idem_notify_01",
                lane=EventProcessingLane.REALTIME,
                payload={"subject": "Alert"},
            )
            expected = build_ip_outbox_record_from_envelope(envelope)
            await uow.stage_outbox_envelope(envelope)
            retry_envelope = EventEnvelope(
                id="evt_02_retry",
                event_type="notification.triggered",
                source="soopa.ip",
                tenant_id="ten_01",
                trace_id="ip_trc_inflight_01",
                correlation_id="MTR-INFLIGHT-99",
                idempotency_key="idem_notify_01",
                lane=EventProcessingLane.REALTIME,
                payload={"subject": "Alert Retry"},
            )
            await uow.stage_outbox_envelope(envelope)
            await uow.stage_outbox_envelope(retry_envelope)

            rows = (
                (
                    await session.execute(
                        select(IpDataPlaneOutboxRecord).where(
                            IpDataPlaneOutboxRecord.idempotency_key == "idem_notify_01"
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 1
            assert rows[0].event_type == expected.event_type
            assert rows[0].lane == expected.lane
            assert rows[0].payload == expected.payload
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_trace_lineage_resolves_sync_run_trace_without_original_trace_id() -> None:
    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: IpTenantBase.metadata.create_all(
                    sync_conn,
                    tables=[
                        SyncRunModel.__table__,
                        InboundRecordModel.__table__,
                        ReplicaRecordModel.__table__,
                        ReplicaRejectionModel.__table__,
                        NormalizationLedgerModel.__table__,
                        NormalizationRejectionModel.__table__,
                        OutboundRecordModel.__table__,
                        QuarantineRecordModel.__table__,
                        BatchManifestModel.__table__,
                        IpTraceEventModel.__table__,
                    ],
                )
            )

        async with provider.session() as session:
            now = datetime.now(UTC)
            session.add(
                SyncRunModel(
                    id="ip_srun_lineage_01",
                    tenant_id="ten_01",
                    connection_id="conn_01",
                    stream="records_alpha",
                    kind="INCREMENTAL",
                    generation_id=1,
                    status="SUCCEEDED",
                    pages_count=1,
                    records_count=5,
                    bytes_count=1024,
                    retry_count=0,
                    trace_id="ip_trc_sync_01",
                    correlation_id="corr_sync_01",
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.flush()

            repo = SqlAlchemyTraceRepository(
                session,
                event_spec=IP_TRACE_EVENT_SPEC,
                stage_specs=IP_TRACE_STAGE_SPECS,
            )
            assert await repo.resolve_root_trace_id("ten_01", "ip_trc_sync_01") == "ip_trc_sync_01"

            lineage = await repo.get_trace_lineage("ten_01", "ip_trc_sync_01")
            assert len(lineage) == 1
            assert lineage[0].trace_id == "ip_trc_sync_01"
            assert lineage[0].original_trace_id == "ip_trc_sync_01"
            assert lineage[0].status == TraceStatus.PROCESSED

            by_trace_id = await repo.find_traces_by_correlation_id("ten_01", "ip_trc_sync_01")
            assert len(by_trace_id) == 1
            assert by_trace_id[0].trace_id == "ip_trc_sync_01"

            by_corr_id = await repo.find_traces_by_correlation_id("ten_01", "corr_sync_01")
            assert len(by_corr_id) == 1
            assert by_corr_id[0].trace_id == "ip_trc_sync_01"
    finally:
        await provider.close()
