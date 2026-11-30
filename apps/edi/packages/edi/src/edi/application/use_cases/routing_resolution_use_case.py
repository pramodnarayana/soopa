"""Use Case resolving human-readable Trading Partner name and connection type for a trace."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Protocol

import structlog

from edi.application.responses import EdiJsonDTO, EdiMessageDTO
from edi.domain.routing.enums import ConnectionType, EdiDirection
from edi.domain.routing.inbound_route import InboundRoute
from edi.ports.outbound.as2_connection_repository import As2ConnectionRepositoryPort
from edi.ports.outbound.inbound_route_repository import InboundRouteRepositoryPort
from edi.ports.outbound.outbound_route_repository import OutboundRouteRepositoryPort
from edi.ports.outbound.sftp_connection_repository import SftpConnectionRepositoryPort
from edi.ports.outbound.trading_partner_repository import TradingPartnerRepositoryPort
from edi.ports.outbound.webhook_repository import WebhookRepositoryPort

logger = structlog.get_logger(__name__)


class RoutingResolutionUnitOfWorkPort(Protocol):
    """Structural Unit of Work slice exposing single-aggregate repositories."""

    trading_partners: TradingPartnerRepositoryPort
    as2_connections: As2ConnectionRepositoryPort
    sftp_connections: SftpConnectionRepositoryPort
    inbound_routes: InboundRouteRepositoryPort
    outbound_routes: OutboundRouteRepositoryPort
    webhooks: WebhookRepositoryPort


@dataclass(frozen=True, kw_only=True)
class ResolveRoutingContextQuery:
    tenant_id: str
    edi_message: EdiMessageDTO | None = None
    edi_jsons: Sequence[EdiJsonDTO] = ()


@dataclass(frozen=True, kw_only=True)
class ResolvedRoutingContextDTO:
    trading_partner_id: str | None = None
    trading_partner_name: str | None = None
    connection_type: str | None = None

    def enrich_message(self, edi_message: EdiMessageDTO | None) -> EdiMessageDTO | None:
        if (
            edi_message is not None
            and self.connection_type
            and (
                not edi_message.connection_type
                or edi_message.connection_type == ConnectionType.UNKNOWN.value
            )
        ):
            return replace(edi_message, connection_type=self.connection_type.upper())
        return edi_message


def _routing_partner_ids(edi_jsons: Sequence[EdiJsonDTO]) -> list[str]:
    partner_ids: list[str] = []
    for edi_json in edi_jsons:
        metadata = edi_json.business_metadata or {}
        routing_metadata = metadata.get("_routing")
        if isinstance(routing_metadata, dict):
            partner_id = routing_metadata.get("trading_partner_id")
            if isinstance(partner_id, str) and partner_id and partner_id not in partner_ids:
                partner_ids.append(partner_id)
    return partner_ids


class RoutingResolutionUseCase:
    """Resolves human-readable trading partner name and connection type for a trace."""

    def __init__(self, uow: RoutingResolutionUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: ResolveRoutingContextQuery) -> ResolvedRoutingContextDTO:
        msg = query.edi_message
        edi_jsons = query.edi_jsons

        if msg is None:
            direction = edi_jsons[0].direction if edi_jsons else None
            if direction == EdiDirection.OUTBOUND:
                return await self._resolve_outbound_routing(query.tenant_id, msg, edi_jsons)
            return await self._resolve_inbound_routing(query.tenant_id, msg, edi_jsons)

        if msg.direction == EdiDirection.OUTBOUND:
            return await self._resolve_outbound_routing(query.tenant_id, msg, edi_jsons)
        return await self._resolve_inbound_routing(query.tenant_id, msg, edi_jsons)

    async def _resolve_partner_name(self, tenant_id: str, trading_partner_id: str) -> str | None:
        partner = await self._uow.trading_partners.get_by_id(tenant_id, trading_partner_id)
        return partner.name if partner is not None else None

    async def _resolve_outbound_partner(
        self, tenant_id: str, trading_partner_id: str
    ) -> ResolvedRoutingContextDTO | None:
        partner_name = await self._resolve_partner_name(tenant_id, trading_partner_id)
        route = await self._uow.outbound_routes.get_outbound_route_by_trading_partner_id(
            tenant_id, trading_partner_id
        )
        if route is None or not route.active:
            return (
                ResolvedRoutingContextDTO(
                    trading_partner_id=trading_partner_id,
                    trading_partner_name=partner_name,
                    connection_type=None,
                )
                if partner_name
                else None
            )

        if route.as2_connection_id:
            return ResolvedRoutingContextDTO(
                trading_partner_id=trading_partner_id,
                trading_partner_name=partner_name,
                connection_type=ConnectionType.AS2.value,
            )
        if route.sftp_connection_id:
            return ResolvedRoutingContextDTO(
                trading_partner_id=trading_partner_id,
                trading_partner_name=partner_name,
                connection_type=ConnectionType.SFTP.value,
            )
        return None

    async def _resolve_outbound_routing(
        self,
        tenant_id: str,
        msg: EdiMessageDTO | None,
        edi_jsons: Sequence[EdiJsonDTO],
    ) -> ResolvedRoutingContextDTO:
        metadata_partner_ids = _routing_partner_ids(edi_jsons)

        if msg and msg.trading_partner_id:
            resolved = await self._resolve_outbound_partner(tenant_id, msg.trading_partner_id)
            if resolved is not None:
                return resolved
            return ResolvedRoutingContextDTO(
                trading_partner_name=None,
                connection_type=msg.connection_type,
            )

        for tp_id in metadata_partner_ids:
            resolved = await self._resolve_outbound_partner(tenant_id, tp_id)
            if resolved is not None:
                return resolved

        return ResolvedRoutingContextDTO(
            trading_partner_name=None,
            connection_type=msg.connection_type if msg else None,
        )

    async def _resolve_inbound_route_destination(
        self,
        tenant_id: str,
        inbound_route: InboundRoute,
    ) -> ResolvedRoutingContextDTO | None:
        partner_name: str | None = None
        if inbound_route.trading_partner_id:
            partner_name = await self._resolve_partner_name(
                tenant_id, inbound_route.trading_partner_id
            )

        if inbound_route.as2_connection_id:
            conn = await self._uow.as2_connections.get_by_id(
                tenant_id, inbound_route.as2_connection_id
            )
            return ResolvedRoutingContextDTO(
                trading_partner_id=inbound_route.trading_partner_id,
                trading_partner_name=partner_name or (conn.name if conn else None),
                connection_type=ConnectionType.AS2.value,
            )
        if inbound_route.sftp_connection_id:
            sftp_conn = await self._uow.sftp_connections.get_by_id(
                tenant_id, inbound_route.sftp_connection_id
            )
            return ResolvedRoutingContextDTO(
                trading_partner_id=inbound_route.trading_partner_id,
                trading_partner_name=partner_name or (sftp_conn.name if sftp_conn else None),
                connection_type=ConnectionType.SFTP.value,
            )
        if inbound_route.webhook_id:
            webhook = await self._uow.webhooks.get_webhook(tenant_id, inbound_route.webhook_id)
            return ResolvedRoutingContextDTO(
                trading_partner_id=inbound_route.trading_partner_id,
                trading_partner_name=partner_name or (webhook.url if webhook else None),
                connection_type=ConnectionType.WEBHOOK.value,
            )
        return None

    async def _resolve_inbound_routing(
        self,
        tenant_id: str,
        msg: EdiMessageDTO | None,
        edi_jsons: Sequence[EdiJsonDTO],
    ) -> ResolvedRoutingContextDTO:
        if msg is not None:
            if msg.trading_partner_id:
                partner_name = await self._resolve_partner_name(tenant_id, msg.trading_partner_id)
                if partner_name:
                    return ResolvedRoutingContextDTO(
                        trading_partner_id=msg.trading_partner_id,
                        trading_partner_name=partner_name,
                        connection_type=msg.connection_type,
                    )

            t_type = (edi_jsons[0].transaction_type if edi_jsons else None) or msg.transaction_type
            inbound_route = await self._uow.inbound_routes.get_inbound_route(
                msg.sender_id,
                msg.receiver_id,
                tenant_id,
                t_type,
                trading_partner_id=msg.trading_partner_id,
            )
            if inbound_route is not None and inbound_route.active:
                resolved = await self._resolve_inbound_route_destination(tenant_id, inbound_route)
                if resolved is not None:
                    return resolved

        return ResolvedRoutingContextDTO(
            trading_partner_name=None,
            connection_type=msg.connection_type if msg else None,
        )
