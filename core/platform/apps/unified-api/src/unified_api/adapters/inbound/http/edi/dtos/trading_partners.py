"""Pydantic HTTP boundary schemas for protocol-agnostic Trading Partners & Atomic AS2 Onboarding."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from unified_api.adapters.inbound.http.edi.dtos.as2_connections import As2ConnectionResponse
from unified_api.adapters.inbound.http.edi.dtos.local_as2_profiles import LocalAs2ProfileResponse
from unified_api.adapters.inbound.http.edi.dtos.sftp_connections import SftpConnectionResponse


class CreateTradingPartnerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    contact_name: str | None = Field(None, max_length=255)
    contact_email: str | None = Field(None, max_length=255)
    status: Literal["ACTIVE", "INACTIVE"] = Field(default="ACTIVE")
    functional_ack_mode: Literal["NONE", "ON_ACCEPT", "ALWAYS"] = Field(
        default="NONE",
        description="Default X12 997 Functional Acknowledgment policy across inbound traffic from this partner",
    )


class UpdateTradingPartnerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=255)
    contact_name: str | None = Field(None, max_length=255)
    contact_email: str | None = Field(None, max_length=255)
    status: Literal["ACTIVE", "INACTIVE"] | None = None
    functional_ack_mode: Literal["NONE", "ON_ACCEPT", "ALWAYS"] | None = None


class OnboardAs2TradingPartnerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # 4 required fields for < 2 minute onboarding
    partner_name: str = Field(..., min_length=1, max_length=255)
    remote_as2_id: str = Field(..., min_length=1, max_length=128)
    remote_url: str = Field(..., min_length=1, max_length=1024)
    remote_signing_cert_pem: str | None = Field(None, max_length=32768)

    # Optional business metadata
    contact_name: str | None = Field(None, max_length=255)
    contact_email: str | None = Field(None, max_length=255)
    functional_ack_mode: Literal["NONE", "ON_ACCEPT", "ALWAYS"] = Field(default="NONE")

    # Optional Advanced AS2 overrides
    connection_name: str | None = Field(None, max_length=255)
    local_profile_id: str | None = Field(None, max_length=128)
    environment: Literal["PROD", "TEST"] = Field(default="PROD")
    remote_encryption_cert_pem: str | None = Field(None, max_length=32768)
    encryption_algorithm: str = Field(default="AES256", max_length=50)
    signature_algorithm: str = Field(default="SHA256", max_length=50)
    mdn_mode: Literal["SYNC", "ASYNC", "NONE"] = Field(default="SYNC")
    mdn_signing_algorithm: str = Field(default="SHA256", max_length=50)
    async_mdn_url: str | None = Field(None, max_length=1024)
    compression_enabled: bool = Field(default=False)
    require_signed_inbound: bool = Field(default=True)
    require_encrypted_inbound: bool = Field(default=True)

    # Optional default route wiring
    inbound_webhook_id: str | None = Field(None, max_length=128)
    create_outbound_route: bool = Field(default=True)


class TradingPartnerResponse(BaseModel):
    id: str
    tenant_id: str
    name: str
    status: Literal["ACTIVE", "INACTIVE"]
    contact_name: str | None = None
    contact_email: str | None = None
    functional_ack_mode: Literal["NONE", "ON_ACCEPT", "ALWAYS"] = "NONE"
    as2_connections: list[As2ConnectionResponse] = Field(default_factory=list)
    sftp_connections: list[SftpConnectionResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class OnboardAs2TradingPartnerResponse(BaseModel):
    trading_partner: TradingPartnerResponse
    local_as2_profile: LocalAs2ProfileResponse
    as2_connection: As2ConnectionResponse
    inbound_route_id: str | None = None
    outbound_route_id: str | None = None
