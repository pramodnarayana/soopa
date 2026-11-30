"""Use Case for listing tenant-scoped PartnerAccount aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from edi.domain.partner.partner_account import PartnerAccount
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort


class ListPartnerAccountsUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
    ) -> Sequence[PartnerAccount]:
        return await self._uow.partner_accounts.list_accounts(
            tenant_id, trading_partner_id=trading_partner_id
        )
