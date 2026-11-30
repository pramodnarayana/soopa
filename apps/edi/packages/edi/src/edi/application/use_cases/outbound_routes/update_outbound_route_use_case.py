"""Use Case for updating an existing OutboundRoute aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.application.use_cases._route_reference_validator import (
    validate_outbound_route_references,
)
from edi.domain.exceptions import (
    EdiError,
    OutboundRouteAlreadyExistsEdiError,
    RouteNotFoundEdiError,
)
from edi.domain.routing.enums import EdiConnectionType, EdiDirection
from edi.domain.routing.outbound_route import OutboundRoute
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateOutboundRouteCmd:
    as2_connection_id: str | UnsetType | None = UNSET
    sftp_connection_id: str | UnsetType | None = UNSET
    edi_envelope_id: str | UnsetType | None = UNSET
    transaction_type: str | UnsetType | None = UNSET
    active: bool | UnsetType = UNSET
    name: str | UnsetType | None = UNSET
    connection_type: EdiConnectionType | UnsetType | None = UNSET
    trading_partner_id: str | UnsetType | None = UNSET
    partner_account_id: str | UnsetType | None = UNSET


class UpdateOutboundRouteUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(
        self,
        tenant_id: str,
        route_id: str,
        cmd: UpdateOutboundRouteCmd,
        idempotency_key: str | None = None,
    ) -> Result[OutboundRoute, EdiError]:
        aggregate = await self.uow.outbound_routes.get_outbound_route(tenant_id, route_id)
        if not aggregate:
            not_found = RouteNotFoundEdiError.for_id(
                route_id, direction=EdiDirection.OUTBOUND.value
            )
            logger.error(
                "outbound_route_update_not_found",
                route_id=route_id,
                tenant_id=tenant_id,
                error_code=not_found.code,
            )
            return Result.fail(not_found)

        as2: str | UnsetType | None = (
            (str(cmd.as2_connection_id) if cmd.as2_connection_id else None)
            if not isinstance(cmd.as2_connection_id, UnsetType)
            else UNSET
        )
        sftp: str | UnsetType | None = (
            (str(cmd.sftp_connection_id) if cmd.sftp_connection_id else None)
            if not isinstance(cmd.sftp_connection_id, UnsetType)
            else UNSET
        )

        upd_res = aggregate.update(
            name=cmd.name,
            trading_partner_id=cmd.trading_partner_id,
            partner_account_id=cmd.partner_account_id,
            transaction_type=cmd.transaction_type,
            edi_envelope_id=cmd.edi_envelope_id,
            as2_connection_id=as2,
            sftp_connection_id=sftp,
            connection_type=cmd.connection_type,
            active=cmd.active,
            idempotency_key=idempotency_key,
        )
        if upd_res.is_err:
            domain_err = upd_res.unwrap_err()
            logger.error(
                "outbound_route_update_validation_failed",
                route_id=route_id,
                tenant_id=tenant_id,
                error_code=domain_err.code,
                reason=domain_err.message,
            )
            return Result.fail(domain_err)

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
            "outbound_route_updated",
            route_id=route_id,
            tenant_id=tenant_id,
        )

        return Result.ok(aggregate)
