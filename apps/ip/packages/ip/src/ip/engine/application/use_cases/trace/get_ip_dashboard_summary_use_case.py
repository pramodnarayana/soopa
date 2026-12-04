"""Co-located CQRS Query & Use Case for the Tenant IP Operations Dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import structlog
from seedwork.domain.time_series import RollingTimeWindow

from ip.engine.application.responses import IpTraceLineageItemDTO
from ip.engine.domain.exceptions import IpError, IpErrorCode, Result
from ip.engine.domain.trace.dashboard import (
    DEFAULT_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT,
    DEFAULT_IP_DASHBOARD_ENTITY_TYPE_LIMIT,
    DEFAULT_IP_DASHBOARD_RECENT_LIMIT,
    DEFAULT_IP_STALLED_THRESHOLD_MINUTES,
    IpDashboardCriteria,
    IpDashboardSummary,
    build_ip_dashboard_summary,
    summarize_connection_health,
)
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class GetIpDashboardSummaryQuery:
    """Co-located CQRS query requesting operational telemetry for `/tenant/ip` overview."""

    tenant_id: str
    window: RollingTimeWindow = RollingTimeWindow.HOURS_24
    stalled_threshold_minutes: int = DEFAULT_IP_STALLED_THRESHOLD_MINUTES
    recent_limit: int = DEFAULT_IP_DASHBOARD_RECENT_LIMIT
    entity_type_limit: int = DEFAULT_IP_DASHBOARD_ENTITY_TYPE_LIMIT
    chart_entity_type_limit: int = DEFAULT_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT
    now: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class IpStageFailureBreakdownDTO:
    """Read DTO for failed trace counts per IP SEDA stage."""

    ingest: int
    replica: int
    normalize: int
    hydrate: int
    dispatch: int


@dataclass(frozen=True, kw_only=True)
class IpDashboardKpisDTO:
    """Read DTO for top-line Control Plane and Data Plane KPIs."""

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
    failed_by_stage: IpStageFailureBreakdownDTO


@dataclass(frozen=True, kw_only=True)
class IpBucketEntityTypeCountDTO:
    """Read DTO for stacked entity-type count inside a time bucket."""

    entity_type: str
    count: int


@dataclass(frozen=True, kw_only=True)
class IpVolumeSeriesBucketDTO:
    """Read DTO for a single UTC time bucket on the IP dashboard chart."""

    bucket_start: datetime
    bucket_end: datetime
    total: int
    succeeded: int
    failed: int
    in_progress: int
    by_entity_type: tuple[IpBucketEntityTypeCountDTO, ...]


@dataclass(frozen=True, kw_only=True)
class IpEntityTypeBreakdownDTO:
    """Read DTO for per-entity-type volume breakdown."""

    entity_type: str
    total_count: int
    succeeded_count: int
    failed_count: int
    in_progress_count: int


@dataclass(frozen=True, kw_only=True)
class IpDashboardSummaryDTO:
    """Complete Application-Layer read DTO returned by `GetIpDashboardSummaryUseCase`."""

    window: str
    granularity: str
    window_start: datetime
    window_end: datetime
    stalled_threshold_minutes: int
    kpis: IpDashboardKpisDTO
    volume_series: tuple[IpVolumeSeriesBucketDTO, ...]
    entity_types: tuple[IpEntityTypeBreakdownDTO, ...]
    attention_traces: tuple[IpTraceLineageItemDTO, ...]
    recent_traces: tuple[IpTraceLineageItemDTO, ...]

    @classmethod
    def from_domain(cls, summary: IpDashboardSummary) -> IpDashboardSummaryDTO:
        return cls(
            window=summary.window.value,
            granularity=summary.granularity.value,
            window_start=summary.window_start,
            window_end=summary.window_end,
            stalled_threshold_minutes=summary.stalled_threshold_minutes,
            kpis=IpDashboardKpisDTO(
                total_traces=summary.kpis.total_traces,
                succeeded_traces=summary.kpis.succeeded_traces,
                failed_traces=summary.kpis.failed_traces,
                in_progress_traces=summary.kpis.in_progress_traces,
                stalled_traces=summary.kpis.stalled_traces,
                replayed_traces=summary.kpis.replayed_traces,
                success_rate_pct=summary.kpis.success_rate_pct,
                active_connections=summary.kpis.active_connections,
                attention_connections=summary.kpis.attention_connections,
                active_stitches=summary.kpis.active_stitches,
                failed_by_stage=IpStageFailureBreakdownDTO(
                    ingest=summary.kpis.failed_by_stage.ingest,
                    replica=summary.kpis.failed_by_stage.replica,
                    normalize=summary.kpis.failed_by_stage.normalize,
                    hydrate=summary.kpis.failed_by_stage.hydrate,
                    dispatch=summary.kpis.failed_by_stage.dispatch,
                ),
            ),
            volume_series=tuple(
                IpVolumeSeriesBucketDTO(
                    bucket_start=bucket.bucket_start,
                    bucket_end=bucket.bucket_end,
                    total=bucket.total,
                    succeeded=bucket.succeeded,
                    failed=bucket.failed,
                    in_progress=bucket.in_progress,
                    by_entity_type=tuple(
                        IpBucketEntityTypeCountDTO(
                            entity_type=item.entity_type,
                            count=item.count,
                        )
                        for item in bucket.by_entity_type
                    ),
                )
                for bucket in summary.volume_series
            ),
            entity_types=tuple(
                IpEntityTypeBreakdownDTO(
                    entity_type=item.entity_type,
                    total_count=item.total_count,
                    succeeded_count=item.succeeded_count,
                    failed_count=item.failed_count,
                    in_progress_count=item.in_progress_count,
                )
                for item in summary.entity_types
            ),
            attention_traces=summary.attention_traces,
            recent_traces=summary.recent_traces,
        )


class GetIpDashboardSummaryUseCase:
    """Orchestrates Control Plane health counts and Sharded Data Plane trace telemetry."""

    def __init__(
        self,
        *,
        cp_uow: IpControlPlaneUnitOfWorkPort,
        dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = cp_uow
        self._dp_uow_provider = dp_uow_provider

    async def execute(
        self, query: GetIpDashboardSummaryQuery
    ) -> Result[IpDashboardSummaryDTO, IpError]:
        tenant_id = query.tenant_id.strip()
        if not tenant_id:
            logger.error("ip_dashboard_summary.invalid_tenant_id")
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message="tenant_id must be a non-empty string.",
                    http_status=422,
                )
            )

        bound = logger.bind(tenant_id=tenant_id, window=query.window.value)
        bound.info("ip_dashboard_summary.started")

        shard_res = await self._dp_uow_provider.resolve_shard_info(tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error(
                "ip_dashboard_summary.shard_resolution_failed",
                error_code=str(err.code),
                message=err.message,
            )
            return Result.err(err)

        shard_id, shard_dsn = shard_res.unwrap()
        criteria = IpDashboardCriteria.for_window(
            tenant_id=tenant_id,
            window=query.window,
            now=query.now,
            stalled_threshold_minutes=query.stalled_threshold_minutes,
            recent_limit=query.recent_limit,
            entity_type_limit=query.entity_type_limit,
            chart_entity_type_limit=query.chart_entity_type_limit,
        )

        async with self._cp_uow as cp_uow:
            conn_statuses = await cp_uow.connections.list_statuses_by_tenant(tenant_id)
            active_stitches_count = await cp_uow.stitches.count_active_by_tenant(
                tenant_id=tenant_id
            )
        control_plane_summary = summarize_connection_health(
            statuses=conn_statuses,
            active_stitches_count=active_stitches_count,
        )

        async with self._dp_uow_provider.get_data_plane_uow(
            tenant_id, shard_id, shard_dsn
        ) as dp_uow:
            data_plane_summary = await dp_uow.trace_dashboard.get_dashboard_summary(criteria)

        summary = build_ip_dashboard_summary(
            criteria=criteria,
            control_plane=control_plane_summary,
            data_plane=data_plane_summary,
        )
        bound.info(
            "ip_dashboard_summary.completed",
            shard_id=shard_id,
            total_traces=summary.kpis.total_traces,
            failed_traces=summary.kpis.failed_traces,
            active_connections=summary.kpis.active_connections,
            active_stitches=summary.kpis.active_stitches,
        )
        return Result.ok(IpDashboardSummaryDTO.from_domain(summary))


__all__ = [
    "GetIpDashboardSummaryQuery",
    "GetIpDashboardSummaryUseCase",
    "IpBucketEntityTypeCountDTO",
    "IpDashboardKpisDTO",
    "IpDashboardSummaryDTO",
    "IpEntityTypeBreakdownDTO",
    "IpStageFailureBreakdownDTO",
    "IpVolumeSeriesBucketDTO",
]
