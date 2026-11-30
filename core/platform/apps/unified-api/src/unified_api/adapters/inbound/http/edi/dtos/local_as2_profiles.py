"""Pydantic HTTP boundary schemas for tenant-owned Local AS2 Profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from unified_api.adapters.inbound.http.edi.dtos.certificates import X509CertificateDetailPayload


class CreateLocalAs2ProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    environment: Literal["PROD", "TEST"] = Field(default="TEST")
    as2_id: str | None = Field(None, min_length=1, max_length=128)
    is_default: bool = Field(default=False)
    public_cert_pem: str | None = Field(None, max_length=32768)
    private_key_pem: str | None = Field(None, max_length=32768)


class UpdateLocalAs2ProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=255)
    as2_id: str | None = Field(None, min_length=1, max_length=128)
    is_default: bool | None = None
    active: bool | None = None


class RotateLocalAs2ProfileCertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["generate", "upload"] = Field(...)
    public_cert_pem: str | None = Field(None, max_length=32768)
    private_key_pem: str | None = Field(None, max_length=32768)


class As2AlgorithmCapabilityPayload(BaseModel):
    code: str
    label: str
    recommended: bool = False
    legacy: bool = False


class As2StationCapabilitiesPayload(BaseModel):
    protocol_version: str
    message_format: str
    compression: str
    transport_protocols: list[str]
    encryption_algorithms: list[As2AlgorithmCapabilityPayload]
    signature_algorithms: list[As2AlgorithmCapabilityPayload]
    mdn_modes: list[As2AlgorithmCapabilityPayload]
    mdn_signing_algorithms: list[As2AlgorithmCapabilityPayload]
    mic_algorithms: list[str]


class LocalAs2ProfileResponse(BaseModel):
    id: str
    tenant_id: str
    name: str
    as2_id: str
    environment: Literal["PROD", "TEST"]
    is_default: bool
    as2_url: str
    as2_http_url: str
    public_cert_pem: str
    cert_fingerprint_sha256: str | None = None
    cert_serial_number: str | None = None
    cert_subject_cn: str | None = None
    cert_not_before: datetime | None = None
    cert_not_after: datetime | None = None
    has_rollover_cert: bool = False
    prev_cert_not_after: datetime | None = None
    rollover_certificate: X509CertificateDetailPayload | None = None
    capabilities: As2StationCapabilitiesPayload
    active: bool
    created_at: datetime
    updated_at: datetime


class LocalAs2CertificateExportPayload(BaseModel):
    filename: str
    pem: str
    sha256_fingerprint: str | None = None
    serial_number: str | None = None
    subject_cn: str | None = None
    not_before: datetime | None = None
    not_after: datetime | None = None


class LocalAs2ProfileExportResponse(BaseModel):
    """Public-only partner exchange sheet — NEVER exposes private key material."""

    profile_id: str
    name: str
    environment: Literal["PROD", "TEST"]
    as2_id: str
    as2_url: str
    as2_http_url: str
    capabilities: As2StationCapabilitiesPayload
    certificate: LocalAs2CertificateExportPayload
