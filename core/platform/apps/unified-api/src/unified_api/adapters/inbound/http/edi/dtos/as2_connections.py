"""Pydantic HTTP boundary schemas for bilateral AS2 Connections."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from unified_api.adapters.inbound.http.edi.dtos.certificates import X509CertificateDetailPayload


class CreateAs2ConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trading_partner_id: str = Field(..., min_length=1, max_length=128)
    local_profile_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=255)
    environment: Literal["PROD", "TEST"] = Field(default="PROD")
    remote_as2_id: str = Field(..., min_length=1, max_length=128)
    remote_url: str = Field(..., min_length=1, max_length=1024)
    remote_signing_cert_pem: str | None = Field(None, max_length=32768)
    remote_encryption_cert_pem: str | None = Field(None, max_length=32768)
    encryption_algorithm: str = Field(default="AES256", max_length=50)
    signature_algorithm: str = Field(default="SHA256", max_length=50)
    mdn_mode: Literal["SYNC", "ASYNC", "NONE"] = Field(default="SYNC")
    mdn_signing_algorithm: str = Field(default="SHA256", max_length=50)
    async_mdn_url: str | None = Field(None, max_length=1024)
    compression_enabled: bool = Field(default=False)
    require_signed_inbound: bool = Field(default=True)
    require_encrypted_inbound: bool = Field(default=True)
    active: bool = Field(default=True)


class UpdateAs2ConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=255)
    local_profile_id: str | None = Field(None, min_length=1, max_length=128)
    environment: Literal["PROD", "TEST"] | None = None
    remote_as2_id: str | None = Field(None, min_length=1, max_length=128)
    remote_url: str | None = Field(None, min_length=1, max_length=1024)
    encryption_algorithm: str | None = Field(None, max_length=50)
    signature_algorithm: str | None = Field(None, max_length=50)
    mdn_mode: Literal["SYNC", "ASYNC", "NONE"] | None = None
    mdn_signing_algorithm: str | None = Field(None, max_length=50)
    async_mdn_url: str | None = Field(None, max_length=1024)
    compression_enabled: bool | None = None
    require_signed_inbound: bool | None = None
    require_encrypted_inbound: bool | None = None
    active: bool | None = None


class RotateAs2ConnectionCertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cert_pem: str = Field(..., min_length=1, max_length=32768)
    slot: Literal["SIGNING", "ENCRYPTION"] = Field(default="SIGNING")


_MAX_TEST_AS2_PAYLOAD_CHARS = 1_048_576  # Matches DropzoneTextarea 1 MiB limit


class TestAS2ConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    custom_payload: str | None = Field(
        default=None,
        min_length=1,
        max_length=_MAX_TEST_AS2_PAYLOAD_CHARS,
        description="Optional custom EDI payload to send",
    )

    @field_validator("custom_payload")
    @classmethod
    def _reject_whitespace_only_payload(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("custom_payload cannot be whitespace-only.")
        return value


class TestAS2ConnectionResponse(BaseModel):
    success: bool
    mdn_disposition: str | None = None
    reason: str | None = None
    sent_payload: str | None = None
    raw_mdn: str | None = None


class As2ConnectionResponse(BaseModel):
    id: str
    tenant_id: str
    trading_partner_id: str
    local_profile_id: str
    name: str
    environment: Literal["PROD", "TEST"]
    remote_as2_id: str
    remote_url: str
    has_remote_signing_cert: bool
    has_prev_remote_signing_cert: bool
    signing_cert_fingerprint_sha256: str | None = None
    signing_cert_not_after: datetime | None = None
    has_remote_encryption_cert: bool
    has_prev_remote_encryption_cert: bool
    encryption_cert_fingerprint_sha256: str | None = None
    encryption_cert_not_after: datetime | None = None
    signing_certificate: X509CertificateDetailPayload | None = None
    prev_signing_certificate: X509CertificateDetailPayload | None = None
    encryption_certificate: X509CertificateDetailPayload | None = None
    prev_encryption_certificate: X509CertificateDetailPayload | None = None
    encryption_algorithm: str
    signature_algorithm: str
    mdn_mode: str
    mdn_signing_algorithm: str
    async_mdn_url: str | None = None
    compression_enabled: bool
    require_signed_inbound: bool
    require_encrypted_inbound: bool
    active: bool
    created_at: datetime
    updated_at: datetime
