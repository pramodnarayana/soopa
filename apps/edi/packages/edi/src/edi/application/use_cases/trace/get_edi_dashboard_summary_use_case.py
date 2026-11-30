"""CQRS Read Use Case for the Tenant EDI Operations Dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from edi.application.use_cases.trace.list_transactions_use_case import TransactionSummaryDTO
from edi.domain.transaction.dashboard import (
    DashboardTimeWindow,
    TransactionDashboardCriteria,
    TransactionDashboardSummary,
    resolve_dashboard_window_bounds,
)
from edi.ports.outbound.transaction_query_repository import TransactionQueryRepositoryPort


class TransactionDashboardUnitOfWorkPort(Protocol):
    """Focused read-only UoW protocol for dashboard transaction queries (ISP)."""

    @property
    def transactions(self) -> TransactionQueryRepositoryPort: ...


@dataclass(frozen=True, kw_only=True)
class GetEdiDashboardSummaryQuery:
    """Co-located CQRS query DTO for the Tenant EDI Operations Dashboard."""

    tenant_id: str
    window: DashboardTimeWindow = DashboardTimeWindow.HOURS_24
    recent_limit: int = 8
    doc_type_limit: int = 8
    now: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class StageFailureBreakdownDTO:
    """Failed transaction counts grouped by failing pipeline stage."""

    ingest: int
    transform: int
    delivery: int


@dataclass(frozen=True, kw_only=True)
class DashboardKpisDTO:
    """Headline operational KPIs for the selected time window."""

    total_transactions: int
    inbound_count: int
    outbound_count: int
    delivered_count: int
    failed_count: int
    in_progress_count: int
    replayed_count: int
    success_rate_pct: float | None
    failed_by_stage: StageFailureBreakdownDTO


@dataclass(frozen=True, kw_only=True)
class VolumeSeriesBucketDTO:
    """Single UTC time-bucketed transaction volume snapshot."""

    bucket_start: datetime
    total: int
    inbound: int
    outbound: int
    delivered: int
    failed: int
    in_progress: int


@dataclass(frozen=True, kw_only=True)
class DocumentTypeBreakdownDTO:
    """Aggregated volume and outcome breakdown for an EDI document type."""

    transaction_type: str
    total_count: int
    inbound_count: int
    outbound_count: int
    delivered_count: int
    failed_count: int
    in_progress_count: int


@dataclass(frozen=True, kw_only=True)
class PipelineStageHealthDTO:
    """Execution state distribution for one canonical EDI pipeline stage."""

    stage: str
    completed_count: int
    failed_count: int
    pending_count: int
    skipped_count: int


@dataclass(frozen=True, kw_only=True)
class EdiDashboardSummaryDTO:
    """Complete read DTO returned to the Tenant EDI Dashboard adapter."""

    window: str
    granularity: str
    window_start: datetime
    window_end: datetime
    kpis: DashboardKpisDTO
    volume_series: tuple[VolumeSeriesBucketDTO, ...]
    document_types: tuple[DocumentTypeBreakdownDTO, ...]
    stage_health: tuple[PipelineStageHealthDTO, ...]
    attention_transactions: tuple[TransactionSummaryDTO, ...]
    recent_transactions: tuple[TransactionSummaryDTO, ...]

    @classmethod
    def from_domain(cls, summary: TransactionDashboardSummary) -> EdiDashboardSummaryDTO:
        return cls(
            window=summary.window.value,
            granularity=summary.granularity.value,
            window_start=summary.window_start,
            window_end=summary.window_end,
            kpis=DashboardKpisDTO(
                total_transactions=summary.kpis.total_transactions,
                inbound_count=summary.kpis.inbound_count,
                outbound_count=summary.kpis.outbound_count,
                delivered_count=summary.kpis.delivered_count,
                failed_count=summary.kpis.failed_count,
                in_progress_count=summary.kpis.in_progress_count,
                replayed_count=summary.kpis.replayed_count,
                success_rate_pct=summary.kpis.success_rate_pct,
                failed_by_stage=StageFailureBreakdownDTO(
                    ingest=summary.kpis.failed_by_stage.ingest,
                    transform=summary.kpis.failed_by_stage.transform,
                    delivery=summary.kpis.failed_by_stage.delivery,
                ),
            ),
            volume_series=tuple(
                VolumeSeriesBucketDTO(
                    bucket_start=bucket.bucket_start,
                    total=bucket.total,
                    inbound=bucket.inbound,
                    outbound=bucket.outbound,
                    delivered=bucket.delivered,
                    failed=bucket.failed,
                    in_progress=bucket.in_progress,
                )
                for bucket in summary.volume_series
            ),
            document_types=tuple(
                DocumentTypeBreakdownDTO(
                    transaction_type=item.transaction_type,
                    total_count=item.total_count,
                    inbound_count=item.inbound_count,
                    outbound_count=item.outbound_count,
                    delivered_count=item.delivered_count,
                    failed_count=item.failed_count,
                    in_progress_count=item.in_progress_count,
                )
                for item in summary.document_types
            ),
            stage_health=tuple(
                PipelineStageHealthDTO(
                    stage=item.stage.value,
                    completed_count=item.completed_count,
                    failed_count=item.failed_count,
                    pending_count=item.pending_count,
                    skipped_count=item.skipped_count,
                )
                for item in summary.stage_health
            ),
            attention_transactions=tuple(
                TransactionSummaryDTO.from_domain(item) for item in summary.attention_transactions
            ),
            recent_transactions=tuple(
                TransactionSummaryDTO.from_domain(item) for item in summary.recent_transactions
            ),
        )


class GetEdiDashboardSummaryUseCase:
    """Computes pure-transaction operational telemetry for the Tenant EDI Dashboard."""

    def __init__(self, uow: TransactionDashboardUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: GetEdiDashboardSummaryQuery) -> EdiDashboardSummaryDTO:
        bounds = resolve_dashboard_window_bounds(query.window, now=query.now)
        summary = await self._uow.transactions.get_dashboard_summary(
            TransactionDashboardCriteria(
                tenant_id=query.tenant_id,
                window=bounds.window,
                granularity=bounds.granularity,
                created_after=bounds.start_at,
                created_before=bounds.end_at,
                bucket_starts=bounds.bucket_starts,
                recent_limit=query.recent_limit,
                doc_type_limit=query.doc_type_limit,
            )
        )
        return EdiDashboardSummaryDTO.from_domain(summary)


__all__ = [
    "DashboardKpisDTO",
    "DocumentTypeBreakdownDTO",
    "EdiDashboardSummaryDTO",
    "GetEdiDashboardSummaryQuery",
    "GetEdiDashboardSummaryUseCase",
    "PipelineStageHealthDTO",
    "StageFailureBreakdownDTO",
    "VolumeSeriesBucketDTO",
]
