"""Shared constrained types and common route boundary DTOs for EDI HTTP adapters."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ConstrainedId = Annotated[str, StringConstraints(min_length=1, max_length=255)]


class RouteResponse(BaseModel):
    route_id: str
    tenant_id: str
    direction: str


class RouteUpdateStatusResponse(BaseModel):
    status: Literal["ok"] = "ok"


class BaseRouteItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    route_id: str
    trading_partner_id: str
    partner_account_id: str | None = None
    name: str
    destination_type: str
    destination_name: str
    as2_connection_id: str | None = None
    sftp_connection_id: str | None = None
    status: str = Field(default="ACTIVE")
    active: bool = False
