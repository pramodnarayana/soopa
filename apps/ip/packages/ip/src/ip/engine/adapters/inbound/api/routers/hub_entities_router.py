"""FastAPI router listing all subscribed Hub Entities across a tenant's Connections."""

from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, Query
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_ip_control_plane_uow,
    require_flows_read,
)
from ip.engine.adapters.inbound.api.dtos.stitch_dtos import (
    TenantHubEntityFieldHttpResponse,
    TenantHubEntityHttpResponse,
)
from ip.engine.application.use_cases.connections.list_tenant_hub_entities_use_case import (
    ListTenantHubEntitiesQuery,
    ListTenantHubEntitiesUseCase,
)
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

router = APIRouter(
    prefix="/api/v1/tenants/{tenant_id}/ip/entities",
    tags=["IP - Hub Entities"],
)


@router.get("", response_model=list[TenantHubEntityHttpResponse])
async def list_tenant_hub_entities(
    effective_tenant_id: Annotated[str, Depends(get_effective_ucp_tenant_id)],
    _identity: Annotated[IdentityContext, Depends(require_flows_read)],
    uow: Annotated[IpControlPlaneUnitOfWorkPort, Depends(get_ip_control_plane_uow)],
    connection_id: Annotated[str | None, Query()] = None,
    enabled_only: Annotated[bool, Query()] = False,
) -> list[TenantHubEntityHttpResponse]:
    """Lists all subscribed Hub Entities and Replica streams across a tenant's Connections."""
    logger.info("http_list_tenant_hub_entities.received", tenant_id=effective_tenant_id)
    use_case = ListTenantHubEntitiesUseCase(control_plane_uow=uow)
    entities = await use_case.execute(
        ListTenantHubEntitiesQuery(
            tenant_id=effective_tenant_id,
            connection_id=connection_id,
            enabled_only=enabled_only,
        )
    )
    logger.info(
        "http_list_tenant_hub_entities.completed",
        tenant_id=effective_tenant_id,
        entity_count=len(entities),
    )
    return [
        TenantHubEntityHttpResponse(
            entity_id=item.entity_id,
            connection_id=item.connection_id,
            connection_name=item.connection_name,
            app_id=item.app_id,
            stream_name=item.stream_name,
            canonical_entity_type=item.canonical_entity_type,
            is_canonical=item.is_canonical,
            event_type=item.event_type,
            is_enabled=item.is_enabled,
            fields=[
                TenantHubEntityFieldHttpResponse(
                    name=f.name,
                    data_type=f.data_type,
                    nullable=f.nullable,
                    description=f.description,
                )
                for f in item.fields
            ],
        )
        for item in entities
    ]


__all__ = ["router"]
