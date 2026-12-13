"""Use Case for creating a tenant-scoped InboundRoute aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.exceptions import Result

from edi.application.use_cases._route_reference_validator import (
    validate_inbound_route_references,
)
from edi.domain.exceptions import EdiError, EdiValidationError
from edi.domain.routing.content_match_rule import ContentMatchRule
from edi.domain.routing.enums import EdiConnectionType, ProcessingMode
from edi.domain.routing.inbound_route import InboundRoute
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreateInboundRouteCmd:
    trading_partner_id: str
    transaction_type: str | None = None
    isa_sender_id: str | None = None
    isa_receiver_id: str | None = None
    webhook_id: str | None = None
    as2_connection_id: str | None = None
    sftp_connection_id: str | None = None
    connection_type: EdiConnectionType | None = None
    name: str | None = None
    partner_account_id: str | None = None
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    content_match_rule: ContentMatchRule | None = None
    processing_mode: str | None = None
    functional_ack_mode: str | None = None
    webhook_payload_format: str | None = None
    active: bool = True


class CreateInboundRouteUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def create_inbound_route(
        self, tenant_id: str, cmd: CreateInboundRouteCmd, idempotency_key: str | None = None
    ) -> Result[InboundRoute, EdiError]:
        logger.info(
            "creating_inbound_route",
            trading_partner_id=cmd.trading_partner_id,
            isa_sender_id=cmd.isa_sender_id,
            tenant_id=tenant_id,
        )

        mode: ProcessingMode | None = None
        if cmd.processing_mode:
            try:
                mode = ProcessingMode(cmd.processing_mode)
            except ValueError:
                bad_mode = EdiValidationError.with_message(
                    f"Invalid processing_mode '{cmd.processing_mode}'.",
                    details={"processing_mode": cmd.processing_mode},
                )
                logger.error(
                    "inbound_route_invalid_processing_mode",
                    processing_mode=cmd.processing_mode,
                    tenant_id=tenant_id,
                    error_code=bad_mode.code,
                )
                return Result.fail(bad_mode)

        create_res = InboundRoute.create(
            tenant_id=tenant_id,
            name=cmd.name,
            isa_sender_id=cmd.isa_sender_id,
            isa_receiver_id=cmd.isa_receiver_id,
            trading_partner_id=cmd.trading_partner_id,
            partner_account_id=cmd.partner_account_id,
            gs_sender_id=cmd.gs_sender_id,
            gs_receiver_id=cmd.gs_receiver_id,
            transaction_type=cmd.transaction_type,
            content_match_rule=cmd.content_match_rule,
            webhook_id=str(cmd.webhook_id) if cmd.webhook_id else None,
            as2_connection_id=str(cmd.as2_connection_id) if cmd.as2_connection_id else None,
            sftp_connection_id=str(cmd.sftp_connection_id) if cmd.sftp_connection_id else None,
            connection_type=cmd.connection_type,
            processing_mode=mode,
            functional_ack_mode=cmd.functional_ack_mode,
            webhook_payload_format=cmd.webhook_payload_format,
            active=cmd.active,
            idempotency_key=idempotency_key,
        )
        if create_res.is_err:
            domain_err = create_res.unwrap_err()
            logger.error(
                "inbound_route_create_validation_failed",
                tenant_id=tenant_id,
                error_code=domain_err.code,
                reason=domain_err.message,
            )
            return Result.fail(domain_err)

        aggregate = create_res.unwrap()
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
            "inbound_route_created",
            route_id=aggregate.id,
            tenant_id=tenant_id,
        )
        return Result.ok(aggregate)
