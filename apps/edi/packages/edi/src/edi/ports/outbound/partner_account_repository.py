"""Outbound Port for PartnerAccount persistence and lookup."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from edi.domain.partner.partner_account import PartnerAccount

__all__ = ["PartnerAccountRepositoryPort"]


class PartnerAccountRepositoryPort(Protocol):
    async def save(self, account: PartnerAccount) -> None: ...
    async def delete(self, account: PartnerAccount) -> None: ...
    async def get_by_id(self, tenant_id: str, partner_account_id: str) -> PartnerAccount | None: ...
    async def get_by_account_id(self, tenant_id: str, account_id: str) -> PartnerAccount | None: ...
    async def list_accounts(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> Sequence[PartnerAccount]: ...
    async def is_in_use(self, tenant_id: str, partner_account_id: str) -> bool: ...
