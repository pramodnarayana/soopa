"""Pydantic HTTP boundary schemas for Outbound EDI Routes."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from unified_api.adapters.inbound.http.edi.dtos.common import BaseRouteItem, ConstrainedId


class CreateOutboundRouteRequest(BaseModel):
    trading_partner_id: ConstrainedId = Field(..., description="Target Trading Partner ID")
    partner_account_id: ConstrainedId | None = Field(
        None,
        description="Optional Partner Account ID for account-specific outbound routing",
    )
    name: str = Field(..., max_length=255, description="Name of the route")
    transaction_type: str = Field(
        "*",
        max_length=50,
        description="EDI Document / Transaction Type (e.g., '850', '856', 'ORDERS', or '*')",
    )
    edi_envelope_id: ConstrainedId | None = Field(
        None, description="Optional linked EDI Envelope ID defining interchange/standard parameters"
    )
    as2_connection_id: ConstrainedId | None = Field(
        None, description="ID of AS2 Connection for outbound delivery"
    )
    sftp_connection_id: ConstrainedId | None = Field(
        None, description="ID of SFTP Connection for outbound delivery"
    )

    @model_validator(mode="after")
    def check_exactly_one_destination(self) -> CreateOutboundRouteRequest:
        targets = [
            self.as2_connection_id is not None,
            self.sftp_connection_id is not None,
        ]
        if sum(targets) != 1:
            raise ValueError(
                "Exactly one delivery channel (as2_connection_id or sftp_connection_id) must be specified"
            )
        return self


class UpdateOutboundRouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: bool | None = None
    name: str | None = Field(None, max_length=255, description="Name of the outbound route")
    trading_partner_id: ConstrainedId | None = Field(None, description="Trading Partner ID")
    partner_account_id: ConstrainedId | None = Field(
        None, description="Optional Partner Account ID"
    )
    transaction_type: str | None = Field(None, max_length=50)
    edi_envelope_id: ConstrainedId | None = None
    as2_connection_id: ConstrainedId | None = None
    sftp_connection_id: ConstrainedId | None = None


class OutboundRouteItem(BaseRouteItem):
    transaction_type: str = "*"
    edi_envelope_id: str | None = None
