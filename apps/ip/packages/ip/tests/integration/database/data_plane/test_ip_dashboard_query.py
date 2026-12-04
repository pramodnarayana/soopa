"""Narrow integration tests for SqlAlchemyTraceDashboardQueryRepository against real PG."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from database.types import TenantSession
from ip.engine.adapters.outbound.database.data_plane.trace_dashboard_query import (
    SqlAlchemyTraceDashboardQueryRepository,
    WorkflowRunColumns,
)
from ip.engine.adapters.outbound.database.models.data_plane import (
    BatchManifestModel,
    NormalizationRejectionModel,
    QuarantineRecordModel,
)
from ip.engine.bootstrap.container import create_ip_data_plane_uow
from ip.engine.domain.dispatch.enums import HttpWriteOperation
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.intervals.enums import BatchManifestStatus
from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.domain.replication.enums import IngestionMode
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord, ReplicaRejection
from ip.engine.domain.trace.dashboard import IpDashboardCriteria
from ip.engine.domain.trace.enums import IpTraceStatus
from orchestration.adapters.outbound.database.models import WorkflowRunModel
from orchestration.domain.constants import RunStatus
from seedwork.domain.time_series import RollingTimeWindow, TimeBucketGranularity
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration


def _workflow_columns() -> WorkflowRunColumns:
    return WorkflowRunColumns(
        tenant_id=WorkflowRunModel.tenant_id,
        workflow_id=WorkflowRunModel.workflow_id,
        status=WorkflowRunModel.status,
        trace_id=WorkflowRunModel.trace_id,
        correlation_id=WorkflowRunModel.correlation_id,
        replay_count=WorkflowRunModel.replay_count,
        parent_trace_id=WorkflowRunModel.parent_trace_id,
        original_trace_id=WorkflowRunModel.original_trace_id,
        created_at=WorkflowRunModel.created_at,
    )


def _new_inbound(
    *,
    tenant_id: str,
    trace_id: str,
    correlation_id: str,
    stream_name: str,
    received_at: datetime,
    response_status_code: int = 200,
    replay_count: int = 0,
    parent_trace_id: str | None = None,
    original_trace_id: str | None = None,
) -> InboundRecord:
    record = InboundRecord.create(
        tenant_id=tenant_id,
        connection_id="ip_conn_src_01",
        app_id="shopify",
        stream_name=stream_name,
        payload_bytes=b'{"id":"REC"}',
        is_inlined=True,
        trace_id=trace_id,
        correlation_id=correlation_id,
        ingestion_mode=IngestionMode.WEBHOOK,
        request_headers={},
        request_body={"id": correlation_id},
        parent_trace_id=parent_trace_id,
        original_trace_id=original_trace_id,
        replay_count=replay_count,
    )
    record.response_status_code = response_status_code
    record.received_at = received_at
    return record


@pytest.mark.asyncio
async def test_dashboard_query_deduplicates_multi_stage_retry_to_delivered(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_dash_retry"
    uow = create_ip_data_plane_uow(tenant_session)
    now = datetime.now(UTC)

    inb_ok = _new_inbound(
        tenant_id=tenant_id,
        trace_id="ip_trc_dash_ok",
        correlation_id="ORD-1",
        stream_name="orders",
        received_at=now - timedelta(minutes=20),
    )
    await uow.inbound_records.save(inb_ok)

    rep_ok = ReplicaRecord.create(
        tenant_id=tenant_id,
        connection_id="ip_conn_src_01",
        stream="orders",
        primary_key_values=("ORD-1",),
        data={"id": "ORD-1"},
        source_inbound_record_id=inb_ok.id,
        trace_id="ip_trc_dash_ok",
        correlation_id="ORD-1",
    )
    rep_ok.updated_at = now - timedelta(minutes=19)
    await uow.replica_records.save(rep_ok)

    norm_ok = NormalizedRecord.create(
        tenant_id=tenant_id,
        connection_id="ip_conn_src_01",
        canonical_type="Order",
        source_id="ORD-1",
        canonical_data={"orderNumber": "ORD-1"},
        trace_id="ip_trc_dash_ok",
        correlation_id="ORD-1",
    )
    norm_ok.normalized_at = now - timedelta(minutes=18)
    await uow.normalized_records.save(norm_ok)

    out_failed_first = OutboundRecord.create_pending(
        tenant_id=tenant_id,
        connection_id="ip_conn_dst_01",
        app_id="sap",
        stream_name="sales_orders",
        target_url="https://erp.example.com/orders",
        http_method="POST",
        payload_bytes=b'{"orderNumber":"ORD-1"}',
        is_inlined=True,
        trace_id="ip_trc_dash_ok",
        operation=HttpWriteOperation.CREATE.value,
        correlation_id="ORD-1",
        request_headers={},
        request_body={"orderNumber": "ORD-1"},
    )
    out_failed_first.mark_failed(response_status_code=503, error_message="Upstream busy")
    out_failed_first.sent_at = now - timedelta(minutes=17)
    await uow.outbound_records.save(out_failed_first)

    out_ok = OutboundRecord.create_pending(
        tenant_id=tenant_id,
        connection_id="ip_conn_dst_01",
        app_id="sap",
        stream_name="sales_orders",
        target_url="https://erp.example.com/orders",
        http_method="POST",
        payload_bytes=b'{"orderNumber":"ORD-1"}',
        is_inlined=True,
        trace_id="ip_trc_dash_ok",
        operation=HttpWriteOperation.CREATE.value,
        correlation_id="ORD-1",
        request_headers={},
        request_body={"orderNumber": "ORD-1"},
    )
    out_ok.mark_delivered(response_status_code=201, duration_ms=42)
    out_ok.sent_at = now - timedelta(minutes=15)
    await uow.outbound_records.save(out_ok)

    tenant_session.add(
        BatchManifestModel(
            id="ip_bman_dash_01",
            tenant_id=tenant_id,
            connection_id="ip_conn_src_01",
            app_id="sensor_gateway",
            stream_name="interval_15m",
            status=BatchManifestStatus.COMPLETED.value,
            l1_raw_uri="s3://bucket/raw.json",
            payload_sha256="a" * 64,
            payload_size_bytes=128,
            window_start_utc=now - timedelta(hours=1),
            window_end_utc=now,
            raw_ingested_count=10,
            duplicates_dropped_count=0,
            valid_canonical_count=10,
            quarantined_held_count=0,
            trace_id="ip_trc_dash_batch",
            correlation_id="BATCH-1",
            created_at=now - timedelta(minutes=10),
        )
    )
    await tenant_session.flush()

    repo = SqlAlchemyTraceDashboardQueryRepository(
        tenant_session,
        workflow_run_columns=_workflow_columns(),
    )
    criteria = IpDashboardCriteria.for_window(tenant_id, RollingTimeWindow.HOURS_6, now=now)
    summary = await repo.get_dashboard_summary(criteria)

    assert criteria.granularity is TimeBucketGranularity.FIFTEEN_MINUTES
    assert len(summary.volume_series) == 24
    assert sum(b.total for b in summary.volume_series) == 2
    assert summary.metrics.total_traces == 2
    assert summary.metrics.succeeded_traces == 2
    assert summary.metrics.failed_traces == 0


@pytest.mark.asyncio
async def test_dashboard_query_counts_failures_across_all_five_stages(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_dash_failures"
    uow = create_ip_data_plane_uow(tenant_session)
    now = datetime.now(UTC)

    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_fail_l1",
            correlation_id="WH-422",
            stream_name="webhooks",
            received_at=now - timedelta(minutes=14),
            response_status_code=422,
        )
    )
    await uow.replica_rejections.save_batch(
        [
            ReplicaRejection.create(
                tenant_id=tenant_id,
                connection_id="ip_conn_src_01",
                stream="invoices",
                inbound_record_id="ip_inb_missing",
                record_index=0,
                reason="MISSING_PRIMARY_KEY",
                detail="Missing invoice_id",
                trace_id="ip_trc_fail_l2",
                correlation_id="INV-ERR-1",
                created_at=now - timedelta(minutes=13),
            )
        ]
    )
    tenant_session.add(
        NormalizationRejectionModel(
            id="ip_nrej_fail_01",
            tenant_id=tenant_id,
            replica_record_id="ip_rep_fail_01",
            stream="products",
            transformation_id="xfm_products",
            transformation_version=1,
            reason_code="SCHEMA_MISMATCH",
            field_path="price",
            detail="Price must be numeric",
            trace_id="ip_trc_fail_l3",
            correlation_id="SKU-BAD",
            created_at=now - timedelta(minutes=11),
        )
    )
    tenant_session.add(
        WorkflowRunModel(
            id="wf_run_fail_blocked",
            tenant_id=tenant_id,
            workflow_id="stitch_orders_erp",
            workflow_version=1,
            status=RunStatus.BLOCKED_VERSION_UNAVAILABLE.value,
            priority=2,
            idempotency_key="idem_wf_fail_blocked",
            trace_id="ip_trc_fail_l4",
            correlation_id="WF-BLK-1",
            created_at=now - timedelta(minutes=9),
        )
    )
    tenant_session.add(
        QuarantineRecordModel(
            id="ip_quar_fail_01",
            tenant_id=tenant_id,
            connection_id="ip_conn_dst_01",
            outbound_record_id="ip_out_missing_01",
            stream_name="payments",
            trace_id="ip_trc_fail_l5",
            correlation_id="PAY-1",
            failure_category="TERMINAL_4XX",
            error_code="400",
            error_message="Bad payload",
            response_status_code=400,
            attempt_count=3,
            quarantined_at=now - timedelta(minutes=7),
        )
    )
    await tenant_session.flush()

    repo = SqlAlchemyTraceDashboardQueryRepository(
        tenant_session,
        workflow_run_columns=_workflow_columns(),
    )
    criteria = IpDashboardCriteria.for_window(tenant_id, RollingTimeWindow.HOURS_6, now=now)
    summary = await repo.get_dashboard_summary(criteria)

    assert summary.metrics.total_traces == 5
    assert summary.metrics.failed_traces == 5
    assert summary.metrics.failed_by_stage.ingest == 1
    assert summary.metrics.failed_by_stage.replica == 1
    assert summary.metrics.failed_by_stage.normalize == 1
    assert summary.metrics.failed_by_stage.hydrate == 1
    assert summary.metrics.failed_by_stage.dispatch == 1


@pytest.mark.asyncio
async def test_dashboard_query_preserves_replay_lineage_across_rejection_tables(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_dash_lineage"
    uow = create_ip_data_plane_uow(tenant_session)
    now = datetime.now(UTC)

    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_lin_norm",
            correlation_id="SKU-BAD",
            stream_name="products",
            received_at=now - timedelta(minutes=12),
            parent_trace_id="ip_trc_parent_04",
            original_trace_id="ip_trc_orig_04",
            replay_count=2,
        )
    )
    tenant_session.add(
        NormalizationRejectionModel(
            id="ip_nrej_lin_01",
            tenant_id=tenant_id,
            replica_record_id="ip_rep_lin_01",
            stream="products",
            transformation_id="xfm_products",
            transformation_version=1,
            reason_code="SCHEMA_MISMATCH",
            field_path="price",
            detail="Price must be numeric",
            trace_id="ip_trc_lin_norm",
            correlation_id="SKU-BAD",
            created_at=now - timedelta(minutes=11),
        )
    )
    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_lin_quar",
            correlation_id="PAY-1",
            stream_name="payments",
            received_at=now - timedelta(minutes=8),
            parent_trace_id="ip_trc_parent_07",
            original_trace_id="ip_trc_orig_07",
            replay_count=1,
        )
    )
    tenant_session.add(
        QuarantineRecordModel(
            id="ip_quar_lin_01",
            tenant_id=tenant_id,
            connection_id="ip_conn_dst_01",
            outbound_record_id="ip_out_lin_01",
            stream_name="payments",
            trace_id="ip_trc_lin_quar",
            correlation_id="PAY-1",
            failure_category="TERMINAL_4XX",
            error_code="400",
            error_message="Bad payload",
            response_status_code=400,
            attempt_count=3,
            quarantined_at=now - timedelta(minutes=7),
        )
    )
    await tenant_session.flush()

    repo = SqlAlchemyTraceDashboardQueryRepository(
        tenant_session,
        workflow_run_columns=_workflow_columns(),
    )
    criteria = IpDashboardCriteria.for_window(tenant_id, RollingTimeWindow.HOURS_6, now=now)
    summary = await repo.get_dashboard_summary(criteria)

    assert summary.metrics.replayed_traces == 2
    by_id = {item.trace_id: item for item in summary.attention_traces}
    assert by_id["ip_trc_lin_norm"].replay_count == 2
    assert by_id["ip_trc_lin_norm"].parent_trace_id == "ip_trc_parent_04"
    assert by_id["ip_trc_lin_norm"].original_trace_id == "ip_trc_orig_04"
    assert by_id["ip_trc_lin_quar"].replay_count == 1
    assert by_id["ip_trc_lin_quar"].status == IpTraceStatus.DEAD_LETTERED.value


@pytest.mark.asyncio
async def test_dashboard_query_ranks_active_failures_before_newer_stalled_traces(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_dash_order"
    uow = create_ip_data_plane_uow(tenant_session)
    now = datetime.now(UTC)

    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_older_fail",
            correlation_id="FAIL-1",
            stream_name="webhooks",
            received_at=now - timedelta(minutes=20),
            response_status_code=422,
        )
    )
    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_newer_stalled",
            correlation_id="STALL-1",
            stream_name="customers",
            received_at=now - timedelta(minutes=6),
        )
    )
    await tenant_session.flush()

    repo = SqlAlchemyTraceDashboardQueryRepository(
        tenant_session,
        workflow_run_columns=_workflow_columns(),
    )
    criteria = IpDashboardCriteria.for_window(
        tenant_id,
        RollingTimeWindow.HOURS_6,
        now=now,
        stalled_threshold_minutes=5,
    )
    summary = await repo.get_dashboard_summary(criteria)

    assert summary.metrics.stalled_traces == 1
    assert [item.trace_id for item in summary.attention_traces] == [
        "ip_trc_older_fail",
        "ip_trc_newer_stalled",
    ]


@pytest.mark.asyncio
async def test_dashboard_query_isolates_other_tenant_traces(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_dash_iso_a"
    other_tenant_id = "ten_dp_dash_iso_b"
    uow = create_ip_data_plane_uow(tenant_session)
    now = datetime.now(UTC)

    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_iso_own",
            correlation_id="OWN-1",
            stream_name="orders",
            received_at=now - timedelta(minutes=4),
        )
    )
    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=other_tenant_id,
            trace_id="ip_trc_iso_other",
            correlation_id="OTHER-1",
            stream_name="orders",
            received_at=now - timedelta(minutes=4),
        )
    )
    await tenant_session.flush()

    repo = SqlAlchemyTraceDashboardQueryRepository(
        tenant_session,
        workflow_run_columns=_workflow_columns(),
    )
    criteria = IpDashboardCriteria.for_window(tenant_id, RollingTimeWindow.HOURS_6, now=now)
    summary = await repo.get_dashboard_summary(criteria)

    returned_ids = {t.trace_id for t in summary.recent_traces} | {
        t.trace_id for t in summary.attention_traces
    }
    assert returned_ids == {"ip_trc_iso_own"}


@pytest.mark.asyncio
async def test_dashboard_query_buckets_24h_via_date_trunc_excluding_out_of_window_rows(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_dash_24h"
    uow = create_ip_data_plane_uow(tenant_session)
    now = datetime.now(UTC)

    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_in_24h",
            correlation_id="ORD-IN",
            stream_name="orders",
            received_at=now - timedelta(hours=2),
        )
    )
    await uow.inbound_records.save(
        _new_inbound(
            tenant_id=tenant_id,
            trace_id="ip_trc_out_24h",
            correlation_id="ORD-OLD",
            stream_name="orders",
            received_at=now - timedelta(hours=30),
        )
    )
    await tenant_session.flush()

    repo = SqlAlchemyTraceDashboardQueryRepository(
        tenant_session,
        workflow_run_columns=_workflow_columns(),
    )
    criteria = IpDashboardCriteria.for_window(tenant_id, RollingTimeWindow.HOURS_24, now=now)
    summary = await repo.get_dashboard_summary(criteria)

    assert criteria.granularity is TimeBucketGranularity.HOUR
    assert len(summary.volume_series) == 24
    assert summary.metrics.total_traces == 1
    assert sum(b.total for b in summary.volume_series) == 1
    assert [t.trace_id for t in summary.recent_traces] == ["ip_trc_in_24h"]


@pytest.mark.asyncio
async def test_dashboard_query_returns_empty_series_for_tenant_with_no_traces(
    tenant_session: TenantSession,
) -> None:
    repo = SqlAlchemyTraceDashboardQueryRepository(
        tenant_session,
        workflow_run_columns=_workflow_columns(),
    )
    criteria = IpDashboardCriteria.for_window(
        "ten_dp_dash_empty",
        RollingTimeWindow.HOURS_6,
        now=datetime.now(UTC),
    )
    summary = await repo.get_dashboard_summary(criteria)
    assert summary.metrics.total_traces == 0
    assert summary.metrics.success_rate_pct is None
    assert len(summary.volume_series) == 24
    assert all(b.total == 0 for b in summary.volume_series)
    assert summary.entity_types == ()
    assert summary.attention_traces == ()
    assert summary.recent_traces == ()


def test_dashboard_query_rejects_global_session() -> None:
    fake_global_session = AsyncSession()
    fake_global_session.info["session_type"] = "global"
    with pytest.raises(ValueError, match="Expected a TenantSession"):
        SqlAlchemyTraceDashboardQueryRepository(fake_global_session)
