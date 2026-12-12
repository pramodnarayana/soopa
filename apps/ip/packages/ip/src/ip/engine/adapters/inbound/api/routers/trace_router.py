"""Inbound HTTP router for Integration Platform Trace Waterfall and Lineage."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query, Response, status
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_ip_data_plane_uow_provider,
    get_tiered_storage,
    require_traces_read,
    resolve_has_canonical_records_read,
    resolve_has_raw_records_read,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import (
    ApiErrorHttpResponse,
    from_ip_error,
)
from ip.engine.adapters.inbound.api.dtos.trace_dtos import (
    IpTraceHttpResponse,
    IpTraceLineageItemHttpResponse,
    TraceProjectionPolicy,
    map_ip_trace_dto_to_http,
    map_lineage_item_to_http,
)
from ip.engine.application.use_cases.trace.get_ip_trace_lineage_use_case import (
    GetIpTraceLineageQuery,
    GetIpTraceLineageUseCase,
    ListRecentTracesQuery,
    SearchTracesByCorrelationQuery,
)
from ip.engine.application.use_cases.trace.get_ip_trace_use_case import (
    GetIpTraceQuery,
    GetIpTraceUseCase,
)
from ip.engine.domain.trace import IpTraceStatus
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/traces",
    tags=["Integration Platform - Traces & Lineage"],
)


@router.get(
    "",
    response_model=list[IpTraceLineageItemHttpResponse],
    responses={status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse}},
    status_code=status.HTTP_200_OK,
)
async def list_recent_traces(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_traces_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    status_filter: Annotated[
        IpTraceStatus | None,
        Query(alias="status", description="Optional TraceStatus filter (e.g. FAILED, DELIVERED)"),
    ] = None,
    min_replay_count: Annotated[
        int | None,
        Query(
            ge=1,
            description="Optional minimum replay_count filter (e.g. 1 for replayed traces)",
        ),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[IpTraceLineageItemHttpResponse] | Response:
    """Lists recent trace summaries for the tenant Support Timeline."""
    _ = context
    log = logger.bind(
        tenant_id=effective_tenant_id,
        status_filter=status_filter.value if status_filter is not None else None,
        min_replay_count=min_replay_count,
        limit=limit,
    )
    log.info("ip_list_recent_traces.received")

    use_case = GetIpTraceLineageUseCase(uow_provider=uow_provider)
    result = await use_case.list_recent(
        ListRecentTracesQuery(
            tenant_id=effective_tenant_id,
            status=status_filter,
            min_replay_count=min_replay_count,
            limit=limit,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_list_recent_traces.failed", error_code=err.code.value)
        return from_ip_error(err)

    items = result.unwrap()
    log.info("ip_list_recent_traces.completed", count=len(items))
    return [map_lineage_item_to_http(item) for item in items]


@router.get(
    "/search",
    response_model=list[IpTraceLineageItemHttpResponse],
    responses={status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse}},
    status_code=status.HTTP_200_OK,
)
async def search_traces_by_correlation_id(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_traces_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    correlation_id: str = Query(
        ...,
        min_length=1,
        description="Business correlation key (e.g. external_id, order_id, invoice_no)",
    ),
    limit: int = Query(50, ge=1, le=200),
) -> list[IpTraceLineageItemHttpResponse] | Response:
    """Searches traces across Ingest, Replica, Normalize, and Deliver by business correlation ID."""
    _ = context
    log = logger.bind(tenant_id=effective_tenant_id, correlation_id=correlation_id, limit=limit)
    log.info("ip_search_traces_by_correlation.received")

    use_case = GetIpTraceLineageUseCase(uow_provider=uow_provider)
    result = await use_case.search_by_correlation_id(
        SearchTracesByCorrelationQuery(
            tenant_id=effective_tenant_id,
            correlation_id=correlation_id,
            limit=limit,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_search_traces_by_correlation.failed", error_code=err.code.value)
        return from_ip_error(err)

    items = result.unwrap()
    log.info("ip_search_traces_by_correlation.completed", match_count=len(items))
    return [map_lineage_item_to_http(item) for item in items]


@router.get(
    "/{trace_id}",
    response_model=IpTraceHttpResponse,
    responses={status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse}},
    status_code=status.HTTP_200_OK,
)
async def get_ip_trace(
    trace_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_traces_read)],
    can_read_raw: Annotated[bool, Depends(resolve_has_raw_records_read)],
    can_read_canonical: Annotated[bool, Depends(resolve_has_canonical_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    tiered_storage: Annotated[TieredStoragePort, Depends(get_tiered_storage)],
    hydrate_payloads: bool = Query(
        False,
        description="Hydrate offloaded S3 request/response bodies (requires ip:records:raw:read)",
    ),
    stage_limit: Annotated[
        int,
        Query(ge=1, le=200, description="Maximum rows returned per pipeline stage"),
    ] = 50,
) -> IpTraceHttpResponse | Response:
    """Fetches the bounded 5-layer trace snapshot with fail-closed raw wire redaction."""
    _ = context
    effective_hydrate = hydrate_payloads and can_read_raw
    log = logger.bind(
        tenant_id=effective_tenant_id,
        trace_id=trace_id,
        hydrate_payloads=effective_hydrate,
        can_read_raw=can_read_raw,
        can_read_canonical=can_read_canonical,
        stage_limit=stage_limit,
    )
    log.info("ip_get_trace.received")

    use_case = GetIpTraceUseCase(
        uow_provider=uow_provider,
        tiered_storage=tiered_storage,
    )
    result = await use_case.execute(
        GetIpTraceQuery(
            tenant_id=effective_tenant_id,
            trace_id=trace_id,
            hydrate_payloads=effective_hydrate,
            stage_limit=stage_limit,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_get_trace.not_found", error_code=err.code.value, reason=err.message)
        return from_ip_error(err, trace_id=trace_id)

    dto = result.unwrap()
    log.info(
        "ip_get_trace.completed",
        status=dto.status.value,
        has_inbound=dto.inbound_record is not None,
        replica_count=len(dto.replica_records),
        canonical_ref_count=len(dto.canonical_refs),
        outbound_count=len(dto.outbound_records),
        routing_decision_count=len(dto.stitch_routing_decisions),
    )
    return map_ip_trace_dto_to_http(
        dto,
        policy=TraceProjectionPolicy(
            can_read_raw=can_read_raw,
            can_read_canonical=can_read_canonical,
        ),
    )


@router.get(
    "/{trace_id}/lineage",
    response_model=list[IpTraceLineageItemHttpResponse],
    responses={status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse}},
    status_code=status.HTTP_200_OK,
)
async def get_ip_trace_lineage(
    trace_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    context: Annotated[IdentityContext, Depends(require_traces_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> list[IpTraceLineageItemHttpResponse] | Response:
    """Returns the chronological replay attempt lineage tree for a given trace."""
    _ = context
    log = logger.bind(tenant_id=effective_tenant_id, trace_id=trace_id)
    log.info("ip_get_trace_lineage.received")

    use_case = GetIpTraceLineageUseCase(uow_provider=uow_provider)
    result = await use_case.execute(
        GetIpTraceLineageQuery(
            tenant_id=effective_tenant_id,
            trace_id=trace_id,
        )
    )
    if result.is_err:
        err = result.unwrap_err()
        log.error("ip_get_trace_lineage.failed", error_code=err.code.value)
        return from_ip_error(err, trace_id=trace_id)

    items = result.unwrap()
    log.info("ip_get_trace_lineage.completed", attempt_count=len(items))
    return [map_lineage_item_to_http(item) for item in items]
