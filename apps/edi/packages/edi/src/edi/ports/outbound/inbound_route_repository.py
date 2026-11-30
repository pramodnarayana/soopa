"""Repository Port for tenant-scoped InboundRoute aggregates."""

from __future__ import annotations

from typing import Protocol

from seedwork.domain.types import JsonValue

from edi.domain.routing.inbound_resolution import InboundRouteResolution
from edi.domain.routing.inbound_route import InboundRoute

__all__ = ["InboundRouteRepositoryPort"]


class InboundRouteRepositoryPort(Protocol):
    async def save(self, aggregate: InboundRoute) -> None: ...

    async def get_inbound_route(
        self,
        isa_sender_id: str | None,
        isa_receiver_id: str | None,
        tenant_id: str,
        transaction_type: str | None = None,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRoute | None: ...

    async def get_inbound_route_by_id(
        self, tenant_id: str, route_id: str
    ) -> InboundRoute | None: ...

    async def resolve_for_inbound(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRouteResolution: ...

    async def delete(self, aggregate: InboundRoute) -> None: ...

    async def list_inbound_routes(self, tenant_id: str) -> list[InboundRoute]: ...
