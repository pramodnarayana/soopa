"""Pydantic HTTP boundary schemas for pure PartnerAccount identity CRUD."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from unified_api.adapters.inbound.http.edi.dtos.common import ConstrainedId


class CreatePartnerAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trading_partner_id: ConstrainedId = Field(..., description="Owning Trading Partner ID")
    account_id: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Agreed external business Account ID shared with TMS (e.g., 'bluebuffalo', 'saia')",
    )
    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Human-readable Account Name (e.g., 'Blue Buffalo', 'Saia')",
    )
    status: Literal["ACTIVE", "INACTIVE"] = Field("ACTIVE", description="Account lifecycle status")


class UpdatePartnerAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str | None = Field(None, min_length=1, max_length=128)
    name: str | None = Field(None, min_length=1, max_length=255)
    status: Literal["ACTIVE", "INACTIVE"] | None = None


class PartnerAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    trading_partner_id: str
    account_id: str
    name: str
    status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
