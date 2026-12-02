"""Outbound Port Protocol for tenant-scoped AckReceipt persistence."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from edi.domain.transaction.ack_receipt import AckReceipt, AckReceiptStatus


class AckReceiptRepositoryPort(Protocol):
    """Repository port for storing and querying functional acknowledgment & receipt records."""

    async def save(self, receipt: AckReceipt) -> AckReceipt: ...

    async def get_by_trace_id(self, tenant_id: str, trace_id: str) -> Sequence[AckReceipt]: ...

    async def get_by_ack_trace_id(self, tenant_id: str, ack_trace_id: str) -> AckReceipt | None: ...

    async def update_status_by_ack_trace_id(
        self,
        tenant_id: str,
        ack_trace_id: str,
        status: AckReceiptStatus,
    ) -> None: ...


__all__ = ["AckReceiptRepositoryPort"]
