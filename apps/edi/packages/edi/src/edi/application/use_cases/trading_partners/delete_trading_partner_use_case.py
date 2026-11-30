"""Use Case for deleting a TradingPartner when it has no active connections or routes."""

from __future__ import annotations

import structlog
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    TradingPartnerInUseEdiError,
    TradingPartnerNotFoundEdiError,
)
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class DeleteTradingPartnerUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        partner_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> Result[None, EdiError]:
        partner = await self._uow.trading_partners.get_by_id(tenant_id, partner_id)
        if partner is None:
            return Result.fail(TradingPartnerNotFoundEdiError.for_id(partner_id, tenant_id))

        if await self._uow.trading_partners.has_active_dependencies(tenant_id, partner_id):
            return Result.fail(TradingPartnerInUseEdiError.for_id(partner_id, tenant_id))

        partner.mark_deleted(idempotency_key=idempotency_key)
        await self._uow.trading_partners.delete(partner)

        logger.info(
            "trading_partner_deleted",
            tenant_id=tenant_id,
            trading_partner_id=partner_id,
        )
        return Result.ok(None)
