"""FastAPI HTTP router for Global Entity Map (GEM) Crosswalk listing, reconciliation, and confirmation."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query, Response, status
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_ip_data_plane_uow_provider,
    require_canonical_records_read,
    require_sync_trigger,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import ApiErrorHttpResponse, from_ip_error
from ip.engine.adapters.inbound.api.dtos.gem_dtos import (
    ConfirmGemMatchHttpRequest,
    GemEntryHttpResponse,
    ReconcileGemHttpRequest,
    ReconcileGemHttpResponse,
)
from ip.engine.application.use_cases.gem import (
    ConfirmGemMatchCommand,
    ConfirmGemMatchUseCase,
    GemEntryDTO,
    ListGemEntriesQuery,
    ListGemEntriesUseCase,
    ReconcileEntityCrosswalkCommand,
    ReconcileEntityCrosswalkUseCase,
)
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/gem",
    tags=["Integration Platform - Global Entity Map (GEM)"],
)


def _to_http_entry(dto: GemEntryDTO) -> GemEntryHttpResponse:
    return GemEntryHttpResponse(
        id=dto.id,
        tenant_id=dto.tenant_id,
        trace_id=dto.trace_id,
        correlation_id=dto.correlation_id,
        entity_domain=dto.entity_domain,
        canonical_id=dto.canonical_id,
        source_connection_id=dto.source_connection_id,
        source_entity_id=dto.source_entity_id,
        dest_connection_id=dto.dest_connection_id,
        dest_entity_id=dto.dest_entity_id,
        natural_key=dto.natural_key,
        match_status=dto.match_status,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
    )


@router.get(
    "",
    response_model=list[GemEntryHttpResponse],
    responses={status.HTTP_400_BAD_REQUEST: {"model": ApiErrorHttpResponse}},
    status_code=status.HTTP_200_OK,
)
async def list_gem_entries(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_canonical_records_read)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
    entity_domain: Annotated[str | None, Query()] = None,
    source_connection_id: Annotated[str | None, Query()] = None,
    dest_connection_id: Annotated[str | None, Query()] = None,
    match_status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[GemEntryHttpResponse] | Response:
    """Lists Global Entity Map crosswalk entries with optional domain, connection, and status filters."""
    use_case = ListGemEntriesUseCase(uow_provider=uow_provider)
    res = await use_case.execute(
        ListGemEntriesQuery(
            tenant_id=effective_tenant_id,
            entity_domain=entity_domain,
            source_connection_id=source_connection_id,
            dest_connection_id=dest_connection_id,
            match_status=match_status,
            limit=limit,
            offset=offset,
        )
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_list_gem_entries.failed",
            tenant_id=effective_tenant_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    return [_to_http_entry(item) for item in res.unwrap()]


@router.post(
    "/reconcile",
    response_model=ReconcileGemHttpResponse,
    responses={status.HTTP_400_BAD_REQUEST: {"model": ApiErrorHttpResponse}},
    status_code=status.HTTP_200_OK,
)
async def reconcile_gem_crosswalk(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    body: ReconcileGemHttpRequest,
    _identity: Annotated[IdentityContext, Depends(require_sync_trigger)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> ReconcileGemHttpResponse | Response:
    """Reconciles normalized records across source and destination connections by natural key."""
    use_case = ReconcileEntityCrosswalkUseCase(uow_provider=uow_provider)
    res = await use_case.execute(
        ReconcileEntityCrosswalkCommand(
            tenant_id=effective_tenant_id,
            entity_domain=body.entity_domain,
            source_connection_id=body.source_connection_id,
            dest_connection_id=body.dest_connection_id,
            natural_key_field=body.natural_key_field,
            chunk_size=body.chunk_size,
        )
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_reconcile_gem_crosswalk.failed",
            tenant_id=effective_tenant_id,
            entity_domain=body.entity_domain,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    dto = res.unwrap()
    return ReconcileGemHttpResponse(
        entity_domain=dto.entity_domain,
        source_connection_id=dto.source_connection_id,
        dest_connection_id=dto.dest_connection_id,
        natural_key_field=dto.natural_key_field,
        scanned_source_count=dto.scanned_source_count,
        indexed_dest_count=dto.indexed_dest_count,
        auto_matched_count=dto.auto_matched_count,
        unmatched_count=dto.unmatched_count,
        already_confirmed_count=dto.already_confirmed_count,
    )


@router.put(
    "/{gem_id}/confirm",
    response_model=GemEntryHttpResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ApiErrorHttpResponse},
        status.HTTP_404_NOT_FOUND: {"model": ApiErrorHttpResponse},
        status.HTTP_409_CONFLICT: {"model": ApiErrorHttpResponse},
    },
    status_code=status.HTTP_200_OK,
)
async def confirm_gem_match(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    gem_id: str,
    body: ConfirmGemMatchHttpRequest,
    identity: Annotated[IdentityContext, Depends(require_sync_trigger)],
    uow_provider: Annotated[
        IpDataPlaneUnitOfWorkProviderPort, Depends(get_ip_data_plane_uow_provider)
    ],
) -> GemEntryHttpResponse | Response:
    """Confirms a destination connection and external ID binding for a GEM crosswalk entry."""
    use_case = ConfirmGemMatchUseCase(uow_provider=uow_provider)
    res = await use_case.execute(
        ConfirmGemMatchCommand(
            tenant_id=effective_tenant_id,
            gem_id=gem_id,
            dest_connection_id=body.dest_connection_id,
            dest_entity_id=body.dest_entity_id,
            actor=identity.subject,
        )
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_confirm_gem_match.failed",
            tenant_id=effective_tenant_id,
            gem_id=gem_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    return _to_http_entry(res.unwrap())
