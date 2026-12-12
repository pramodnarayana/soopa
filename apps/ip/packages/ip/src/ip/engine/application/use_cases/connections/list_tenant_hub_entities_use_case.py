"""Use case for listing all subscribed Hub Entities across a tenant's Connections."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from ip.engine.application.use_cases.connections.connection_entity_use_cases import (
    ConnectionEntityFieldDTO,
)
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ListTenantHubEntitiesQuery:
    """Query to list all subscribed Hub Entities available as Stitch trigger sources for a tenant."""

    tenant_id: str
    connection_id: str | None = None
    enabled_only: bool = False


@dataclass(frozen=True)
class TenantHubEntitySummaryDTO:
    """Pure boundary DTO representing a tenant's subscribed Hub Entity or Replica stream."""

    entity_id: str
    connection_id: str
    connection_name: str
    app_id: str
    stream_name: str
    canonical_entity_type: str | None
    is_canonical: bool
    event_type: str
    is_enabled: bool
    fields: tuple[ConnectionEntityFieldDTO, ...]


class ListTenantHubEntitiesUseCase:
    """Lists all subscribed Hub Entities across a tenant's connections for the Stitch Entity Picker."""

    def __init__(self, *, control_plane_uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._cp_uow = control_plane_uow

    async def execute(
        self, query: ListTenantHubEntitiesQuery
    ) -> tuple[TenantHubEntitySummaryDTO, ...]:
        async with self._cp_uow:
            connections = await self._cp_uow.connections.list_by_tenant(query.tenant_id)
            entities = await self._cp_uow.entities.list_by_tenant(query.tenant_id)

        conn_by_id = {c.id: c for c in connections}
        items: list[TenantHubEntitySummaryDTO] = []
        for entity in entities:
            if query.connection_id and entity.connection_id != query.connection_id:
                continue
            if query.enabled_only and not entity.is_enabled:
                continue
            conn = conn_by_id.get(entity.connection_id)
            canonical_type = (
                entity.canonical_entity_type.strip()
                if entity.canonical_entity_type and entity.canonical_entity_type.strip()
                else None
            )
            items.append(
                TenantHubEntitySummaryDTO(
                    entity_id=entity.id,
                    connection_id=entity.connection_id,
                    connection_name=conn.name if conn is not None else entity.connection_id,
                    app_id=conn.app_id if conn is not None else "",
                    stream_name=entity.stream_name,
                    canonical_entity_type=canonical_type,
                    is_canonical=canonical_type is not None,
                    event_type=canonical_type or f"entity:{entity.id}",
                    is_enabled=entity.is_enabled,
                    fields=tuple(
                        ConnectionEntityFieldDTO(
                            name=f.name,
                            data_type=f.data_type,
                            nullable=f.nullable,
                            description=f.description,
                        )
                        for f in entity.fields
                    ),
                )
            )

        items.sort(
            key=lambda e: (not e.is_canonical, e.connection_name.lower(), e.stream_name.lower())
        )
        logger.info(
            "list_tenant_hub_entities.completed",
            tenant_id=query.tenant_id,
            count=len(items),
        )
        return tuple(items)


__all__ = [
    "ListTenantHubEntitiesQuery",
    "ListTenantHubEntitiesUseCase",
    "TenantHubEntitySummaryDTO",
]
