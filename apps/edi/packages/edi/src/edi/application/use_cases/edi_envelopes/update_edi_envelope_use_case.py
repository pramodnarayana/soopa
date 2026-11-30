"""Use Case for updating an existing EdiEnvelope aggregate."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.exceptions import DuplicateEntityError
from seedwork.domain.exceptions import Result
from seedwork.domain.types import UNSET, UnsetType

from edi.domain.exceptions import (
    EdiError,
    EnvelopeAlreadyExistsEdiError,
    EnvelopeNotFoundEdiError,
)
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateEdiEnvelopeCmd:
    name: str | UnsetType = UNSET
    standard: str | UnsetType = UNSET
    version: str | UnsetType = UNSET
    usage_indicator: str | UnsetType = UNSET
    interchange_sender_qualifier: str | UnsetType = UNSET
    interchange_sender_id: str | UnsetType = UNSET
    interchange_receiver_qualifier: str | UnsetType = UNSET
    interchange_receiver_id: str | UnsetType = UNSET
    gs_sender_id: str | UnsetType | None = UNSET
    gs_receiver_id: str | UnsetType | None = UNSET
    syntax_identifier: str | UnsetType | None = UNSET
    segment_terminator: str | UnsetType | None = UNSET
    element_separator: str | UnsetType | None = UNSET
    subelement_separator: str | UnsetType | None = UNSET


class UpdateEdiEnvelopeUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(
        self,
        tenant_id: str,
        envelope_id: str,
        cmd: UpdateEdiEnvelopeCmd,
        idempotency_key: str | None = None,
    ) -> Result[EdiEnvelope, EdiError]:
        aggregate = await self.uow.edi_envelopes.get_by_id(tenant_id, envelope_id)
        if aggregate is None:
            not_found = EnvelopeNotFoundEdiError.for_id(envelope_id, tenant_id)
            logger.error(
                "edi_envelope_not_found",
                envelope_id=envelope_id,
                tenant_id=tenant_id,
                error_code=not_found.code,
            )
            return Result.fail(not_found)

        upd_res = aggregate.update(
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
        if upd_res.is_err:
            domain_err = upd_res.unwrap_err()
            logger.error(
                "edi_envelope_update_validation_failed",
                envelope_id=envelope_id,
                tenant_id=tenant_id,
                error_code=domain_err.code,
                reason=domain_err.message,
            )
            return Result.fail(domain_err)

        try:
            await self.uow.edi_envelopes.save(aggregate)
        except DuplicateEntityError:
            return Result.fail(
                EnvelopeAlreadyExistsEdiError.for_name(
                    aggregate.name, aggregate.trading_partner_id, tenant_id
                )
            )
        logger.info("edi_envelope_updated", envelope_id=envelope_id, tenant_id=tenant_id)
        return Result.ok(aggregate)
