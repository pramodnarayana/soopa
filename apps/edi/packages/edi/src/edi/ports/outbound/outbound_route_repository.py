"""Outbound Port for OutboundRoute persistence and resolution."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from edi.domain.routing.outbound_route import OutboundRoute


class OutboundRouteRepositoryPort(Protocol):
    async def save(self, aggregate: OutboundRoute) -> None: ...
    async def delete(self, aggregate: OutboundRoute) -> None: ...
    async def get_outbound_route(self, tenant_id: str, route_id: str) -> OutboundRoute | None: ...
    async def get_outbound_route_by_trading_partner_id(
        self,
        tenant_id: str,
        trading_partner_id: str,
        transaction_type: str | None = None,
        partner_account_id: str | None = None,
    ) -> OutboundRoute | None: ...
    async def list_outbound_routes(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[OutboundRoute]: ...
