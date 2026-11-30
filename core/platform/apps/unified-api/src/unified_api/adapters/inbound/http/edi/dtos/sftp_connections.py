"""Pydantic HTTP boundary schemas for Partner SFTP Connections."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CreateSftpConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trading_partner_id: str = Field(..., min_length=1, max_length=128)
    name: str = Field(..., min_length=1, max_length=255)
    environment: Literal["PROD", "TEST"] = Field(default="PROD")
    host: str = Field(..., min_length=1, max_length=1024)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(..., min_length=1, max_length=255)
    host_key: str | None = None
    inbound_remote_path: str | None = Field(None, max_length=1024)
    outbound_remote_path: str | None = Field(None, max_length=1024)
    password: str | None = Field(None, max_length=1024)
    private_key_pem: str | None = Field(None, max_length=16384)
    active: bool = Field(default=True)


class UpdateSftpConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=255)
    environment: Literal["PROD", "TEST"] | None = None
    host: str | None = Field(None, min_length=1, max_length=1024)
    port: int | None = Field(None, ge=1, le=65535)
    username: str | None = Field(None, min_length=1, max_length=255)
    host_key: str | None = None
    inbound_remote_path: str | None = Field(None, max_length=1024)
    outbound_remote_path: str | None = Field(None, max_length=1024)
    password: str | None = Field(None, max_length=1024)
    private_key_pem: str | None = Field(None, max_length=16384)
    active: bool | None = None


class SftpConnectionResponse(BaseModel):
    id: str
    tenant_id: str
    trading_partner_id: str
    name: str
    environment: Literal["PROD", "TEST"]
    host: str
    port: int
    username: str
    host_key: str | None = None
    inbound_remote_path: str | None = None
    outbound_remote_path: str | None = None
    has_password: bool
    has_credentials_vault_ref: bool
    active: bool
    created_at: datetime
    updated_at: datetime


class TestSFTPConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = Field(..., max_length=1024, description="Host URL or IP")
    port: int = Field(22, ge=1, le=65535, description="Valid TCP port (1-65535)")
    username: str = Field(..., max_length=255, description="SFTP username")
    password: str | None = Field(
        None, max_length=1024, description="Password to authenticate with the SFTP server"
    )
    private_key_pem: str | None = Field(
        None,
        max_length=16384,
        description="Optional ad-hoc SSH private key PEM (never accepts vault refs)",
    )


class TestConnectionResponse(BaseModel):
    success: bool
    reason: str | None = None
