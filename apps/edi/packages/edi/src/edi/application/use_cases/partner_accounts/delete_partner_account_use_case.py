"""Use Case for soft-deleting an unused PartnerAccount aggregate."""

from __future__ import annotations

import structlog
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    PartnerAccountInUseEdiError,
    PartnerAccountNotFoundEdiError,
)
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class DeletePartnerAccountUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        partner_account_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> Result[None, EdiError]:
        account = await self._uow.partner_accounts.get_by_id(tenant_id, partner_account_id)
        if account is None:
            return Result.fail(PartnerAccountNotFoundEdiError.for_id(partner_account_id, tenant_id))

        if await self._uow.partner_accounts.is_in_use(tenant_id, partner_account_id):
            return Result.fail(PartnerAccountInUseEdiError.for_id(partner_account_id, tenant_id))

        account.mark_deleted(idempotency_key=idempotency_key)
        await self._uow.partner_accounts.delete(account)

        logger.info(
            "partner_account_deleted",
            tenant_id=tenant_id,
            partner_account_id=partner_account_id,
        )
        return Result.ok(None)
