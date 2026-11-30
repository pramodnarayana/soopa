"""Use Case for listing tenant-scoped Inbound Routes with resolved destination display metadata."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from edi.domain.routing.enums import EdiConnectionType
from edi.domain.routing.inbound_route import InboundRoute
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

__all__ = ["InboundRouteReadModel", "ListInboundRoutesUseCase"]


@dataclass(frozen=True)
class InboundRouteReadModel:
    """Co-located CQRS Read Model wrapping the hydrated InboundRoute with destination display info."""

    route: InboundRoute
    connection_type: EdiConnectionType | None
    destination_name: str


class ListInboundRoutesUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def list_inbound_routes(self, tenant_id: str) -> list[InboundRouteReadModel]:
        inbound = await self.uow.inbound_routes.list_inbound_routes(tenant_id)
        as2_conns = await self.uow.as2_connections.list_connections(tenant_id)
        sftp_conns = await self.uow.sftp_connections.list_connections(tenant_id)
        webhooks = await self.uow.webhooks.list_webhooks(tenant_id)

        as2_names = {c.id: c.name for c in as2_conns}
        sftp_names = {c.id: c.name for c in sftp_conns}
        webhook_names = {w.id: w.name for w in webhooks}

        def _resolve_destination(r: InboundRoute) -> tuple[EdiConnectionType | None, str]:
            if r.as2_connection_id:
                return EdiConnectionType.AS2, as2_names.get(
                    r.as2_connection_id, r.as2_connection_id
                )
            if r.sftp_connection_id:
                return EdiConnectionType.SFTP, sftp_names.get(
                    r.sftp_connection_id, r.sftp_connection_id
                )
            if r.webhook_id:
                display_name = webhook_names.get(r.webhook_id) or r.name or r.webhook_id
                return EdiConnectionType.WEBHOOK, display_name
            logger.error(
                "inbound_route_destination_unresolvable",
                route_id=r.id,
                tenant_id=tenant_id,
            )
            return None, "Unknown"

        results: list[InboundRouteReadModel] = []
        for route in inbound:
            dest_type, dest_name = _resolve_destination(route)
            results.append(
                InboundRouteReadModel(
                    route=route,
                    connection_type=dest_type,
                    destination_name=dest_name,
                )
            )
        return results
