"""Inbound HTTP router for the Tenant Integration Platform Operations Dashboard."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query, Response, status
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_ip_control_plane_uow,
    get_ip_data_plane_uow_provider,
    require_traces_read,
)
from ip.engine.adapters.inbound.api.dtos.dashboard_dtos import (
    IpDashboardSummaryHttpResponse,
    map_ip_dashboard_summary_to_http,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import (
    ApiErrorHttpResponse,
    from_ip_error,
)
from ip.engine.application.use_cases.trace.get_ip_dashboard_summary_use_case import (
    GetIpDashboardSummaryQuery,
    GetIpDashboardSummaryUseCase,
)
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
from seedwork.domain.time_series import RollingTimeWindow

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/dashboard",
    tags=["Integration Platform - Dashboard"],
)


@router.get(
    "",
    response_model=IpDashboardSummaryHttpResponse,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorHttpResponse},
        status.HTTP_403_FORBIDDEN: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorHttpResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def get_ip_dashboard_summary(
    tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_traces_read)],
    cp_uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    dp_uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    window: Annotated[
        RollingTimeWindow,
        Query(description="Rolling operational time window (6h, 24h, 7d, or 30d)"),
    ] = RollingTimeWindow.HOURS_24,
) -> IpDashboardSummaryHttpResponse | Response:
    """Returns tenant-scoped Control Plane and Data Plane telemetry for the IP Overview."""
    log = logger.bind(tenant_id=tenant_id, subject=context.subject, window=window.value)
    log.info("ip_get_dashboard_summary.received")

    use_case = GetIpDashboardSummaryUseCase(
        cp_uow=cp_uow,
        dp_uow_provider=dp_uow_provider,
    )
    result = await use_case.execute(
        GetIpDashboardSummaryQuery(
            tenant_id=tenant_id,
            window=window,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error(
            "ip_get_dashboard_summary.failed",
            error_code=err.code.value,
            reason=err.message,
        )
        return from_ip_error(err)

    dto = result.unwrap()
    log.info(
        "ip_get_dashboard_summary.completed",
        total_traces=dto.kpis.total_traces,
        failed_traces=dto.kpis.failed_traces,
    )
    return map_ip_dashboard_summary_to_http(dto)
