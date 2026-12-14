"""Pydantic HTTP boundary schemas for interactive EDI Tool transformations."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from edi.application.use_cases.edi_tools.transform_edi_tool_payload_use_case import (
    EdiToolAction,
)
from edi.domain.transaction.enums import EdiStandard

_MAX_EDI_TOOL_PAYLOAD_CHARS = 5_242_880  # 5 MiB guard preventing unbounded JSON/Bots parsing


class TransformRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: EdiToolAction = Field(..., description="One of: EDI_TO_JSON, JSON_TO_EDI")
    payload: str = Field(
        ...,
        min_length=1,
        max_length=_MAX_EDI_TOOL_PAYLOAD_CHARS,
        description="The raw EDI or JSON payload to transform.",
    )
    standard: EdiStandard | None = Field(
        default=None,
        description="Optional EDI standard ('x12' or 'edifact').",
    )
    version: str | None = Field(
        default=None,
        max_length=20,
        description="Optional target EDI release version (e.g., '005010', '004010', '003040', 'D96A').",
    )
    transaction_type: str | None = Field(
        default=None,
        max_length=50,
        description="Optional transaction set code (e.g., '204', '850', 'ORDERS').",
    )

    @field_validator("payload")
    @classmethod
    def _reject_whitespace_only_payload(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("payload cannot be empty or whitespace-only.")
        return value


class TransformResponse(BaseModel):
    result: str | None = None
    valid: bool = False
    error: str | None = None
    detected_standard: str | None = None
    detected_version: str | None = None
    detected_transaction_type: str | None = None
    api_payload: str | None = None
    business_json: str | None = None
    business_api_payload: str | None = None
    normalized_edi_json: str | None = None
