"""Pydantic HTTP boundary schemas for EDI Envelopes."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from unified_api.adapters.inbound.http.edi.dtos.common import ConstrainedId


class CreateEdiEnvelopeRequest(BaseModel):
    trading_partner_id: ConstrainedId = Field(..., description="Target Trading Partner ID")
    name: str = Field(..., max_length=255, description="Human-readable label for the envelope")
    standard: Literal["X12", "EDIFACT"] = Field(
        ..., description="EDI interchange standard ('X12' or 'EDIFACT')"
    )
    version: str | None = Field(
        None,
        max_length=50,
        description="Standard version / release (e.g., '005010' for X12, 'D96A' for EDIFACT)",
    )
    usage_indicator: Literal["P", "T"] = Field(
        "P", description="Interchange usage indicator: 'P' (Production) or 'T' (Test)"
    )
    interchange_sender_qualifier: str | None = Field(
        None,
        max_length=4,
        description="Interchange sender qualifier (X12 ISA05 2-char, EDIFACT UNB 1-4 char)",
    )
    interchange_sender_id: str = Field(
        ..., max_length=35, description="Interchange sender ID (X12 ISA06 or EDIFACT UNB S002)"
    )
    interchange_receiver_qualifier: str | None = Field(
        None,
        max_length=4,
        description="Interchange receiver qualifier (X12 ISA07 2-char, EDIFACT UNB 1-4 char)",
    )
    interchange_receiver_id: str = Field(
        ..., max_length=35, description="Interchange receiver ID (X12 ISA08 or EDIFACT UNB S003)"
    )
    gs_sender_id: str | None = Field(
        None, max_length=35, description="X12 Functional Group Sender ID (GS02)"
    )
    gs_receiver_id: str | None = Field(
        None, max_length=35, description="X12 Functional Group Receiver ID (GS03)"
    )
    syntax_identifier: str | None = Field(
        None, max_length=10, description="EDIFACT UNB Syntax Identifier (e.g., 'UNOA:3', 'UNOC:3')"
    )
    segment_terminator: str | None = Field(None, max_length=4)
    element_separator: str | None = Field(None, max_length=4)
    subelement_separator: str | None = Field(None, max_length=4)


class UpdateEdiEnvelopeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, max_length=255)
    standard: Literal["X12", "EDIFACT"] | None = None
    version: str | None = Field(None, max_length=50)
    usage_indicator: Literal["P", "T"] | None = None
    interchange_sender_qualifier: str | None = Field(None, max_length=4)
    interchange_sender_id: str | None = Field(None, max_length=35)
    interchange_receiver_qualifier: str | None = Field(None, max_length=4)
    interchange_receiver_id: str | None = Field(None, max_length=35)
    gs_sender_id: str | None = Field(None, max_length=35)
    gs_receiver_id: str | None = Field(None, max_length=35)
    syntax_identifier: str | None = Field(None, max_length=10)
    segment_terminator: str | None = Field(None, max_length=4)
    element_separator: str | None = Field(None, max_length=4)
    subelement_separator: str | None = Field(None, max_length=4)


class EdiEnvelopeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    trading_partner_id: str
    name: str
    standard: str
    version: str
    usage_indicator: str
    interchange_sender_qualifier: str
    interchange_sender_id: str
    interchange_receiver_qualifier: str
    interchange_receiver_id: str
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    syntax_identifier: str | None = None
    segment_terminator: str | None = None
    element_separator: str | None = None
    subelement_separator: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
