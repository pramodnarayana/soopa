"""FastAPI router for Layer-4 tenant Stitch activations."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_blueprint_registry,
    get_catalog_registry,
    get_effective_ucp_tenant_id,
    get_ip_control_plane_uow,
    require_flows_read,
    require_flows_write,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import from_ip_error
from ip.engine.adapters.inbound.api.dtos.stitch_dtos import (
    RegisterStitchHttpRequest,
    StitchHttpResponse,
    UpdateStitchHttpRequest,
)
from ip.engine.adapters.inbound.api.routers.stitch_runs_router import (
    router as runs_router,
)
from ip.engine.application.use_cases.stitch import (
    DeleteStitchCommand,
    DeleteStitchUseCase,
    GetStitchQuery,
    GetStitchUseCase,
    ListStitchesQuery,
    ListStitchesUseCase,
    RegisterStitchCommand,
    RegisterStitchUseCase,
    StitchSummaryDTO,
    UpdateStitchCommand,
    UpdateStitchUseCase,
)
from ip.engine.domain.stitch.stitch import UNSET, StitchStatus
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.catalog_registry_port import CatalogRegistryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/stitches",
    tags=["IP - Stitches"],
)

# Mount sub-router for dispatch & runs before /{stitch_id} path parameters
router.include_router(runs_router)


def to_stitch_http_response(dto: StitchSummaryDTO) -> StitchHttpResponse:
    """Maps a StitchSummaryDTO to StitchHttpResponse."""
    return StitchHttpResponse(
        id=dto.id,
        tenant_id=dto.tenant_id,
        blueprint_id=dto.blueprint_id,
        blueprint_version=dto.blueprint_version,
        canonical_event_type=dto.canonical_event_type,
        status=StitchStatus(dto.status),
        is_active=dto.is_active,
        name=dto.name,
        description=dto.description,
        bindings={slot: list(ids) for slot, ids in sorted(dto.bindings.items())},
        source_connection_entity_id=dto.source_connection_entity_id,
        source_canonical_type=dto.source_canonical_type,
        mapping_spec_id=dto.mapping_spec_id,
        condition=dto.condition,
        config=dict(dto.config),
        idempotency_key_field=dto.idempotency_key_field,
        concurrency_key_field=dto.concurrency_key_field,
    )


@router.get("", response_model=list[StitchHttpResponse])
async def list_stitches(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_read)],
    uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    connection_id: Annotated[str | None, Query()] = None,
    blueprint_id: Annotated[str | None, Query()] = None,
    status_filter: Annotated[StitchStatus | None, Query(alias="status")] = None,
) -> list[StitchHttpResponse]:
    """Lists tenant-owned Stitches with optional connection, blueprint, and status filters."""
    logger.info("http_list_stitches.received", tenant_id=effective_tenant_id)
    use_case = ListStitchesUseCase(uow=uow)
    dtos = await use_case.execute(
        ListStitchesQuery(
            tenant_id=effective_tenant_id,
            connection_id=connection_id,
            blueprint_id=blueprint_id,
            status=status_filter,
        )
    )
    logger.info(
        "http_list_stitches.completed",
        tenant_id=effective_tenant_id,
        stitch_count=len(dtos),
    )
    return [to_stitch_http_response(s) for s in dtos]


@router.post(
    "",
    response_model=StitchHttpResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_stitch(
    body: RegisterStitchHttpRequest,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_write)],
    uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    blueprint_registry: Annotated[BlueprintRegistryPort, Depends(get_blueprint_registry)],
    catalog_registry: Annotated[CatalogRegistryPort, Depends(get_catalog_registry)],
) -> StitchHttpResponse | JSONResponse:
    """Creates a new tenant Stitch activation from a PUBLIC Workflow Blueprint."""
    logger.info(
        "http_register_stitch.received",
        tenant_id=effective_tenant_id,
        blueprint_id=body.blueprint_id,
        status=body.status.value,
    )
    use_case = RegisterStitchUseCase(
        uow=uow,
        blueprint_registry=blueprint_registry,
        catalog_registry=catalog_registry,
    )
    res = await use_case.execute(
        RegisterStitchCommand(
            tenant_id=effective_tenant_id,
            blueprint_id=body.blueprint_id,
            name=body.name,
            description=body.description,
            bindings=body.bindings,
            source_connection_entity_id=body.source_connection_entity_id,
            mapping_spec_id=body.mapping_spec_id,
            condition=body.condition,
            config=body.config,
            status=body.status,
        )
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_register_stitch.failed",
            tenant_id=effective_tenant_id,
            blueprint_id=body.blueprint_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    dto = res.unwrap()
    logger.info(
        "http_register_stitch.completed",
        tenant_id=effective_tenant_id,
        stitch_id=dto.id,
        blueprint_id=dto.blueprint_id,
    )
    return to_stitch_http_response(dto)


@router.get("/{stitch_id}", response_model=StitchHttpResponse)
async def get_stitch(
    stitch_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_read)],
    uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
) -> StitchHttpResponse | JSONResponse:
    """Retrieves a single tenant Stitch activation by ID."""
    logger.info("http_get_stitch.received", tenant_id=effective_tenant_id, stitch_id=stitch_id)
    use_case = GetStitchUseCase(uow=uow)
    res = await use_case.execute(GetStitchQuery(tenant_id=effective_tenant_id, stitch_id=stitch_id))
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_get_stitch.failed",
            tenant_id=effective_tenant_id,
            stitch_id=stitch_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    dto = res.unwrap()
    logger.info("http_get_stitch.completed", tenant_id=effective_tenant_id, stitch_id=stitch_id)
    return to_stitch_http_response(dto)


@router.patch("/{stitch_id}", response_model=StitchHttpResponse)
async def update_stitch(
    stitch_id: str,
    body: UpdateStitchHttpRequest,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_write)],
    uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    blueprint_registry: Annotated[BlueprintRegistryPort, Depends(get_blueprint_registry)],
    catalog_registry: Annotated[CatalogRegistryPort, Depends(get_catalog_registry)],
) -> StitchHttpResponse | JSONResponse:
    """Updates mutable properties, bindings, config, or lifecycle status of a Stitch in place."""
    logger.info("http_update_stitch.received", tenant_id=effective_tenant_id, stitch_id=stitch_id)
    use_case = UpdateStitchUseCase(
        uow=uow,
        blueprint_registry=blueprint_registry,
        catalog_registry=catalog_registry,
    )
    update_fields = body.model_fields_set
    res = await use_case.execute(
        UpdateStitchCommand(
            tenant_id=effective_tenant_id,
            stitch_id=stitch_id,
            blueprint_id=body.blueprint_id if "blueprint_id" in update_fields else None,
            name=body.name,
            description=body.description,
            bindings=(
                body.bindings
                if "bindings" in update_fields and body.bindings is not None
                else UNSET
            ),
            source_connection_entity_id=(
                body.source_connection_entity_id
                if "source_connection_entity_id" in update_fields
                else UNSET
            ),
            mapping_spec_id=(body.mapping_spec_id if "mapping_spec_id" in update_fields else UNSET),
            condition=body.condition if "condition" in update_fields else UNSET,
            config=(
                body.config if "config" in update_fields and body.config is not None else UNSET
            ),
            status=body.status,
        )
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_update_stitch.failed",
            tenant_id=effective_tenant_id,
            stitch_id=stitch_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    dto = res.unwrap()
    logger.info("http_update_stitch.completed", tenant_id=effective_tenant_id, stitch_id=stitch_id)
    return to_stitch_http_response(dto)


@router.delete("/{stitch_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_stitch(
    stitch_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_write)],
    uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
) -> Response:
    """Permanently deletes a Stitch from the Control Plane."""
    logger.info("http_delete_stitch.received", tenant_id=effective_tenant_id, stitch_id=stitch_id)
    use_case = DeleteStitchUseCase(uow=uow)
    res = await use_case.execute(
        DeleteStitchCommand(tenant_id=effective_tenant_id, stitch_id=stitch_id)
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_delete_stitch.failed",
            tenant_id=effective_tenant_id,
            stitch_id=stitch_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    logger.info("http_delete_stitch.completed", tenant_id=effective_tenant_id, stitch_id=stitch_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router", "to_stitch_http_response"]
