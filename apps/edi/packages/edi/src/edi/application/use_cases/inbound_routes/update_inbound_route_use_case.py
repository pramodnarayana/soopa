"""Update Inbound Route Use Case."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.application.use_cases._route_reference_validator import (
    validate_inbound_route_references,
)
from edi.domain.exceptions import EdiError, EdiValidationError, RouteNotFoundEdiError
from edi.domain.routing.content_match_rule import ContentMatchRule
from edi.domain.routing.enums import EdiConnectionType, EdiDirection, ProcessingMode
from edi.domain.routing.inbound_route import InboundRoute
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateInboundRouteCmd:
    isa_sender_id: str | UnsetType | None = UNSET
    isa_receiver_id: str | UnsetType | None = UNSET
    transaction_type: str | UnsetType | None = UNSET
    content_match_rule: ContentMatchRule | UnsetType | None = UNSET
    webhook_id: str | UnsetType | None = UNSET
    as2_connection_id: str | UnsetType | None = UNSET
    sftp_connection_id: str | UnsetType | None = UNSET
    connection_type: EdiConnectionType | UnsetType | None = UNSET
    active: bool | UnsetType = UNSET
    name: str | UnsetType | None = UNSET
    trading_partner_id: str | UnsetType | None = UNSET
    partner_account_id: str | UnsetType | None = UNSET
    gs_sender_id: str | UnsetType | None = UNSET
    gs_receiver_id: str | UnsetType | None = UNSET
    processing_mode: str | UnsetType | None = UNSET
    functional_ack_mode: str | UnsetType | None = UNSET
    webhook_payload_format: str | UnsetType | None = UNSET


class UpdateInboundRouteUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def update_inbound_route(
        self,
        tenant_id: str,
        route_id: str,
        cmd: UpdateInboundRouteCmd,
        idempotency_key: str | None = None,
    ) -> Result[InboundRoute, EdiError]:
        aggregate: InboundRoute | None = await self.uow.inbound_routes.get_inbound_route_by_id(
            tenant_id, route_id
        )
        if not aggregate:
            not_found = RouteNotFoundEdiError.for_id(route_id, direction=EdiDirection.INBOUND.value)
            logger.error(
                "inbound_route_update_not_found",
                route_id=route_id,
                tenant_id=tenant_id,
                error_code=not_found.code,
            )
            return Result.fail(not_found)

        mode: ProcessingMode | UnsetType | None = UNSET
        if not isinstance(cmd.processing_mode, UnsetType):
            if cmd.processing_mode:
                try:
                    mode = ProcessingMode(cmd.processing_mode)
                except ValueError:
                    bad_mode = EdiValidationError.with_message(
                        f"Invalid processing_mode '{cmd.processing_mode}'.",
                        details={"processing_mode": cmd.processing_mode},
                    )
                    logger.error(
                        "inbound_route_update_invalid_processing_mode",
                        route_id=route_id,
                        processing_mode=cmd.processing_mode,
                        tenant_id=tenant_id,
                        error_code=bad_mode.code,
                    )
                    return Result.fail(bad_mode)
            else:
                mode = None

        wh: str | UnsetType | None = (
            (str(cmd.webhook_id) if cmd.webhook_id else None)
            if not isinstance(cmd.webhook_id, UnsetType)
            else UNSET
        )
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
            isa_sender_id=cmd.isa_sender_id,
            isa_receiver_id=cmd.isa_receiver_id,
            gs_sender_id=cmd.gs_sender_id,
            gs_receiver_id=cmd.gs_receiver_id,
            transaction_type=cmd.transaction_type,
            content_match_rule=cmd.content_match_rule,
            processing_mode=mode,
            name=cmd.name,
            trading_partner_id=cmd.trading_partner_id,
            partner_account_id=cmd.partner_account_id,
            webhook_id=wh,
            as2_connection_id=as2,
            sftp_connection_id=sftp,
            connection_type=cmd.connection_type,
            functional_ack_mode=cmd.functional_ack_mode,
            webhook_payload_format=cmd.webhook_payload_format,
            active=cmd.active,
            idempotency_key=idempotency_key,
        )
        if upd_res.is_err:
            domain_err = upd_res.unwrap_err()
            logger.error(
                "inbound_route_update_validation_failed",
                route_id=route_id,
                tenant_id=tenant_id,
                error_code=domain_err.code,
                reason=domain_err.message,
            )
            return Result.fail(domain_err)

        ref_res = await validate_inbound_route_references(
            self.uow,
            tenant_id,
            trading_partner_id=aggregate.trading_partner_id,
            partner_account_id=aggregate.partner_account_id,
            as2_connection_id=aggregate.as2_connection_id,
            sftp_connection_id=aggregate.sftp_connection_id,
            webhook_id=aggregate.webhook_id,
        )
        if ref_res.is_err:
            return Result.fail(ref_res.unwrap_err())

        await self.uow.inbound_routes.save(aggregate)

        logger.info(
            "inbound_route_updated",
            route_id=route_id,
            tenant_id=tenant_id,
        )
        return Result.ok(aggregate)
