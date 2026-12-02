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
    name: str | None | UnsetType = UNSET
    status: TradingPartnerStatus | UnsetType = UNSET
    contact_name: str | None | UnsetType = UNSET
    contact_email: str | None | UnsetType = UNSET
    functional_ack_mode: str | UnsetType | None = UNSET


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
            not_found_err = TradingPartnerNotFoundEdiError.for_id(partner_id, tenant_id)
            logger.error(
                "trading_partner_update_not_found",
                tenant_id=tenant_id,
                trading_partner_id=partner_id,
                error_code=not_found_err.code,
            )
            return Result.fail(not_found_err)

        if not isinstance(cmd.name, UnsetType) and cmd.name is not None:
            normalized_name = cmd.name.strip()
            if normalized_name and normalized_name.lower() != partner.name.lower():
                conflict = await self._uow.trading_partners.get_by_name(tenant_id, normalized_name)
                if conflict is not None and conflict.id != partner.id:
                    conflict_err = TradingPartnerAlreadyExistsEdiError.for_name(
                        normalized_name, tenant_id
                    )
                    logger.error(
                        "trading_partner_update_conflict",
                        tenant_id=tenant_id,
                        trading_partner_id=partner_id,
                        partner_name=normalized_name,
                        error_code=conflict_err.code,
                    )
                    return Result.fail(conflict_err)

        upd_res = partner.update(
            name=cmd.name,
            status=cmd.status,
            contact_name=cmd.contact_name,
            contact_email=cmd.contact_email,
            functional_ack_mode=cmd.functional_ack_mode,
            idempotency_key=idempotency_key,
        )
        if upd_res.is_err:
            upd_err = upd_res.unwrap_err()
            logger.error(
                "trading_partner_update_validation_failed",
                tenant_id=tenant_id,
                trading_partner_id=partner_id,
                error_code=upd_err.code,
                reason=upd_err.message,
            )
            return Result.fail(upd_err)

        try:
            await self._uow.trading_partners.save(partner)
        except DuplicateEntityError:
            dup_err = TradingPartnerAlreadyExistsEdiError.for_name(partner.name, tenant_id)
            logger.error(
                "trading_partner_update_duplicate_constraint",
                tenant_id=tenant_id,
                trading_partner_id=partner_id,
                partner_name=partner.name,
                error_code=dup_err.code,
            )
            return Result.fail(dup_err)

        logger.info(
            "trading_partner_updated",
            tenant_id=tenant_id,
            trading_partner_id=partner.id,
        )
        return Result.ok(partner)
