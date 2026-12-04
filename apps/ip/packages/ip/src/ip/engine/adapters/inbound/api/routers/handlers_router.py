"""FastAPI router for Hub-and-Spoke Integration Handler catalog introspection."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_handler_registry,
    require_flows_read,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import from_ip_error
from ip.engine.adapters.inbound.api.dtos.stitch_dtos import HandlerHttpResponse
from ip.engine.application.use_cases.stitch import (
    GetHandlerQuery,
    GetHandlerUseCase,
    HandlerSummaryDTO,
    ListHandlersUseCase,
)
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/handlers",
    tags=["IP - Handlers"],
)


def to_handler_http_response(dto: HandlerSummaryDTO) -> HandlerHttpResponse:
    """Maps a HandlerSummaryDTO to HandlerHttpResponse."""
    return HandlerHttpResponse(
        id=dto.id,
        name=dto.name,
        description=dto.description,
        priority=dto.priority,
        timeout_seconds=dto.timeout_seconds,
        tags=list(dto.tags),
    )


@router.get("", response_model=list[HandlerHttpResponse])
async def list_handlers(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_read)],
    handler_registry: Annotated[HandlerRegistryPort, Depends(get_handler_registry)],
) -> list[HandlerHttpResponse]:
    """Lists all registered Hub-and-Spoke integration handlers available for Stitch bindings."""
    logger.info("http_list_handlers.received", tenant_id=effective_tenant_id)
    use_case = ListHandlersUseCase(handler_registry=handler_registry)
    dtos = use_case.execute()
    logger.info(
        "http_list_handlers.completed",
        tenant_id=effective_tenant_id,
        handler_count=len(dtos),
    )
    return [to_handler_http_response(dto) for dto in dtos]


@router.get("/{handler_id}", response_model=HandlerHttpResponse)
async def get_handler(
    handler_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_read)],
    handler_registry: Annotated[HandlerRegistryPort, Depends(get_handler_registry)],
) -> HandlerHttpResponse | JSONResponse:
    """Retrieves metadata for a single registered Hub-and-Spoke integration handler."""
    logger.info(
        "http_get_handler.received",
        tenant_id=effective_tenant_id,
        handler_id=handler_id,
    )
    use_case = GetHandlerUseCase(handler_registry=handler_registry)
    res = use_case.execute(GetHandlerQuery(handler_id=handler_id))
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_get_handler.failed",
            tenant_id=effective_tenant_id,
            handler_id=handler_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    dto = res.unwrap()
    logger.info("http_get_handler.completed", tenant_id=effective_tenant_id, handler_id=dto.id)
    return to_handler_http_response(dto)


__all__ = ["router", "to_handler_http_response"]
