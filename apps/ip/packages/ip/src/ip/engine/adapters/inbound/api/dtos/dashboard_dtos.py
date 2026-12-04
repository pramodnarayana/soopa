"""Inbound HTTP Response DTOs and Mappers for the Tenant IP Operations Dashboard."""

from __future__ import annotations

from datetime import datetime

from ip.engine.adapters.inbound.api.dtos.trace_dtos import (
    IpTraceLineageItemHttpResponse,
    map_lineage_item_to_http,
)
from ip.engine.application.use_cases.trace.get_ip_dashboard_summary_use_case import (
    IpDashboardSummaryDTO,
)
from pydantic import BaseModel


class IpStageFailureBreakdownHttpResponse(BaseModel):
    """HTTP schema for failed trace counts per IP SEDA stage."""

    ingest: int
    replica: int
    normalize: int
    hydrate: int
    dispatch: int


class IpDashboardKpisHttpResponse(BaseModel):
    """HTTP schema for top-line Control Plane + Data Plane KPIs."""

    total_traces: int
    succeeded_traces: int
    failed_traces: int
    in_progress_traces: int
    stalled_traces: int
    replayed_traces: int
    success_rate_pct: float | None
    active_connections: int
    attention_connections: int
    active_stitches: int
    failed_by_stage: IpStageFailureBreakdownHttpResponse


class IpBucketEntityTypeCountHttpResponse(BaseModel):
    """HTTP schema for per-bucket stacked entity-type count."""

    entity_type: str
    count: int


class IpVolumeSeriesBucketHttpResponse(BaseModel):
    """HTTP schema for a single UTC time bucket."""

    bucket_start: datetime
    bucket_end: datetime
    total: int
    succeeded: int
    failed: int
    in_progress: int
    by_entity_type: list[IpBucketEntityTypeCountHttpResponse]


class IpEntityTypeBreakdownHttpResponse(BaseModel):
    """HTTP schema for per-entity-type volume breakdown."""

    entity_type: str
    total_count: int
    succeeded_count: int
    failed_count: int
    in_progress_count: int


class IpDashboardSummaryHttpResponse(BaseModel):
    """HTTP response envelope for `GET /api/v1/tenants/{tenant_id}/ip/dashboard`."""

    window: str
    granularity: str
    window_start: datetime
    window_end: datetime
    stalled_threshold_minutes: int
    kpis: IpDashboardKpisHttpResponse
    volume_series: list[IpVolumeSeriesBucketHttpResponse]
    entity_types: list[IpEntityTypeBreakdownHttpResponse]
    attention_traces: list[IpTraceLineageItemHttpResponse]
    recent_traces: list[IpTraceLineageItemHttpResponse]


def map_ip_dashboard_summary_to_http(
    dto: IpDashboardSummaryDTO,
) -> IpDashboardSummaryHttpResponse:
    """Translates an `IpDashboardSummaryDTO` into an HTTP response model."""
    return IpDashboardSummaryHttpResponse(
        window=dto.window,
        granularity=dto.granularity,
        window_start=dto.window_start,
        window_end=dto.window_end,
        stalled_threshold_minutes=dto.stalled_threshold_minutes,
        kpis=IpDashboardKpisHttpResponse(
            total_traces=dto.kpis.total_traces,
            succeeded_traces=dto.kpis.succeeded_traces,
            failed_traces=dto.kpis.failed_traces,
            in_progress_traces=dto.kpis.in_progress_traces,
            stalled_traces=dto.kpis.stalled_traces,
            replayed_traces=dto.kpis.replayed_traces,
            success_rate_pct=dto.kpis.success_rate_pct,
            active_connections=dto.kpis.active_connections,
            attention_connections=dto.kpis.attention_connections,
            active_stitches=dto.kpis.active_stitches,
            failed_by_stage=IpStageFailureBreakdownHttpResponse(
                ingest=dto.kpis.failed_by_stage.ingest,
                replica=dto.kpis.failed_by_stage.replica,
                normalize=dto.kpis.failed_by_stage.normalize,
                hydrate=dto.kpis.failed_by_stage.hydrate,
                dispatch=dto.kpis.failed_by_stage.dispatch,
            ),
        ),
        volume_series=[
            IpVolumeSeriesBucketHttpResponse(
                bucket_start=bucket.bucket_start,
                bucket_end=bucket.bucket_end,
                total=bucket.total,
                succeeded=bucket.succeeded,
                failed=bucket.failed,
                in_progress=bucket.in_progress,
                by_entity_type=[
                    IpBucketEntityTypeCountHttpResponse(
                        entity_type=entry.entity_type,
                        count=entry.count,
                    )
                    for entry in bucket.by_entity_type
                ],
            )
            for bucket in dto.volume_series
        ],
        entity_types=[
            IpEntityTypeBreakdownHttpResponse(
                entity_type=item.entity_type,
                total_count=item.total_count,
                succeeded_count=item.succeeded_count,
                failed_count=item.failed_count,
                in_progress_count=item.in_progress_count,
            )
            for item in dto.entity_types
        ],
        attention_traces=[map_lineage_item_to_http(item) for item in dto.attention_traces],
        recent_traces=[map_lineage_item_to_http(item) for item in dto.recent_traces],
    )


__all__ = [
    "IpBucketEntityTypeCountHttpResponse",
    "IpDashboardKpisHttpResponse",
    "IpDashboardSummaryHttpResponse",
    "IpEntityTypeBreakdownHttpResponse",
    "IpStageFailureBreakdownHttpResponse",
    "IpVolumeSeriesBucketHttpResponse",
    "map_ip_dashboard_summary_to_http",
]
