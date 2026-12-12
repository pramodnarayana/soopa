"""FastAPI router exposing PUBLIC Workflow Blueprints for the Integration Platform."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_blueprint_registry,
    get_effective_ucp_tenant_id,
    require_flows_read,
)
from ip.engine.adapters.inbound.api.dtos.error_dtos import from_ip_error
from ip.engine.adapters.inbound.api.dtos.stitch_dtos import (
    BlueprintConfigFieldHttpResponse,
    BlueprintEventRouteHttpResponse,
    BlueprintHttpResponse,
    BlueprintStepHttpResponse,
    ConnectionSlotHttpResponse,
)
from ip.engine.application.use_cases.stitch import (
    BlueprintSummaryDTO,
    GetBlueprintQuery,
    GetBlueprintUseCase,
    ListBlueprintsQuery,
    ListBlueprintsUseCase,
)
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/blueprints",
    tags=["IP - Workflow Blueprints"],
)


def to_blueprint_http_response(dto: BlueprintSummaryDTO) -> BlueprintHttpResponse:
    """Maps a BlueprintSummaryDTO to BlueprintHttpResponse."""
    return BlueprintHttpResponse(
        id=dto.id,
        name=dto.name,
        description=dto.description,
        category=dto.category,
        visibility=dto.visibility,
        processing_lane=dto.processing_lane,
        trigger_mode=dto.trigger_mode,
        event_routes=[
            BlueprintEventRouteHttpResponse(
                canonical_event_type=r.canonical_event_type,
                target_handler_id=r.target_handler_id,
                idempotency_key_field=r.idempotency_key_field,
                concurrency_key_field=r.concurrency_key_field,
            )
            for r in dto.event_routes
        ],
        connection_slots=[
            ConnectionSlotHttpResponse(
                key=s.key,
                label=s.label,
                description=s.description,
                role=s.role,
                cardinality=s.cardinality,
                required=s.required,
                allowed_app_ids=list(s.allowed_app_ids),
                allowed_categories=list(s.allowed_categories),
            )
            for s in dto.connection_slots
        ],
        supports_mapping_spec=dto.supports_mapping_spec,
        mapping_target_slot_key=dto.mapping_target_slot_key,
        supports_filter_condition=dto.supports_filter_condition,
        config_fields=[
            BlueprintConfigFieldHttpResponse(
                key=c.key,
                label=c.label,
                field_type=c.field_type,
                description=c.description,
                required=c.required,
                default=c.default,
                enum_values=list(c.enum_values),
                min_value=c.min_value,
                max_value=c.max_value,
            )
            for c in dto.config_fields
        ],
        steps=[
            BlueprintStepHttpResponse(
                step_id=st.step_id,
                label=st.label,
                handler_id=st.handler_id,
                description=st.description,
            )
            for st in dto.steps
        ],
        tags=list(dto.tags),
        version=dto.version,
    )


@router.get("", response_model=list[BlueprintHttpResponse])
async def list_blueprints(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_read)],
    blueprint_registry: Annotated[BlueprintRegistryPort, Depends(get_blueprint_registry)],
    category: Annotated[str | None, Query()] = None,
    processing_lane: Annotated[str | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
) -> list[BlueprintHttpResponse]:
    """Lists all PUBLIC code-authored Workflow Blueprints selectable for Stitch creation."""
    logger.info("http_list_blueprints.received", tenant_id=effective_tenant_id)
    use_case = ListBlueprintsUseCase(blueprint_registry=blueprint_registry)
    dtos = use_case.execute(
        ListBlueprintsQuery(
            tenant_id=effective_tenant_id,
            category=category,
            processing_lane=processing_lane,
            search=search,
        )
    )
    logger.info(
        "http_list_blueprints.completed",
        tenant_id=effective_tenant_id,
        blueprint_count=len(dtos),
    )
    return [to_blueprint_http_response(dto) for dto in dtos]


@router.get("/{blueprint_id}", response_model=BlueprintHttpResponse)
async def get_blueprint(
    blueprint_id: str,
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_read)],
    blueprint_registry: Annotated[BlueprintRegistryPort, Depends(get_blueprint_registry)],
) -> BlueprintHttpResponse | JSONResponse:
    """Retrieves a single PUBLIC Workflow Blueprint manifest by ID."""
    logger.info(
        "http_get_blueprint.received",
        tenant_id=effective_tenant_id,
        blueprint_id=blueprint_id,
    )
    use_case = GetBlueprintUseCase(blueprint_registry=blueprint_registry)
    res = use_case.execute(
        GetBlueprintQuery(tenant_id=effective_tenant_id, blueprint_id=blueprint_id)
    )
    if res.is_err:
        err = res.unwrap_err()
        logger.error(
            "http_get_blueprint.failed",
            tenant_id=effective_tenant_id,
            blueprint_id=blueprint_id,
            error_code=err.code.value,
        )
        return from_ip_error(err)
    return to_blueprint_http_response(res.unwrap())


__all__ = ["router", "to_blueprint_http_response"]
