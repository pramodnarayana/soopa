"""Repository Port for protocol-agnostic TradingPartner aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from edi.domain.partner.trading_partner import TradingPartner

__all__ = ["TradingPartnerRepositoryPort"]


class TradingPartnerRepositoryPort(Protocol):
    async def save(self, partner: TradingPartner) -> None: ...

    async def get_by_id(self, tenant_id: str, partner_id: str) -> TradingPartner | None: ...

    async def get_by_name(self, tenant_id: str, name: str) -> TradingPartner | None: ...

    async def list_partners(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[TradingPartner]: ...

    async def delete(self, partner: TradingPartner) -> None: ...

    async def has_active_dependencies(self, tenant_id: str, partner_id: str) -> bool: ...
