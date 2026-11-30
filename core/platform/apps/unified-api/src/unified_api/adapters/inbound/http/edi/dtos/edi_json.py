"""Pydantic HTTP boundary schemas for Outbound EDI JSON Submission."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field
from seedwork.domain.types import JsonDict

from unified_api.adapters.inbound.http.edi.dtos.common import ConstrainedId


class OutboundMessageStatus(StrEnum):
    ACCEPTED = "ACCEPTED"


class OutboundMessageRequest(BaseModel):
    account_id: ConstrainedId = Field(
        ...,
        description="Agreed external Partner Account ID (e.g., 'bluebuffalo', 'saia'); resolves Trading Partner and Outbound Route automatically",
    )
    payload: JsonDict | list[JsonDict] = Field(
        ..., description="The JSON payload representing the EDI document(s)"
    )
    transaction_type: str | None = Field(
        None, max_length=50, description="The EDI transaction type, e.g., '204', '850'"
    )


class OutboundMessageResponse(BaseModel):
    trace_id: str = Field(..., description="The Trace ID to track the message lifecycle")
    status: OutboundMessageStatus = Field(default=OutboundMessageStatus.ACCEPTED)
