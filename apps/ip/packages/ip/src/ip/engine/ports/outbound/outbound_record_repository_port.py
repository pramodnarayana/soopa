"""Port contract for storing and querying Layer 5 OutboundRecord audit records."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Sequence
from typing import Protocol

from ip.engine.domain.dispatch.enums import OutboundDispatchStatus
from ip.engine.domain.dispatch.outbound_record import OutboundRecord


class OutboundRecordRepositoryPort(Protocol):
    """Outbound repository port for Layer 5 raw outbound records."""

    @abstractmethod
    async def save(self, record: OutboundRecord) -> None:
        """Persists the outbound record into the partition-backed storage."""
        ...

    @abstractmethod
    async def save_fenced(
        self,
        record: OutboundRecord,
        *,
        expected_attempt_number: int,
        expected_status: str = OutboundDispatchStatus.IN_FLIGHT.value,
    ) -> bool:
        """Conditionally updates an IN_FLIGHT record only when (attempt_number, status) still match.

        Returns True when the fenced update succeeded (1 row updated), False when another worker
        already advanced the attempt or committed a terminal outcome.
        """
        ...

    @abstractmethod
    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
    ) -> OutboundRecord | None:
        """Retrieves an outbound record by primary key scoped to tenant."""
        ...

    @abstractmethod
    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[OutboundRecord]:
        """Retrieves outbound records associated with a trace ID."""
        ...

    async def get_by_idempotency_key(
        self,
        tenant_id: str,
        connection_id: str,
        idempotency_key: str,
    ) -> OutboundRecord | None:
        """Retrieves the most recent outbound record matching (tenant_id, connection_id, idempotency_key)."""
        return None

    async def list_records(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        app_id: str | None = None,
        stream_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[OutboundRecord]:
        """Lists Layer 5 outbound records filtered by connection, app, stream, or status."""
        return ()
