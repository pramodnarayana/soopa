"""Pydantic HTTP request and response DTOs for Global Entity Map (GEM) Crosswalk management."""

from __future__ import annotations

from pydantic import BaseModel, Field


class GemEntryHttpResponse(BaseModel):
    """HTTP response DTO representing a GlobalEntityMap crosswalk entry."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    entity_domain: str
    canonical_id: str
    source_connection_id: str
    source_entity_id: str
    dest_connection_id: str | None = None
    dest_entity_id: str | None = None
    natural_key: str | None = None
    match_status: str
    created_at: str
    updated_at: str


class ReconcileGemHttpRequest(BaseModel):
    """HTTP request DTO to reconcile source and destination normalized records by natural key."""

    entity_domain: str = Field(..., min_length=1, max_length=128)
    source_connection_id: str = Field(..., min_length=1, max_length=64)
    dest_connection_id: str = Field(..., min_length=1, max_length=64)
    natural_key_field: str = Field(..., min_length=1, max_length=128)
    chunk_size: int = Field(default=200, ge=1, le=500)


class ReconcileGemHttpResponse(BaseModel):
    """HTTP response DTO reporting counters from a GEM crosswalk reconciliation run."""

    entity_domain: str
    source_connection_id: str
    dest_connection_id: str
    natural_key_field: str
    scanned_source_count: int
    indexed_dest_count: int
    auto_matched_count: int
    unmatched_count: int
    already_confirmed_count: int


class ConfirmGemMatchHttpRequest(BaseModel):
    """HTTP request DTO confirming a destination external ID for a GEM entry."""

    dest_connection_id: str = Field(..., min_length=1, max_length=64)
    dest_entity_id: str = Field(..., min_length=1, max_length=255)


__all__ = [
    "ConfirmGemMatchHttpRequest",
    "GemEntryHttpResponse",
    "ReconcileGemHttpRequest",
    "ReconcileGemHttpResponse",
]
