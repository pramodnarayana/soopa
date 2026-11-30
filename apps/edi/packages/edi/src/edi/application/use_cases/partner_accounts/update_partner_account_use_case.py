"""Use Case for updating an existing PartnerAccount aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.application.use_cases.partner_accounts._account_helpers import (
    save_partner_account_checked,
)
from edi.domain.exceptions import EdiError, PartnerAccountNotFoundEdiError
from edi.domain.partner.partner_account import PartnerAccount
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdatePartnerAccountCmd:
    account_id: str | UnsetType = UNSET
    name: str | UnsetType = UNSET
    status: str | UnsetType = UNSET


class UpdatePartnerAccountUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        partner_account_id: str,
        cmd: UpdatePartnerAccountCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[PartnerAccount, EdiError]:
        account = await self._uow.partner_accounts.get_by_id(tenant_id, partner_account_id)
        if account is None:
            return Result.fail(PartnerAccountNotFoundEdiError.for_id(partner_account_id, tenant_id))

        upd_res = account.update(
            account_id=cmd.account_id,
            name=cmd.name,
            status=cmd.status,
            idempotency_key=idempotency_key,
        )
        if upd_res.is_err:
            return Result.fail(upd_res.unwrap_err())

        save_res = await save_partner_account_checked(self._uow, tenant_id, account)
        if save_res.is_err:
            return save_res

        logger.info(
            "partner_account_updated",
            tenant_id=tenant_id,
            partner_account_id=account.id,
            account_id=account.account_id,
        )
        return Result.ok(account)
