"""Pydantic HTTP boundary schemas for Outbound EDI JSON Submission."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from seedwork.domain.types import JsonDict

from unified_api.adapters.inbound.http.edi.dtos.common import ConstrainedId


class OutboundMessageStatus(StrEnum):
    ACCEPTED = "ACCEPTED"


class OutboundMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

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
    payload_format: Literal["EDI_JSON", "BUSINESS_JSON"] | None = Field(
        None,
        description="Optional wire payload format override ('EDI_JSON' or 'BUSINESS_JSON'); auto-detected when omitted.",
    )

    @field_validator("payload")
    @classmethod
    def _reject_empty_payload(cls, value: JsonDict | list[JsonDict]) -> JsonDict | list[JsonDict]:
        if not value:
            raise ValueError("payload must not be empty.")
        return value


class OutboundMessageResponse(BaseModel):
    trace_id: str = Field(..., description="The Trace ID to track the message lifecycle")
    status: OutboundMessageStatus = Field(default=OutboundMessageStatus.ACCEPTED)
