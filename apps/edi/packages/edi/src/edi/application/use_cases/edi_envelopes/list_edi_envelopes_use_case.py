"""Use Case for listing tenant-scoped EdiEnvelope aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort


class ListEdiEnvelopesUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self.uow = uow

    async def execute(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> Sequence[EdiEnvelope]:
        if trading_partner_id:
            return await self.uow.edi_envelopes.list_by_partner(tenant_id, trading_partner_id)
        return await self.uow.edi_envelopes.list_by_tenant(tenant_id)
