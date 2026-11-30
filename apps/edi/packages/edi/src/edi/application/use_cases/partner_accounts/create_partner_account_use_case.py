"""Use Case for creating a pure PartnerAccount identity under a TradingPartner."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.exceptions import Result

from edi.application.use_cases.partner_accounts._account_helpers import (
    save_partner_account_checked,
)
from edi.domain.exceptions import EdiError, TradingPartnerNotFoundEdiError
from edi.domain.partner.enums import PartnerAccountStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreatePartnerAccountCmd:
    trading_partner_id: str
    account_id: str
    name: str
    status: str = PartnerAccountStatus.ACTIVE.value


class CreatePartnerAccountUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        cmd: CreatePartnerAccountCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[PartnerAccount, EdiError]:
        partner = await self._uow.trading_partners.get_by_id(tenant_id, cmd.trading_partner_id)
        if partner is None:
            return Result.fail(
                TradingPartnerNotFoundEdiError.for_id(cmd.trading_partner_id, tenant_id)
            )

        create_res = PartnerAccount.create(
            tenant_id=tenant_id,
            trading_partner_id=partner.id,
            account_id=cmd.account_id,
            name=cmd.name,
            status=cmd.status,
            idempotency_key=idempotency_key,
        )
        if create_res.is_err:
            return Result.fail(create_res.unwrap_err())

        save_res = await save_partner_account_checked(self._uow, tenant_id, create_res.unwrap())
        if save_res.is_err:
            return save_res
        account = save_res.unwrap()

        logger.info(
            "partner_account_created",
            tenant_id=tenant_id,
            partner_account_id=account.id,
            trading_partner_id=partner.id,
            account_id=account.account_id,
        )
        return Result.ok(account)
