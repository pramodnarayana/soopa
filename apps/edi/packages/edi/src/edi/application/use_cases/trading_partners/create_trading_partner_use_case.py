"""Use Case for creating a protocol-agnostic TradingPartner aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import EdiError, TradingPartnerAlreadyExistsEdiError
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.partner.trading_partner import TradingPartner
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreateTradingPartnerCmd:
    name: str
    contact_name: str | None = None
    contact_email: str | None = None
    status: TradingPartnerStatus = TradingPartnerStatus.ACTIVE


class CreateTradingPartnerUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        cmd: CreateTradingPartnerCmd,
        *,
        idempotency_key: str | None = None,
    ) -> Result[TradingPartner, EdiError]:
        create_res = TradingPartner.create(
            tenant_id=tenant_id,
            name=cmd.name,
            contact_name=cmd.contact_name,
            contact_email=cmd.contact_email,
            status=cmd.status,
            idempotency_key=idempotency_key,
        )
        if create_res.is_err:
            return Result.fail(create_res.unwrap_err())

        partner = create_res.unwrap()
        existing = await self._uow.trading_partners.get_by_name(tenant_id, partner.name)
        if existing is not None:
            return Result.fail(
                TradingPartnerAlreadyExistsEdiError.for_name(partner.name, tenant_id)
            )

        try:
            await self._uow.trading_partners.save(partner)
        except DuplicateEntityError:
            return Result.fail(
                TradingPartnerAlreadyExistsEdiError.for_name(partner.name, tenant_id)
            )

        logger.info(
            "trading_partner_created",
            tenant_id=tenant_id,
            trading_partner_id=partner.id,
            name=partner.name,
        )
        return Result.ok(partner)
