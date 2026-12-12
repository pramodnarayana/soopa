"""Pydantic HTTP request and response DTOs for SyncRuns."""

from __future__ import annotations

from datetime import datetime

from ip.engine.domain.replication.enums import SyncRunKind
from pydantic import BaseModel, Field, field_validator


class TriggerSyncRunHttpRequest(BaseModel):
    """HTTP request DTO to queue an asynchronous pull synchronization run."""

    stream_name: str = Field(..., min_length=1)
    forced_kind: SyncRunKind | None = None
    correlation_id: str | None = None


class CancelSyncRunHttpRequest(BaseModel):
    """HTTP request DTO to cancel an active pull synchronization run."""

    reason: str = Field(default="Cancelled by user", min_length=1, max_length=255)

    @field_validator("reason", mode="before")
    @classmethod
    def _normalize_reason(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or "Cancelled by user"
        return value


class SyncRunHttpResponse(BaseModel):
    """HTTP response DTO representing a pull synchronization run."""

    run_id: str
    tenant_id: str
    connection_id: str
    stream_name: str
    kind: str
    generation_id: int
    status: str
    start_checkpoint: str | None = None
    end_checkpoint: str | None = None
    pages_count: int
    records_count: int
    bytes_count: int
    retry_count: int
    error_code: str | None = None
    error_message: str | None = None
    trace_id: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


__all__ = [
    "CancelSyncRunHttpRequest",
    "SyncRunHttpResponse",
    "TriggerSyncRunHttpRequest",
]
