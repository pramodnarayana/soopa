"""Use Case for creating a tenant-scoped multi-standard EdiEnvelope aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    EdiError,
    EnvelopeAlreadyExistsEdiError,
    TradingPartnerNotFoundEdiError,
)
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class CreateEdiEnvelopeCmd:
    trading_partner_id: str
    name: str
    standard: str
    interchange_sender_id: str
    interchange_receiver_id: str
    version: str | None = None
    usage_indicator: str | None = None
    interchange_sender_qualifier: str | None = None
    interchange_receiver_qualifier: str | None = None
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    syntax_identifier: str | None = None
    segment_terminator: str | None = None
    element_separator: str | None = None
    subelement_separator: str | None = None


class CreateEdiEnvelopeUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(
        self, tenant_id: str, cmd: CreateEdiEnvelopeCmd, idempotency_key: str | None = None
    ) -> Result[EdiEnvelope, EdiError]:
        partner = await self.uow.trading_partners.get_by_id(tenant_id, cmd.trading_partner_id)
        if partner is None:
            return Result.fail(
                TradingPartnerNotFoundEdiError.for_id(cmd.trading_partner_id, tenant_id)
            )

        create_res = EdiEnvelope.create(
            tenant_id=tenant_id,
            trading_partner_id=partner.id,
            name=cmd.name,
            standard=cmd.standard,
            version=cmd.version,
            usage_indicator=cmd.usage_indicator,
            interchange_sender_qualifier=cmd.interchange_sender_qualifier,
            interchange_sender_id=cmd.interchange_sender_id,
            interchange_receiver_qualifier=cmd.interchange_receiver_qualifier,
            interchange_receiver_id=cmd.interchange_receiver_id,
            gs_sender_id=cmd.gs_sender_id,
            gs_receiver_id=cmd.gs_receiver_id,
            syntax_identifier=cmd.syntax_identifier,
            segment_terminator=cmd.segment_terminator,
            element_separator=cmd.element_separator,
            subelement_separator=cmd.subelement_separator,
            idempotency_key=idempotency_key,
        )
        if create_res.is_err:
            domain_err = create_res.unwrap_err()
            logger.error(
                "edi_envelope_create_validation_failed",
                trading_partner_id=cmd.trading_partner_id,
                tenant_id=tenant_id,
                error_code=domain_err.code,
                reason=domain_err.message,
            )
            return Result.fail(domain_err)

        aggregate = create_res.unwrap()
        try:
            await self.uow.edi_envelopes.save(aggregate)
        except DuplicateEntityError:
            return Result.fail(
                EnvelopeAlreadyExistsEdiError.for_name(aggregate.name, partner.id, tenant_id)
            )
        logger.info(
            "edi_envelope_created",
            envelope_id=aggregate.id,
            standard=aggregate.standard.value,
            tenant_id=tenant_id,
        )
        return Result.ok(aggregate)
