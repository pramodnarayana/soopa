"""Use Case for creating a tenant-scoped OutboundRoute aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result

from edi.application.use_cases._route_reference_validator import (
    validate_outbound_route_references,
)
from edi.domain.exceptions import EdiError, OutboundRouteAlreadyExistsEdiError
from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.enums import EdiConnectionType
from edi.domain.routing.outbound_route import OutboundRoute
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreateOutboundRouteCmd:
    trading_partner_id: str
    partner_account_id: str | None = None
    as2_connection_id: str | None = None
    sftp_connection_id: str | None = None
    edi_envelope_id: str | None = None
    transaction_type: str = WILDCARD_TRANSACTION_TYPE
    name: str | None = None
    connection_type: EdiConnectionType | None = None
    active: bool = True


class CreateOutboundRouteUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(
        self, tenant_id: str, cmd: CreateOutboundRouteCmd, idempotency_key: str | None = None
    ) -> Result[OutboundRoute, EdiError]:
        logger.info(
            "creating_outbound_route",
            trading_partner_id=cmd.trading_partner_id,
            transaction_type=cmd.transaction_type,
            tenant_id=tenant_id,
        )

        create_res = OutboundRoute.create(
            tenant_id=tenant_id,
            trading_partner_id=cmd.trading_partner_id,
            partner_account_id=cmd.partner_account_id,
            name=cmd.name,
            transaction_type=cmd.transaction_type,
            edi_envelope_id=cmd.edi_envelope_id,
            as2_connection_id=str(cmd.as2_connection_id) if cmd.as2_connection_id else None,
            sftp_connection_id=str(cmd.sftp_connection_id) if cmd.sftp_connection_id else None,
            connection_type=cmd.connection_type,
            active=cmd.active,
            idempotency_key=idempotency_key,
        )
        if create_res.is_err:
            domain_err = create_res.unwrap_err()
            logger.error(
                "outbound_route_create_validation_failed",
                trading_partner_id=cmd.trading_partner_id,
                tenant_id=tenant_id,
                error_code=domain_err.code,
                reason=domain_err.message,
            )
            return Result.fail(domain_err)

        aggregate = create_res.unwrap()
        ref_res = await validate_outbound_route_references(
            self.uow,
            tenant_id,
            trading_partner_id=aggregate.trading_partner_id,
            partner_account_id=aggregate.partner_account_id,
            edi_envelope_id=aggregate.edi_envelope_id,
            as2_connection_id=aggregate.as2_connection_id,
            sftp_connection_id=aggregate.sftp_connection_id,
        )
        if ref_res.is_err:
            return Result.fail(ref_res.unwrap_err())

        try:
            await self.uow.outbound_routes.save(aggregate)
        except DuplicateEntityError:
            return Result.fail(
                OutboundRouteAlreadyExistsEdiError.for_partner_transaction(
                    aggregate.trading_partner_id, aggregate.transaction_type, tenant_id
                )
            )

        logger.info(
            "outbound_route_created",
            route_id=aggregate.id,
            tenant_id=tenant_id,
        )
        return Result.ok(aggregate)
