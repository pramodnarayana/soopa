"""Port for the Data-Plane BusinessJson stage aggregate repository."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from seedwork.domain.types import JsonDict
from seedwork.events import EventEnvelope

from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.enums import MessageStatus

__all__ = ["BusinessJsonRepositoryPort"]


class BusinessJsonRepositoryPort(Protocol):
    """Port for the Data-Plane BusinessJson stage aggregate repository."""

    async def get_by_id(self, tenant_id: str, business_json_id: str) -> BusinessJson | None: ...

    async def get_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[BusinessJson]: ...

    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> BusinessJson | None: ...

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[BusinessJson]:
        """List metadata-only lineage BusinessJson records without S3 hydration."""
        ...

    async def save(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]: ...

    async def flush_events(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]: ...

    async def update_routing_metadata(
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

    async def update_status(
        self,
        trace_id: str,
        status: MessageStatus,
        *,
        status_message: str | None = None,
        error_code: str | None = None,
        error_details: JsonDict | None = None,
    ) -> None: ...

    async def update_non_failed_status(self, trace_id: str, status: MessageStatus) -> None: ...

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None: ...
