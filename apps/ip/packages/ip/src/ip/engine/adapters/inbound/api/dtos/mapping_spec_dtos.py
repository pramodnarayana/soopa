"""Pydantic HTTP request and response DTOs for declarative Field Mapping Specs."""

from __future__ import annotations

from pydantic import BaseModel, Field
from seedwork.domain.types import JsonDict, JsonPrimitive


class MappingRuleHttpDTO(BaseModel):
    """HTTP DTO representing a single field mapping rule."""

    target_field: str = Field(..., min_length=1)
    rule_type: str = Field(default="DIRECT")
    source_field: str | None = None
    constant_value: JsonPrimitive = None
    gem_entity_domain: str | None = None


class SaveMappingSpecHttpRequest(BaseModel):
    """HTTP request DTO to create or update a MappingSpec."""

    mapping_spec_id: str | None = None
    name: str = Field(..., min_length=1, max_length=255)
    description: str = Field(default="")
    source_type: str = Field(..., min_length=1)
    target_connection_id: str = Field(..., min_length=1)
    target_entity_name: str = Field(..., min_length=1)
    rules: list[MappingRuleHttpDTO] = Field(default_factory=list)
    is_active: bool = True


class MappingSpecHttpResponse(BaseModel):
    """HTTP response DTO representing a saved MappingSpec."""

    id: str
    tenant_id: str
    name: str
    description: str
    source_type: str
    target_connection_id: str
    target_entity_name: str
    rules: list[MappingRuleHttpDTO] = Field(default_factory=list)
    is_active: bool


class PreviewMappingSpecHttpRequest(BaseModel):
    """HTTP request DTO to dry-run MappingRules against a sample payload."""

    rules: list[MappingRuleHttpDTO] = Field(default_factory=list)
    sample_payload: JsonDict = Field(default_factory=dict)
    gem_sample_overrides: dict[str, str] = Field(default_factory=dict)
    source_connection_id: str | None = None
    target_connection_id: str | None = None


class UnresolvedGemFieldHttpDTO(BaseModel):
    """HTTP DTO reporting a GEM_LOOKUP field that lacked a sample mapping."""

    target_field: str
    entity_domain: str
    source_value: str


class PreviewMappingSpecHttpResponse(BaseModel):
    """HTTP response DTO for a declarative Field Mapping preview."""

    projected_payload: JsonDict = Field(default_factory=dict)
    unresolved_gem_fields: list[UnresolvedGemFieldHttpDTO] = Field(default_factory=list)


__all__ = [
    "MappingRuleHttpDTO",
    "MappingSpecHttpResponse",
    "PreviewMappingSpecHttpRequest",
    "PreviewMappingSpecHttpResponse",
    "SaveMappingSpecHttpRequest",
    "UnresolvedGemFieldHttpDTO",
]
