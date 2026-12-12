"""StreamSyncState domain aggregate holding Data Plane runtime pull-sync watermarks."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import ClassVar

from seedwork.domain.aggregate import AggregateRoot
from seedwork.utils import generate_id

from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.replication.enums import CursorUpdatePolicy
from ip.engine.domain.replication.events import (
    ConnectionEntityCheckpointedEvent,
    ConnectionEntityCheckpointResetEvent,
)

__all__ = ["CursorUpdatePolicy", "StreamSyncState", "is_cursor_advancing"]


def is_cursor_advancing(current: str | None, candidate: str) -> bool:
    """Returns True when `candidate` is strictly greater than or equal to `current`."""
    if not current:
        return True
    try:
        curr_dt = datetime.fromisoformat(current.replace("Z", "+00:00"))
        cand_dt = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        if curr_dt.tzinfo is None:
            curr_dt = curr_dt.replace(tzinfo=UTC)
        if cand_dt.tzinfo is None:
            cand_dt = cand_dt.replace(tzinfo=UTC)
        return cand_dt >= curr_dt
    except ValueError:
        pass
    try:
        return int(candidate) >= int(current)
    except ValueError:
        pass
    return candidate >= current


@dataclass(kw_only=True, eq=False)
class StreamSyncState(AggregateRoot):
    """Data Plane runtime watermark state for a subscribed connection entity stream.

    Owned exclusively by the Tenant Data Plane (`public.stream_sync_state`) so sync execution
    never performs cross-plane writes to Control Plane configuration tables.
    """

    ID_PREFIX: ClassVar[str] = IpIdPrefix.STREAM.value

    id: str
    tenant_id: str
    connection_id: str
    stream_name: str
    cursor_value: str | None = None
    records_synced_count: int = 0
    latest_generation_id: int = 0
    last_synced_at: datetime | None = None
    consecutive_failures: int = 0
    last_error_code: str | None = None
    last_error_message: str | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
        initial_cursor: str | None = None,
    ) -> StreamSyncState:
        """Creates an initial Data Plane watermark record for a stream."""
        return cls(
            id=generate_id(cls.ID_PREFIX),
            tenant_id=tenant_id.strip(),
            connection_id=connection_id.strip(),
            stream_name=stream_name.strip(),
            cursor_value=initial_cursor,
            records_synced_count=0,
            latest_generation_id=0,
            last_synced_at=None,
            consecutive_failures=0,
            last_error_code=None,
            last_error_message=None,
            updated_at=datetime.now(UTC),
        )

    def advance_checkpoint(
        self,
        *,
        new_cursor_value: str | None,
        records_in_batch: int = 1,
        generation_id: int | None = None,
        synced_at: datetime | None = None,
        cursor_policy: CursorUpdatePolicy = CursorUpdatePolicy.MONOTONIC,
    ) -> None:
        """Advances the stream cursor and counters atomically inside a Data Plane page commit."""
        now = synced_at or datetime.now(UTC)
        if generation_id is not None and generation_id > self.latest_generation_id:
            self.latest_generation_id = generation_id
            self.records_synced_count = max(0, records_in_batch)
        else:
            self.records_synced_count += max(0, records_in_batch)
        self.last_synced_at = now
        self.updated_at = now

        if new_cursor_value and (
            cursor_policy is CursorUpdatePolicy.OVERWRITE
            or is_cursor_advancing(self.cursor_value, new_cursor_value)
        ):
            self.cursor_value = new_cursor_value
            self.add_domain_event(
                ConnectionEntityCheckpointedEvent(
                    entity_id=self.id,
                    tenant_id=self.tenant_id,
                    connection_id=self.connection_id,
                    stream_name=self.stream_name,
                    cursor_value=new_cursor_value,
                    records_synced_count=self.records_synced_count,
                )
            )

    def record_success(
        self,
        *,
        generation_id: int | None = None,
        end_checkpoint: str | None = None,
        records_synced_count: int | None = None,
        synced_at: datetime | None = None,
        cursor_policy: CursorUpdatePolicy = CursorUpdatePolicy.MONOTONIC,
    ) -> None:
        """Records a completed sync run (including 0-record runs) so scheduled cadence advances."""
        now = synced_at or datetime.now(UTC)
        if end_checkpoint and (
            cursor_policy is CursorUpdatePolicy.OVERWRITE
            or is_cursor_advancing(self.cursor_value, end_checkpoint)
        ):
            self.cursor_value = end_checkpoint
        if generation_id is not None and generation_id > self.latest_generation_id:
            self.latest_generation_id = generation_id
        if records_synced_count is not None:
            self.records_synced_count = max(0, records_synced_count)
        self.last_synced_at = now
        self.consecutive_failures = 0
        self.last_error_code = None
        self.last_error_message = None
        self.updated_at = now

    def record_failure(
        self,
        *,
        error_code: str,
        error_message: str,
        failed_at: datetime | None = None,
    ) -> None:
        """Records a sync failure and increments the consecutive failure backoff counter."""
        now = failed_at or datetime.now(UTC)
        self.consecutive_failures += 1
        self.last_error_code = error_code
        self.last_error_message = error_message
        self.updated_at = now

    def reset_checkpoint(self) -> None:
        """Resets cursor and counters to UNSYNCED while preserving stream identity."""
        self.cursor_value = None
        self.records_synced_count = 0
        self.last_synced_at = None
        self.consecutive_failures = 0
        self.last_error_code = None
        self.last_error_message = None
        self.updated_at = datetime.now(UTC)
        self.add_domain_event(
            ConnectionEntityCheckpointResetEvent(
                entity_id=self.id,
                tenant_id=self.tenant_id,
                connection_id=self.connection_id,
                stream_name=self.stream_name,
            )
        )
