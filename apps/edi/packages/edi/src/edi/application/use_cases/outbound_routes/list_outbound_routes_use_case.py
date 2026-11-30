"""Use Case for listing tenant-scoped Outbound Routes with resolved destination display metadata."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from edi.domain.routing.enums import EdiConnectionType
from edi.domain.routing.outbound_route import OutboundRoute
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

__all__ = ["ListOutboundRoutesUseCase", "OutboundRouteReadModel"]


@dataclass(frozen=True)
class OutboundRouteReadModel:
    """Co-located CQRS Read Model wrapping the hydrated OutboundRoute with destination display info."""

    route: OutboundRoute
    connection_type: EdiConnectionType | None
    destination_name: str


class ListOutboundRoutesUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> list[OutboundRouteReadModel]:
        outbound = await self.uow.outbound_routes.list_outbound_routes(tenant_id, limit, offset)
        as2_conns = await self.uow.as2_connections.list_connections(tenant_id)
        sftp_conns = await self.uow.sftp_connections.list_connections(tenant_id)

        as2_names = {c.id: c.name for c in as2_conns}
        sftp_names = {c.id: c.name for c in sftp_conns}

        def _resolve_destination(
            r: OutboundRoute,
        ) -> tuple[EdiConnectionType | None, str]:
            if r.as2_connection_id:
                return EdiConnectionType.AS2, as2_names.get(
                    r.as2_connection_id, r.as2_connection_id
                )
            if r.sftp_connection_id:
                return EdiConnectionType.SFTP, sftp_names.get(
                    r.sftp_connection_id, r.sftp_connection_id
                )
            logger.error(
                "outbound_route_destination_unresolvable",
                route_id=r.id,
                tenant_id=tenant_id,
            )
            return None, "Unknown"

        results: list[OutboundRouteReadModel] = []
        for route in outbound:
            dest_type, dest_name = _resolve_destination(route)
            results.append(
                OutboundRouteReadModel(
                    route=route,
                    connection_type=dest_type,
                    destination_name=dest_name,
                )
            )
        return results
