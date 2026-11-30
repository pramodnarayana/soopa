from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ApiTokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    client_id: str
    scopes: list[str]
    active: bool
    last_used_at: datetime | None
    expires_at: datetime | None
    created_at: datetime


class ApiTokenCreatedResponse(ApiTokenResponse):
    token: str


class ApiTokenScopeOptionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    domain: str
    resource: str
    action: str
    display_name: str
    description: str
    is_sensitive: bool


class CreateApiTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., max_length=255)
    scopes: list[str] | None = Field(
        default=None,
        description="Explicit machine capability scopes granted to this token.",
    )
    expires_at: datetime | None = None


class UpdateApiTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, max_length=255)
    active: bool | None = None
    scopes: list[str] | None = None
