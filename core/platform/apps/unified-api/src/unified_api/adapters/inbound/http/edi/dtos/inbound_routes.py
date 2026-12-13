"""Pydantic HTTP boundary schemas for Inbound EDI Routes."""

from __future__ import annotations

from typing import Annotated, Literal

from edi.domain.routing.enums import ContentMatchRuleType
from pydantic import BaseModel, ConfigDict, Field

from unified_api.adapters.inbound.http.edi.dtos.common import BaseRouteItem, ConstrainedId


class SegmentQualifierRulePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_type: Literal[ContentMatchRuleType.SEGMENT_QUALIFIER] = (
        ContentMatchRuleType.SEGMENT_QUALIFIER
    )
    transaction_type: str | None = Field(None, max_length=50)
    segment: str = Field(..., min_length=1, max_length=32)
    qualifier_element: str | None = Field(None, max_length=32)
    qualifier_value: str | None = Field(None, max_length=128)
    value_element: str = Field(..., min_length=1, max_length=32)
    equals: str = Field(..., min_length=1, max_length=255)


class JsonPathRulePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_type: Literal[ContentMatchRuleType.JSONPATH] = ContentMatchRuleType.JSONPATH
    transaction_type: str | None = Field(None, max_length=50)
    path: str = Field(..., min_length=1, max_length=512)
    equals: str = Field(..., min_length=1, max_length=255)


ContentMatchRulePayload = Annotated[
    SegmentQualifierRulePayload | JsonPathRulePayload,
    Field(discriminator="rule_type"),
]


class CreateInboundRouteRequest(BaseModel):
    name: str = Field(..., max_length=255, description="Name of the route")
    trading_partner_id: ConstrainedId = Field(
        ..., description="Trading Partner ID owning this inbound route"
    )
    partner_account_id: ConstrainedId | None = Field(
        None,
        description="Optional Partner Account ID (omit/null to match all accounts for this partner)",
    )
    isa_sender_id: str | None = Field(
        None, max_length=255, description="Optional ISA Sender ID override"
    )
    isa_receiver_id: str | None = Field(
        None, max_length=255, description="Optional ISA Receiver ID override"
    )
    gs_sender_id: str | None = Field(None, max_length=255, description="GS Sender ID to match")
    gs_receiver_id: str | None = Field(None, max_length=255, description="GS Receiver ID to match")
    transaction_type: str = Field(
        "*", max_length=50, description="EDI Transaction Type (e.g., '204', '990', or '*')"
    )
    content_match_rule: ContentMatchRulePayload | None = Field(
        None,
        description="Optional declarative content match rule (SEGMENT_QUALIFIER or JSONPATH)",
    )
    processing_mode: Literal["TRANSFORM", "PASSTHROUGH"] = Field(
        "TRANSFORM", description="Processing Mode"
    )
    webhook_id: ConstrainedId | None = Field(
        None, description="ID of Webhook for transformation routing"
    )
    as2_connection_id: ConstrainedId | None = Field(
        None, description="ID of AS2 Connection for Direct Bridging"
    )
    sftp_connection_id: ConstrainedId | None = Field(
        None, description="ID of SFTP Connection for Direct Bridging"
    )
    functional_ack_mode: Literal["NONE", "ON_ACCEPT", "ALWAYS"] | None = Field(
        None,
        description="Optional route override for X12 997 policy (omit or null to inherit Trading Partner default)",
    )
    webhook_payload_format: Literal["EDI_JSON", "BUSINESS_JSON"] = Field(
        "EDI_JSON",
        description="Webhook delivery payload format (default EDI_JSON; BUSINESS_JSON for canonical schema)",
    )


class UpdateInboundRouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: bool | None = None
    name: str | None = Field(None, max_length=255, description="Name of the inbound route")
    trading_partner_id: ConstrainedId | None = Field(None, description="Trading Partner ID")
    partner_account_id: ConstrainedId | None = Field(
        None, description="Optional Partner Account ID"
    )
    isa_sender_id: str | None = Field(None, max_length=255)
    isa_receiver_id: str | None = Field(None, max_length=255)
    gs_sender_id: str | None = Field(None, max_length=255)
    gs_receiver_id: str | None = Field(None, max_length=255)
    transaction_type: str | None = Field(None, max_length=50)
    content_match_rule: ContentMatchRulePayload | None = None
    processing_mode: Literal["TRANSFORM", "PASSTHROUGH"] | None = None
    webhook_id: ConstrainedId | None = None
    as2_connection_id: ConstrainedId | None = None
    sftp_connection_id: ConstrainedId | None = None
    functional_ack_mode: Literal["NONE", "ON_ACCEPT", "ALWAYS"] | None = None
    webhook_payload_format: Literal["EDI_JSON", "BUSINESS_JSON"] | None = None


class InboundRouteItem(BaseRouteItem):
    webhook_id: str | None = None
    isa_sender_id: str | None = None
    isa_receiver_id: str | None = None
    gs_sender_id: str | None = None
    gs_receiver_id: str | None = None
    transaction_type: str
    content_match_rule: ContentMatchRulePayload | None = None
    processing_mode: str = "TRANSFORM"
    functional_ack_mode: str | None = None
    webhook_payload_format: str = "EDI_JSON"
