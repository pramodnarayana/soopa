"""Use Case for updating a protocol-agnostic TradingPartner aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.domain.exceptions import (
    EdiError,
    TradingPartnerAlreadyExistsEdiError,
    TradingPartnerNotFoundEdiError,
)
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.partner.trading_partner import TradingPartner
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateTradingPartnerCmd:
    name: str | UnsetType = UNSET
    status: TradingPartnerStatus | UnsetType = UNSET
    contact_name: str | None | UnsetType = UNSET
    contact_email: str | None | UnsetType = UNSET


class UpdateTradingPartnerUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        partner_id: str,
        cmd: UpdateTradingPartnerCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[TradingPartner, EdiError]:
        partner = await self._uow.trading_partners.get_by_id(tenant_id, partner_id)
        if partner is None:
            return Result.fail(TradingPartnerNotFoundEdiError.for_id(partner_id, tenant_id))

        if not isinstance(cmd.name, UnsetType):
            normalized_name = cmd.name.strip()
            if normalized_name and normalized_name.lower() != partner.name.lower():
                conflict = await self._uow.trading_partners.get_by_name(tenant_id, normalized_name)
                if conflict is not None and conflict.id != partner.id:
                    return Result.fail(
                        TradingPartnerAlreadyExistsEdiError.for_name(normalized_name, tenant_id)
                    )

        upd_res = partner.update(
            name=cmd.name,
            status=cmd.status,
            contact_name=cmd.contact_name,
            contact_email=cmd.contact_email,
            idempotency_key=idempotency_key,
        )
        if upd_res.is_err:
            return Result.fail(upd_res.unwrap_err())

        try:
            await self._uow.trading_partners.save(partner)
        except DuplicateEntityError:
            return Result.fail(
                TradingPartnerAlreadyExistsEdiError.for_name(partner.name, tenant_id)
            )

        logger.info(
            "trading_partner_updated",
            tenant_id=tenant_id,
            trading_partner_id=partner.id,
        )
        return Result.ok(partner)
