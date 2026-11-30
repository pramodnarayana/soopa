"""Tenant EDI Operations Dashboard HTTP router."""

from __future__ import annotations

from datetime import datetime

from edi.application.use_cases.trace.get_edi_dashboard_summary_use_case import (
    DashboardKpisDTO,
    DocumentTypeBreakdownDTO,
    GetEdiDashboardSummaryQuery,
    GetEdiDashboardSummaryUseCase,
    PipelineStageHealthDTO,
    VolumeSeriesBucketDTO,
)
from edi.application.use_cases.trace.list_transactions_use_case import TransactionSummaryDTO
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.transaction.dashboard import DashboardTimeWindow
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, Query
from identity.domain.authorization import Capability
from pydantic import BaseModel

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_data_plane_uow
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/edi/dashboard", tags=["tenant_dashboard"])

_REQUIRE_TRANSACTIONS_READ = Depends(
    RequireCapability(Capability.EDI_TRANSACTIONS_READ, app_slug=EDI_CONFIG_APP_ID)
)


class EdiDashboardSummaryResponse(BaseModel):
    """Typed HTTP response for the Tenant EDI Operations Dashboard."""

    window: str
    granularity: str
    window_start: datetime
    window_end: datetime
    kpis: DashboardKpisDTO
    volume_series: list[VolumeSeriesBucketDTO]
    document_types: list[DocumentTypeBreakdownDTO]
    stage_health: list[PipelineStageHealthDTO]
    attention_transactions: list[TransactionSummaryDTO]
    recent_transactions: list[TransactionSummaryDTO]


@router.get(
    "",
    response_model=EdiDashboardSummaryResponse,
    dependencies=[_REQUIRE_TRANSACTIONS_READ],
)
async def get_edi_dashboard_summary(
    tenant_id: str = Depends(get_current_tenant_id),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
    window: DashboardTimeWindow = Query(
        DashboardTimeWindow.HOURS_24,
        description="Rolling operational time window (24h, 7d, or 30d)",
    ),
) -> EdiDashboardSummaryResponse:
    """Return Data-Plane transaction operational KPIs, volume trend, mix, and recent feed."""
    async with uow:
        summary = await GetEdiDashboardSummaryUseCase(uow).execute(
            GetEdiDashboardSummaryQuery(
                tenant_id=tenant_id,
                window=window,
            )
        )
        return EdiDashboardSummaryResponse(
            window=summary.window,
            granularity=summary.granularity,
            window_start=summary.window_start,
            window_end=summary.window_end,
            kpis=summary.kpis,
            volume_series=list(summary.volume_series),
            document_types=list(summary.document_types),
            stage_health=list(summary.stage_health),
            attention_transactions=list(summary.attention_transactions),
            recent_transactions=list(summary.recent_transactions),
        )
