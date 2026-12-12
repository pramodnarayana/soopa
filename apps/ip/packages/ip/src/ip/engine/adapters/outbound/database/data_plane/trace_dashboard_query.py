"""SQLAlchemy Data Plane query repository for Tenant IP Operations Dashboard."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.data_plane import (
    BatchManifestModel,
    InboundRecordModel,
    NormalizationLedgerModel,
    NormalizationRejectionModel,
    OutboundRecordModel,
    QuarantineRecordModel,
    ReplicaRecordModel,
    ReplicaRejectionModel,
    SyncRunModel,
)
from ip.engine.domain.dispatch.enums import OutboundDispatchStatus
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.intervals.enums import BatchManifestStatus
from ip.engine.domain.normalization.enums import NormalizationOutcome
from ip.engine.domain.replication.enums import SyncRunStatus
from ip.engine.domain.trace.dashboard import (
    FAILED_TRACE_STATUSES,
    MAX_IP_DASHBOARD_RECENT_LIMIT,
    SUCCEEDED_TRACE_STATUSES,
    IpDashboardCriteria,
    IpFailureStage,
    IpSeriesBucketRow,
    IpStageFailureBreakdown,
    IpStageRank,
    IpTraceDashboardAggregation,
    IpTraceWindowMetrics,
    build_empty_volume_series,
    build_volume_series_and_entity_types,
)
from ip.engine.domain.trace.enums import IpTraceStatus
from ip.engine.ports.outbound.trace_dashboard_query_port import TraceDashboardQueryPort
from orchestration.domain.constants import RunStatus
from seedwork.domain.time_series import (
    UNKNOWN_CATEGORY,
    TimeBucketGranularity,
    compute_rate_pct,
    ensure_utc,
    get_bucket_step,
)
from sqlalchemy import (
    DateTime,
    Integer,
    Interval,
    SQLColumnExpression,
    String,
    and_,
    case,
    cast,
    func,
    literal,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import JSONB, aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import CTE, Select
from strace.domain.lineage import TraceLineageItemDTO

from database.types import TenantSession

_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=UTC)
_FAILED_STATUS_VALUES: tuple[str, ...] = tuple(status.value for status in FAILED_TRACE_STATUSES)
_SUCCEEDED_STATUS_VALUES: tuple[str, ...] = tuple(
    status.value for status in SUCCEEDED_TRACE_STATUSES
)
_SYNC_RUN_PENDING_STATUSES: tuple[str, ...] = (
    SyncRunStatus.PENDING.value,
    SyncRunStatus.RUNNING.value,
)
_SYNC_RUN_PROCESSED_STATUSES: tuple[str, ...] = (
    SyncRunStatus.SUCCEEDED.value,
    SyncRunStatus.SKIPPED_ALREADY_ACTIVE.value,
)
_SYNC_RUN_FAILED_STATUSES: tuple[str, ...] = (
    SyncRunStatus.FAILED.value,
    SyncRunStatus.CANCELLED.value,
)
_WF_PENDING_STATUSES: tuple[str, ...] = (
    RunStatus.QUEUED.value,
    RunStatus.RUNNING.value,
    RunStatus.WAITING.value,
)
_WF_FAILED_STATUSES: tuple[str, ...] = (
    RunStatus.FAILED.value,
    RunStatus.CANCELLED.value,
    RunStatus.BLOCKED_VERSION_UNAVAILABLE.value,
)


@dataclass(frozen=True, kw_only=True)
class WorkflowRunColumns:
    """Typed column bundle for `workflow_runs` injected cleanly from composition root."""

    tenant_id: SQLColumnExpression[str]
    workflow_id: SQLColumnExpression[str]
    status: SQLColumnExpression[str]
    trace_id: SQLColumnExpression[str]
    correlation_id: SQLColumnExpression[str | None]
    replay_count: SQLColumnExpression[int]
    parent_trace_id: SQLColumnExpression[str | None]
    original_trace_id: SQLColumnExpression[str | None]
    created_at: SQLColumnExpression[datetime]


def _parse_utc_timestamp(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return ensure_utc(raw)
    if isinstance(raw, str) and raw:
        try:
            return ensure_utc(datetime.fromisoformat(raw))
        except ValueError:
            return None
    return None


def _parse_optional_str(raw: object) -> str | None:
    if raw is None:
        return None
    return str(raw)


def _parse_int(raw: object) -> int:
    if isinstance(raw, bool):
        return int(raw)
    if isinstance(raw, int):
        return raw
    if isinstance(raw, (float, str)):
        return int(raw)
    return 0


def _null_str() -> SQLColumnExpression[str | None]:
    return literal(None, type_=String(128))


def _typed_stage_select(
    *,
    tenant_id: str,
    created_after: datetime,
    created_before: datetime,
    filter_tenant_col: SQLColumnExpression[str],
    trace_id_col: SQLColumnExpression[str],
    stage_rank: int,
    primary_layer: PipelineStage,
    status_expr: SQLColumnExpression[str],
    event_ts_col: SQLColumnExpression[datetime],
    entity_type_col: SQLColumnExpression[str],
    correlation_id_col: SQLColumnExpression[str | None],
    replay_count_expr: SQLColumnExpression[int],
    parent_trace_id_expr: SQLColumnExpression[str | None],
    original_trace_id_expr: SQLColumnExpression[str | None],
    failing_stage_expr: SQLColumnExpression[str | None],
    is_failure_expr: SQLColumnExpression[int],
    extra_where: tuple[SQLColumnExpression[bool], ...] = (),
) -> Select[
    tuple[
        str,
        int,
        str,
        str,
        datetime,
        str,
        str | None,
        int,
        str | None,
        str | None,
        str | None,
        int,
    ]
]:
    subq = (
        select(
            cast(trace_id_col, String(128)).label("trace_id"),
            literal(stage_rank, type_=Integer()).label("stage_rank"),
            literal(primary_layer.value, type_=String(32)).label("primary_layer"),
            cast(status_expr, String(32)).label("status"),
            cast(event_ts_col, DateTime(timezone=True)).label("event_ts"),
            cast(entity_type_col, String(128)).label("entity_type"),
            cast(correlation_id_col, String(255)).label("correlation_id"),
            cast(replay_count_expr, Integer()).label("replay_count"),
            cast(parent_trace_id_expr, String(128)).label("parent_trace_id"),
            cast(original_trace_id_expr, String(128)).label("original_trace_id"),
            cast(failing_stage_expr, String(32)).label("failing_stage"),
            cast(is_failure_expr, Integer()).label("is_failure"),
        )
        .where(
            filter_tenant_col == tenant_id,
            event_ts_col >= created_after,
            event_ts_col <= created_before,
            *extra_where,
        )
        .distinct(trace_id_col)
        .order_by(
            trace_id_col.asc(),
            is_failure_expr.desc(),
            event_ts_col.desc(),
        )
        .subquery()
    )
    return select(
        subq.c.trace_id,
        subq.c.stage_rank,
        subq.c.primary_layer,
        subq.c.status,
        subq.c.event_ts,
        subq.c.entity_type,
        subq.c.correlation_id,
        subq.c.replay_count,
        subq.c.parent_trace_id,
        subq.c.original_trace_id,
        subq.c.failing_stage,
        subq.c.is_failure,
    )


def _decode_trace_items(raw_items: object) -> tuple[TraceLineageItemDTO, ...]:
    if not isinstance(raw_items, list):
        return ()
    items: list[TraceLineageItemDTO] = []
    for entry in raw_items:
        if not isinstance(entry, Mapping):
            continue
        trace_id = str(entry.get("trace_id") or "")
        if not trace_id:
            continue
        original_trace_id = _parse_optional_str(entry.get("original_trace_id"))
        items.append(
            TraceLineageItemDTO(
                trace_id=trace_id,
                correlation_id=_parse_optional_str(entry.get("correlation_id")),
                status=str(entry.get("status") or IpTraceStatus.UNKNOWN.value),
                primary_layer=str(entry.get("primary_layer") or PipelineStage.INGEST.value),
                created_at=_parse_utc_timestamp(entry.get("event_ts")),
                replay_count=_parse_int(entry.get("replay_count")),
                parent_trace_id=_parse_optional_str(entry.get("parent_trace_id")),
                original_trace_id=original_trace_id or trace_id,
            )
        )
    return tuple(items)


def _decode_series_rows(raw_rows: object) -> tuple[IpSeriesBucketRow, ...]:
    if not isinstance(raw_rows, list):
        return ()
    rows: list[IpSeriesBucketRow] = []
    for entry in raw_rows:
        if not isinstance(entry, Mapping):
            continue
        bucket_dt = _parse_utc_timestamp(entry.get("bucket_start"))
        if bucket_dt is None:
            continue
        rows.append(
            IpSeriesBucketRow(
                bucket_start=bucket_dt,
                entity_type=str(entry.get("entity_type") or UNKNOWN_CATEGORY),
                total=_parse_int(entry.get("total")),
                succeeded=_parse_int(entry.get("succeeded")),
                failed=_parse_int(entry.get("failed")),
                in_progress=_parse_int(entry.get("in_progress")),
            )
        )
    return tuple(rows)


_HTTP_ERROR_STATUS_MIN = 400


class SqlAlchemyTraceDashboardQueryRepository(
    TenantSqlAlchemyRepository,
    TraceDashboardQueryPort,
):
    """Single-snapshot, indexed, per-trace deduplicated SQL aggregation repository for IP Data Plane."""

    def __init__(
        self,
        session: AsyncSession | TenantSession,
        *,
        workflow_run_columns: WorkflowRunColumns | None = None,
    ) -> None:
        super().__init__(session)
        self._workflow_run_columns = workflow_run_columns

    def _build_deduped_traces_cte(self, criteria: IpDashboardCriteria) -> CTE:
        inbound_is_error = InboundRecordModel.response_status_code >= _HTTP_ERROR_STATUS_MIN
        inbound_status_expr = case(
            (inbound_is_error, IpTraceStatus.FAILED.value),
            else_=IpTraceStatus.INGESTED.value,
        )
        inbound_is_failure = case((inbound_is_error, 1), else_=0)
        inbound_failing_stage = case(
            (inbound_is_error, IpFailureStage.INGEST.value),
            else_=_null_str(),
        )

        sync_run_status_expr = case(
            (SyncRunModel.status.in_(_SYNC_RUN_PENDING_STATUSES), IpTraceStatus.PENDING.value),
            (SyncRunModel.status.in_(_SYNC_RUN_PROCESSED_STATUSES), IpTraceStatus.PROCESSED.value),
            (SyncRunModel.status.in_(_SYNC_RUN_FAILED_STATUSES), IpTraceStatus.FAILED.value),
            else_=IpTraceStatus.UNKNOWN.value,
        )
        sync_run_is_failure = case(
            (SyncRunModel.status.in_(_SYNC_RUN_FAILED_STATUSES), 1),
            else_=0,
        )
        sync_run_failing_stage = case(
            (SyncRunModel.status.in_(_SYNC_RUN_FAILED_STATUSES), IpFailureStage.INGEST.value),
            else_=_null_str(),
        )

        outbound_is_http_error = OutboundRecordModel.response_status_code >= _HTTP_ERROR_STATUS_MIN
        outbound_is_dead_letter = OutboundRecordModel.status == IpTraceStatus.DEAD_LETTERED.value
        outbound_is_failed_cond = (
            outbound_is_dead_letter
            | (OutboundRecordModel.status == OutboundDispatchStatus.FAILED.value)
            | outbound_is_http_error
        )
        outbound_status_expr = case(
            (outbound_is_dead_letter, IpTraceStatus.DEAD_LETTERED.value),
            (
                OutboundRecordModel.status == OutboundDispatchStatus.FAILED.value,
                IpTraceStatus.FAILED.value,
            ),
            (outbound_is_http_error, IpTraceStatus.FAILED.value),
            (
                OutboundRecordModel.status == OutboundDispatchStatus.IN_FLIGHT.value,
                IpTraceStatus.PENDING.value,
            ),
            (
                OutboundRecordModel.status == OutboundDispatchStatus.RATE_LIMITED.value,
                IpTraceStatus.RETRY_SCHEDULED.value,
            ),
            else_=OutboundRecordModel.status,
        )
        outbound_is_failure = case((outbound_is_failed_cond, 1), else_=0)
        outbound_failing_stage = case(
            (outbound_is_failed_cond, IpFailureStage.DISPATCH.value),
            else_=_null_str(),
        )

        manifest_status_expr = case(
            (
                BatchManifestModel.status == BatchManifestStatus.PROCESSING.value,
                IpTraceStatus.PENDING.value,
            ),
            (
                BatchManifestModel.status == BatchManifestStatus.COMPLETED.value,
                IpTraceStatus.PROCESSED.value,
            ),
            (
                BatchManifestModel.status == BatchManifestStatus.FAILED.value,
                IpTraceStatus.FAILED.value,
            ),
            (
                BatchManifestModel.status == BatchManifestStatus.QUARANTINED.value,
                IpTraceStatus.DEAD_LETTERED.value,
            ),
            else_=IpTraceStatus.INGESTED.value,
        )
        manifest_is_failure = case(
            (
                BatchManifestModel.status.in_(
                    (BatchManifestStatus.FAILED.value, BatchManifestStatus.QUARANTINED.value)
                ),
                1,
            ),
            else_=0,
        )
        manifest_failing_stage = case(
            (
                BatchManifestModel.status.in_(
                    (BatchManifestStatus.FAILED.value, BatchManifestStatus.QUARANTINED.value)
                ),
                IpFailureStage.NORMALIZE.value,
            ),
            else_=_null_str(),
        )

        branches: list[
            Select[
                tuple[
                    str,
                    int,
                    str,
                    str,
                    datetime,
                    str,
                    str | None,
                    int,
                    str | None,
                    str | None,
                    str | None,
                    int,
                ]
            ]
        ] = [
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=SyncRunModel.tenant_id,
                trace_id_col=SyncRunModel.trace_id,
                stage_rank=IpStageRank.INGEST,
                primary_layer=PipelineStage.INGEST,
                status_expr=sync_run_status_expr,
                event_ts_col=SyncRunModel.created_at,
                entity_type_col=SyncRunModel.stream,
                correlation_id_col=SyncRunModel.correlation_id,
                replay_count_expr=literal(0, type_=Integer()),
                parent_trace_id_expr=_null_str(),
                original_trace_id_expr=SyncRunModel.trace_id,
                failing_stage_expr=sync_run_failing_stage,
                is_failure_expr=sync_run_is_failure,
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=InboundRecordModel.tenant_id,
                trace_id_col=InboundRecordModel.trace_id,
                stage_rank=IpStageRank.INGEST,
                primary_layer=PipelineStage.INGEST,
                status_expr=inbound_status_expr,
                event_ts_col=InboundRecordModel.received_at,
                entity_type_col=InboundRecordModel.stream_name,
                correlation_id_col=InboundRecordModel.correlation_id,
                replay_count_expr=InboundRecordModel.replay_count,
                parent_trace_id_expr=InboundRecordModel.parent_trace_id,
                original_trace_id_expr=InboundRecordModel.original_trace_id,
                failing_stage_expr=inbound_failing_stage,
                is_failure_expr=inbound_is_failure,
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=ReplicaRecordModel.tenant_id,
                trace_id_col=ReplicaRecordModel.trace_id,
                stage_rank=IpStageRank.REPLICA,
                primary_layer=PipelineStage.REPLICA,
                status_expr=literal(IpTraceStatus.REPLICATED.value, type_=String(32)),
                event_ts_col=ReplicaRecordModel.updated_at,
                entity_type_col=ReplicaRecordModel.stream,
                correlation_id_col=ReplicaRecordModel.correlation_id,
                replay_count_expr=ReplicaRecordModel.replay_count,
                parent_trace_id_expr=ReplicaRecordModel.parent_trace_id,
                original_trace_id_expr=ReplicaRecordModel.original_trace_id,
                failing_stage_expr=_null_str(),
                is_failure_expr=literal(0, type_=Integer()),
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=ReplicaRejectionModel.tenant_id,
                trace_id_col=ReplicaRejectionModel.trace_id,
                stage_rank=IpStageRank.REPLICA,
                primary_layer=PipelineStage.REPLICA,
                status_expr=literal(IpTraceStatus.REJECTED.value, type_=String(32)),
                event_ts_col=ReplicaRejectionModel.created_at,
                entity_type_col=ReplicaRejectionModel.stream,
                correlation_id_col=ReplicaRejectionModel.correlation_id,
                replay_count_expr=ReplicaRejectionModel.replay_count,
                parent_trace_id_expr=ReplicaRejectionModel.parent_trace_id,
                original_trace_id_expr=ReplicaRejectionModel.original_trace_id,
                failing_stage_expr=literal(IpFailureStage.REPLICA.value, type_=String(32)),
                is_failure_expr=literal(1, type_=Integer()),
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=NormalizationLedgerModel.tenant_id,
                trace_id_col=NormalizationLedgerModel.trace_id,
                stage_rank=IpStageRank.NORMALIZE,
                primary_layer=PipelineStage.NORMALIZE,
                status_expr=literal(IpTraceStatus.NORMALIZED.value, type_=String(32)),
                event_ts_col=NormalizationLedgerModel.created_at,
                entity_type_col=NormalizationLedgerModel.produced_canonical_refs[0][
                    "canonical_type"
                ].astext,
                correlation_id_col=NormalizationLedgerModel.correlation_id,
                replay_count_expr=literal(0, type_=Integer()),
                parent_trace_id_expr=_null_str(),
                original_trace_id_expr=_null_str(),
                failing_stage_expr=_null_str(),
                is_failure_expr=literal(0, type_=Integer()),
                extra_where=(
                    NormalizationLedgerModel.outcome == NormalizationOutcome.NORMALIZED.value,
                ),
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=NormalizationRejectionModel.tenant_id,
                trace_id_col=NormalizationRejectionModel.trace_id,
                stage_rank=IpStageRank.NORMALIZE,
                primary_layer=PipelineStage.NORMALIZE,
                status_expr=literal(IpTraceStatus.REJECTED.value, type_=String(32)),
                event_ts_col=NormalizationRejectionModel.created_at,
                entity_type_col=NormalizationRejectionModel.stream,
                correlation_id_col=NormalizationRejectionModel.correlation_id,
                replay_count_expr=literal(0, type_=Integer()),
                parent_trace_id_expr=_null_str(),
                original_trace_id_expr=_null_str(),
                failing_stage_expr=literal(IpFailureStage.NORMALIZE.value, type_=String(32)),
                is_failure_expr=literal(1, type_=Integer()),
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=BatchManifestModel.tenant_id,
                trace_id_col=BatchManifestModel.trace_id,
                stage_rank=IpStageRank.NORMALIZE,
                primary_layer=PipelineStage.NORMALIZE,
                status_expr=manifest_status_expr,
                event_ts_col=BatchManifestModel.created_at,
                entity_type_col=BatchManifestModel.stream_name,
                correlation_id_col=BatchManifestModel.correlation_id,
                replay_count_expr=BatchManifestModel.replay_count,
                parent_trace_id_expr=BatchManifestModel.parent_trace_id,
                original_trace_id_expr=BatchManifestModel.original_trace_id,
                failing_stage_expr=manifest_failing_stage,
                is_failure_expr=manifest_is_failure,
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=OutboundRecordModel.tenant_id,
                trace_id_col=OutboundRecordModel.trace_id,
                stage_rank=IpStageRank.DELIVER,
                primary_layer=PipelineStage.DELIVER,
                status_expr=outbound_status_expr,
                event_ts_col=OutboundRecordModel.sent_at,
                entity_type_col=OutboundRecordModel.stream_name,
                correlation_id_col=OutboundRecordModel.correlation_id,
                replay_count_expr=OutboundRecordModel.replay_count,
                parent_trace_id_expr=OutboundRecordModel.parent_trace_id,
                original_trace_id_expr=OutboundRecordModel.original_trace_id,
                failing_stage_expr=outbound_failing_stage,
                is_failure_expr=outbound_is_failure,
            ),
            _typed_stage_select(
                tenant_id=criteria.tenant_id,
                created_after=criteria.created_after,
                created_before=criteria.created_before,
                filter_tenant_col=QuarantineRecordModel.tenant_id,
                trace_id_col=QuarantineRecordModel.trace_id,
                stage_rank=IpStageRank.DELIVER,
                primary_layer=PipelineStage.DELIVER,
                status_expr=literal(IpTraceStatus.DEAD_LETTERED.value, type_=String(32)),
                event_ts_col=QuarantineRecordModel.quarantined_at,
                entity_type_col=QuarantineRecordModel.stream_name,
                correlation_id_col=QuarantineRecordModel.correlation_id,
                replay_count_expr=literal(0, type_=Integer()),
                parent_trace_id_expr=_null_str(),
                original_trace_id_expr=_null_str(),
                failing_stage_expr=literal(IpFailureStage.DISPATCH.value, type_=String(32)),
                is_failure_expr=literal(1, type_=Integer()),
            ),
        ]

        if self._workflow_run_columns is not None:
            wf = self._workflow_run_columns
            wf_status_expr = case(
                (wf.status.in_(_WF_PENDING_STATUSES), IpTraceStatus.PENDING.value),
                (wf.status == RunStatus.SUCCEEDED.value, IpTraceStatus.PROCESSED.value),
                (wf.status.in_(_WF_FAILED_STATUSES), IpTraceStatus.FAILED.value),
                else_=IpTraceStatus.UNKNOWN.value,
            )
            wf_is_failure = case((wf.status.in_(_WF_FAILED_STATUSES), 1), else_=0)
            wf_failing_stage = case(
                (wf.status.in_(_WF_FAILED_STATUSES), IpFailureStage.HYDRATE.value),
                else_=_null_str(),
            )
            branches.append(
                _typed_stage_select(
                    tenant_id=criteria.tenant_id,
                    created_after=criteria.created_after,
                    created_before=criteria.created_before,
                    filter_tenant_col=wf.tenant_id,
                    trace_id_col=wf.trace_id,
                    stage_rank=IpStageRank.HYDRATE,
                    primary_layer=PipelineStage.HYDRATE,
                    status_expr=wf_status_expr,
                    event_ts_col=wf.created_at,
                    entity_type_col=wf.workflow_id,
                    correlation_id_col=wf.correlation_id,
                    replay_count_expr=wf.replay_count,
                    parent_trace_id_expr=wf.parent_trace_id,
                    original_trace_id_expr=wf.original_trace_id,
                    failing_stage_expr=wf_failing_stage,
                    is_failure_expr=wf_is_failure,
                )
            )

        candidates_cte = union_all(*branches).cte("ip_dashboard_stage_candidates")
        return (
            select(
                candidates_cte.c.trace_id,
                candidates_cte.c.primary_layer,
                candidates_cte.c.status,
                candidates_cte.c.event_ts,
                candidates_cte.c.entity_type,
                candidates_cte.c.correlation_id,
                func.max(candidates_cte.c.replay_count)
                .over(partition_by=candidates_cte.c.trace_id)
                .label("replay_count"),
                func.max(candidates_cte.c.parent_trace_id)
                .over(partition_by=candidates_cte.c.trace_id)
                .label("parent_trace_id"),
                func.max(candidates_cte.c.original_trace_id)
                .over(partition_by=candidates_cte.c.trace_id)
                .label("original_trace_id"),
                candidates_cte.c.failing_stage,
            )
            .distinct(candidates_cte.c.trace_id)
            .order_by(
                candidates_cte.c.trace_id.asc(),
                candidates_cte.c.stage_rank.desc(),
                candidates_cte.c.is_failure.desc(),
                candidates_cte.c.event_ts.desc(),
                candidates_cte.c.status.asc(),
            )
            .cte("ip_dashboard_deduped_traces")
            .prefix_with("MATERIALIZED")
        )

    @staticmethod
    def _build_bucket_expr(
        event_ts_col: SQLColumnExpression[datetime],
        granularity: TimeBucketGranularity,
    ) -> SQLColumnExpression[datetime]:
        if granularity == TimeBucketGranularity.FIFTEEN_MINUTES:
            return func.date_bin(
                literal(get_bucket_step(granularity), type_=Interval()),
                event_ts_col,
                literal(_EPOCH_UTC, type_=DateTime(timezone=True)),
            ).label("bucket_start")
        return func.date_trunc(
            literal(granularity.value),
            event_ts_col,
            literal("UTC"),
        ).label("bucket_start")

    async def get_dashboard_summary(
        self, criteria: IpDashboardCriteria
    ) -> IpTraceDashboardAggregation:
        deduped_cte = self._build_deduped_traces_cte(criteria)
        in_progress_filter = and_(
            ~deduped_cte.c.status.in_(_FAILED_STATUS_VALUES),
            ~deduped_cte.c.status.in_(_SUCCEEDED_STATUS_VALUES),
        )
        stalled_filter = and_(
            in_progress_filter,
            deduped_cte.c.event_ts <= criteria.stalled_cutoff,
        )
        recent_limit = min(max(1, criteria.recent_limit), MAX_IP_DASHBOARD_RECENT_LIMIT)

        kpi_cte = (
            select(
                func.count().label("total_traces"),
                func.count()
                .filter(deduped_cte.c.status.in_(_SUCCEEDED_STATUS_VALUES))
                .label("succeeded_traces"),
                func.count()
                .filter(deduped_cte.c.status.in_(_FAILED_STATUS_VALUES))
                .label("failed_traces"),
                func.count().filter(in_progress_filter).label("in_progress_traces"),
                func.count().filter(stalled_filter).label("stalled_traces"),
                func.count().filter(deduped_cte.c.replay_count > 0).label("replayed_traces"),
                func.count()
                .filter(deduped_cte.c.failing_stage == IpFailureStage.INGEST.value)
                .label("failed_ingest"),
                func.count()
                .filter(deduped_cte.c.failing_stage == IpFailureStage.REPLICA.value)
                .label("failed_replica"),
                func.count()
                .filter(deduped_cte.c.failing_stage == IpFailureStage.NORMALIZE.value)
                .label("failed_normalize"),
                func.count()
                .filter(deduped_cte.c.failing_stage == IpFailureStage.HYDRATE.value)
                .label("failed_hydrate"),
                func.count()
                .filter(deduped_cte.c.failing_stage == IpFailureStage.DISPATCH.value)
                .label("failed_dispatch"),
            )
            .select_from(deduped_cte)
            .cte("ip_dashboard_kpis")
        )

        bucket_expr = self._build_bucket_expr(deduped_cte.c.event_ts, criteria.granularity)
        normalized_entity_type = func.coalesce(
            func.nullif(func.btrim(deduped_cte.c.entity_type), ""),
            literal(UNKNOWN_CATEGORY),
        ).label("entity_type")
        series_cte = (
            select(
                bucket_expr,
                normalized_entity_type,
                func.count().label("total"),
                func.count()
                .filter(deduped_cte.c.status.in_(_SUCCEEDED_STATUS_VALUES))
                .label("succeeded"),
                func.count()
                .filter(deduped_cte.c.status.in_(_FAILED_STATUS_VALUES))
                .label("failed"),
                func.count().filter(in_progress_filter).label("in_progress"),
            )
            .select_from(deduped_cte)
            .group_by(bucket_expr, normalized_entity_type)
            .cte("ip_dashboard_series_rows")
        )

        is_failed_expr = case(
            (deduped_cte.c.status.in_(_FAILED_STATUS_VALUES), 1),
            else_=0,
        ).label("is_failed")
        attention_cte = (
            select(
                deduped_cte.c.trace_id,
                deduped_cte.c.correlation_id,
                deduped_cte.c.status,
                deduped_cte.c.primary_layer,
                deduped_cte.c.event_ts,
                deduped_cte.c.replay_count,
                deduped_cte.c.parent_trace_id,
                deduped_cte.c.original_trace_id,
                is_failed_expr,
            )
            .select_from(deduped_cte)
            .where(deduped_cte.c.status.in_(_FAILED_STATUS_VALUES) | stalled_filter)
            .order_by(
                is_failed_expr.desc(),
                deduped_cte.c.event_ts.desc(),
                deduped_cte.c.trace_id.desc(),
            )
            .limit(recent_limit)
            .cte("ip_dashboard_attention_rows")
        )

        recent_cte = (
            select(
                deduped_cte.c.trace_id,
                deduped_cte.c.correlation_id,
                deduped_cte.c.status,
                deduped_cte.c.primary_layer,
                deduped_cte.c.event_ts,
                deduped_cte.c.replay_count,
                deduped_cte.c.parent_trace_id,
                deduped_cte.c.original_trace_id,
            )
            .select_from(deduped_cte)
            .order_by(
                deduped_cte.c.event_ts.desc(),
                deduped_cte.c.trace_id.desc(),
            )
            .limit(recent_limit)
            .cte("ip_dashboard_recent_rows")
        )

        empty_jsonb_array = cast(literal("[]"), JSONB)
        series_json_subq = (
            select(
                func.coalesce(
                    func.jsonb_agg(
                        aggregate_order_by(
                            func.jsonb_build_object(
                                "bucket_start",
                                series_cte.c.bucket_start,
                                "entity_type",
                                series_cte.c.entity_type,
                                "total",
                                series_cte.c.total,
                                "succeeded",
                                series_cte.c.succeeded,
                                "failed",
                                series_cte.c.failed,
                                "in_progress",
                                series_cte.c.in_progress,
                            ),
                            series_cte.c.bucket_start.asc(),
                            series_cte.c.entity_type.asc(),
                        )
                    ),
                    empty_jsonb_array,
                )
            )
            .select_from(series_cte)
            .scalar_subquery()
        )
        attention_json_subq = (
            select(
                func.coalesce(
                    func.jsonb_agg(
                        aggregate_order_by(
                            func.jsonb_build_object(
                                "trace_id",
                                attention_cte.c.trace_id,
                                "correlation_id",
                                attention_cte.c.correlation_id,
                                "status",
                                attention_cte.c.status,
                                "primary_layer",
                                attention_cte.c.primary_layer,
                                "event_ts",
                                attention_cte.c.event_ts,
                                "replay_count",
                                attention_cte.c.replay_count,
                                "parent_trace_id",
                                attention_cte.c.parent_trace_id,
                                "original_trace_id",
                                attention_cte.c.original_trace_id,
                            ),
                            attention_cte.c.is_failed.desc(),
                            attention_cte.c.event_ts.desc(),
                            attention_cte.c.trace_id.desc(),
                        )
                    ),
                    empty_jsonb_array,
                )
            )
            .select_from(attention_cte)
            .scalar_subquery()
        )
        recent_json_subq = (
            select(
                func.coalesce(
                    func.jsonb_agg(
                        aggregate_order_by(
                            func.jsonb_build_object(
                                "trace_id",
                                recent_cte.c.trace_id,
                                "correlation_id",
                                recent_cte.c.correlation_id,
                                "status",
                                recent_cte.c.status,
                                "primary_layer",
                                recent_cte.c.primary_layer,
                                "event_ts",
                                recent_cte.c.event_ts,
                                "replay_count",
                                recent_cte.c.replay_count,
                                "parent_trace_id",
                                recent_cte.c.parent_trace_id,
                                "original_trace_id",
                                recent_cte.c.original_trace_id,
                            ),
                            recent_cte.c.event_ts.desc(),
                            recent_cte.c.trace_id.desc(),
                        )
                    ),
                    empty_jsonb_array,
                )
            )
            .select_from(recent_cte)
            .scalar_subquery()
        )

        unified_stmt = select(
            kpi_cte.c.total_traces,
            kpi_cte.c.succeeded_traces,
            kpi_cte.c.failed_traces,
            kpi_cte.c.in_progress_traces,
            kpi_cte.c.stalled_traces,
            kpi_cte.c.replayed_traces,
            kpi_cte.c.failed_ingest,
            kpi_cte.c.failed_replica,
            kpi_cte.c.failed_normalize,
            kpi_cte.c.failed_hydrate,
            kpi_cte.c.failed_dispatch,
            series_json_subq.label("series_json"),
            attention_json_subq.label("attention_json"),
            recent_json_subq.label("recent_json"),
        ).select_from(kpi_cte)

        row = (await self.session.execute(unified_stmt)).mappings().one()
        total_traces = _parse_int(row["total_traces"])
        succeeded_traces = _parse_int(row["succeeded_traces"])
        failed_traces = _parse_int(row["failed_traces"])
        in_progress_traces = _parse_int(row["in_progress_traces"])
        stalled_traces = _parse_int(row["stalled_traces"])
        replayed_traces = _parse_int(row["replayed_traces"])

        metrics = IpTraceWindowMetrics(
            total_traces=total_traces,
            succeeded_traces=succeeded_traces,
            failed_traces=failed_traces,
            in_progress_traces=in_progress_traces,
            stalled_traces=stalled_traces,
            replayed_traces=replayed_traces,
            success_rate_pct=compute_rate_pct(succeeded_traces, succeeded_traces + failed_traces),
            failed_by_stage=IpStageFailureBreakdown(
                ingest=_parse_int(row["failed_ingest"]),
                replica=_parse_int(row["failed_replica"]),
                normalize=_parse_int(row["failed_normalize"]),
                hydrate=_parse_int(row["failed_hydrate"]),
                dispatch=_parse_int(row["failed_dispatch"]),
            ),
        )

        if total_traces == 0:
            return IpTraceDashboardAggregation(
                metrics=metrics,
                volume_series=build_empty_volume_series(criteria),
                entity_types=(),
                attention_traces=(),
                recent_traces=(),
            )

        series_rows = _decode_series_rows(row["series_json"])
        volume_series, entity_types = build_volume_series_and_entity_types(series_rows, criteria)
        attention_traces = _decode_trace_items(row["attention_json"])
        recent_traces = _decode_trace_items(row["recent_json"])

        return IpTraceDashboardAggregation(
            metrics=metrics,
            volume_series=volume_series,
            entity_types=entity_types,
            attention_traces=attention_traces,
            recent_traces=recent_traces,
        )


__all__ = ["SqlAlchemyTraceDashboardQueryRepository", "WorkflowRunColumns"]
