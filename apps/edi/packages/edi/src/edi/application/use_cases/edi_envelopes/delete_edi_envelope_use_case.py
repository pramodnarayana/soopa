"""Use Case for soft-deleting an EdiEnvelope aggregate after verifying it is not in use."""

from __future__ import annotations

import structlog
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import EdiError, EnvelopeInUseEdiError, EnvelopeNotFoundEdiError
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class DeleteEdiEnvelopeUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(
        self, tenant_id: str, envelope_id: str, idempotency_key: str | None = None
    ) -> Result[None, EdiError]:
        aggregate = await self.uow.edi_envelopes.get_by_id(tenant_id, envelope_id)
        if aggregate is None:
            return Result.fail(EnvelopeNotFoundEdiError.for_id(envelope_id, tenant_id))

        if await self.uow.edi_envelopes.is_in_use(tenant_id, envelope_id):
            return Result.fail(EnvelopeInUseEdiError.for_id(envelope_id, tenant_id))

        del_res = aggregate.mark_deleted(idempotency_key=idempotency_key)
        if del_res.is_err:
            return Result.fail(del_res.unwrap_err())

        await self.uow.edi_envelopes.delete(aggregate)
        logger.info("edi_envelope_deleted", envelope_id=envelope_id, tenant_id=tenant_id)
        return Result.ok(None)
