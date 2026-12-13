from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from seedwork.events import EventEnvelope

from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.enums import MessageStatus


class EdiJsonRepositoryPort(Protocol):
    """Port for the Data-Plane EdiJson stage aggregate repository."""

    async def get_edi_json(self, trace_id: str, tenant_id: str | None = None) -> EdiJson | None: ...

    async def get_edi_jsons_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[EdiJson]: ...

    async def get_edi_json_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> EdiJson | None: ...

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[EdiJson]:
        """List metadata-only lineage JSON records (including root trace_id) without S3 hydration."""
        ...

    async def save(self, aggregate: EdiJson) -> Sequence[EventEnvelope]: ...

    async def flush_events(self, aggregate: EdiJson) -> Sequence[EventEnvelope]: ...

    async def update_edi_json_routing_metadata(
        self,
        trace_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        account_id: str | None = None,
        account_name: str | None = None,
        standard: str | None = None,
        doc_index: int | None = None,
        record_id: str | None = None,
    ) -> None: ...

    async def update_edi_json_status(self, trace_id: str, status: MessageStatus) -> None: ...

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None: ...


__all__ = [
    "EdiJsonRepositoryPort",
]
