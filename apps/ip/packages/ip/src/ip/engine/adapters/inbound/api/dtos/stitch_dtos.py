"""Pydantic HTTP request and response DTOs for Workflow Blueprints, Hub Entities, Stitches, and Runs."""

from __future__ import annotations

from datetime import datetime

from ip.engine.domain.stitch.stitch import StitchStatus
from pydantic import BaseModel, ConfigDict, Field
from seedwork.domain.types import JsonDict, JsonValue


class BlueprintEventRouteHttpResponse(BaseModel):
    """HTTP response DTO describing one event route owned by a Blueprint."""

    canonical_event_type: str
    target_handler_id: str
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""


class ConnectionSlotHttpResponse(BaseModel):
    """HTTP response DTO describing a Blueprint connection slot."""

    key: str
    label: str
    description: str = ""
    role: str
    cardinality: str
    required: bool
    allowed_app_ids: list[str] = Field(default_factory=list)
    allowed_categories: list[str] = Field(default_factory=list)


class BlueprintConfigFieldHttpResponse(BaseModel):
    """HTTP response DTO describing a typed Blueprint configuration field."""

    key: str
    label: str
    field_type: str
    description: str = ""
    required: bool = False
    default: JsonValue = None
    enum_values: list[str] = Field(default_factory=list)
    min_value: int | None = None
    max_value: int | None = None


class BlueprintStepHttpResponse(BaseModel):
    """HTTP response DTO describing a logical execution step in a Blueprint."""

    step_id: str
    label: str
    handler_id: str
    description: str = ""


class BlueprintHttpResponse(BaseModel):
    """HTTP response DTO representing a PUBLIC Workflow Blueprint manifest."""

    id: str
    name: str
    description: str = ""
    category: str
    visibility: str
    processing_lane: str
    trigger_mode: str
    event_routes: list[BlueprintEventRouteHttpResponse] = Field(default_factory=list)
    connection_slots: list[ConnectionSlotHttpResponse] = Field(default_factory=list)
    supports_mapping_spec: bool = False
    mapping_target_slot_key: str | None = None
    supports_filter_condition: bool = True
    config_fields: list[BlueprintConfigFieldHttpResponse] = Field(default_factory=list)
    steps: list[BlueprintStepHttpResponse] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    version: int = 1


class TenantHubEntityFieldHttpResponse(BaseModel):
    """HTTP response DTO describing a schema field on a subscribed Hub Entity."""

    name: str
    data_type: str = "string"
    nullable: bool = True
    description: str | None = None


class TenantHubEntityHttpResponse(BaseModel):
    """HTTP response DTO describing a tenant's subscribed Hub Entity or Replica stream."""

    entity_id: str
    connection_id: str
    connection_name: str
    app_id: str
    stream_name: str
    canonical_entity_type: str | None = None
    is_canonical: bool = False
    event_type: str
    is_enabled: bool = True
    fields: list[TenantHubEntityFieldHttpResponse] = Field(default_factory=list)


class RegisterStitchHttpRequest(BaseModel):
    """HTTP request DTO to create a tenant Stitch activation from a PUBLIC Blueprint."""

    model_config = ConfigDict(extra="forbid")

    blueprint_id: str = Field(..., min_length=1)
    name: str = Field(default="", max_length=255)
    description: str = Field(default="")
    bindings: dict[str, list[str]] = Field(default_factory=dict)
    source_connection_entity_id: str | None = None
    mapping_spec_id: str | None = None
    condition: JsonDict | None = None
    config: JsonDict = Field(default_factory=dict)
    status: StitchStatus = StitchStatus.ACTIVE


class UpdateStitchHttpRequest(BaseModel):
    """HTTP request DTO to update mutable properties of an existing Stitch in place."""

    model_config = ConfigDict(extra="forbid")

    blueprint_id: str | None = None
    name: str | None = Field(default=None, max_length=255)
    description: str | None = None
    bindings: dict[str, list[str]] | None = None
    source_connection_entity_id: str | None = None
    mapping_spec_id: str | None = None
    condition: JsonDict | None = None
    config: JsonDict | None = None
    status: StitchStatus | None = None


class StitchHttpResponse(BaseModel):
    """HTTP response DTO representing a tenant Stitch activation."""

    id: str
    tenant_id: str
    blueprint_id: str
    blueprint_version: int = 1
    canonical_event_type: str
    status: StitchStatus
    is_active: bool
    name: str = ""
    description: str = ""
    bindings: dict[str, list[str]] = Field(default_factory=dict)
    source_connection_entity_id: str | None = None
    source_canonical_type: str | None = None
    mapping_spec_id: str | None = None
    condition: JsonDict | None = None
    config: JsonDict = Field(default_factory=dict)
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""


class TriggerStitchEventHttpRequest(BaseModel):
    """HTTP request DTO to dispatch a diagnostic event to a specific Stitch or event type."""

    model_config = ConfigDict(extra="forbid")

    stitch_id: str | None = None
    canonical_event_type: str | None = None
    payload: JsonDict
    event_id: str | None = None
    trace_id: str | None = None
    correlation_id: str | None = None


class TriggerStitchEventHttpResponse(BaseModel):
    """HTTP response DTO returned after dispatching an event to Stitches."""

    started_run_ids: list[str] = Field(default_factory=list)
    deduplicated_run_ids: list[str] = Field(default_factory=list)
    signalled_step_ids: list[str] = Field(default_factory=list)


class StitchStepRunHttpResponse(BaseModel):
    """HTTP response DTO representing a StepRun inside a Stitch WorkflowRun."""

    step_run_id: str
    node_key: str
    status: str
    retry_count: int
    app_retry_count: int
    internal_retry_count: int
    iteration_count: int
    failure_code: str | None = None
    failure_detail: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class StitchRunHttpResponse(BaseModel):
    """HTTP response DTO representing a durable Stitch WorkflowRun and its steps."""

    run_id: str
    tenant_id: str
    workflow_id: str
    workflow_version: int
    stitch_id: str | None = None
    status: str
    priority: str
    concurrency_key: str | None = None
    idempotency_key: str
    trace_id: str
    correlation_id: str | None = None
    failure_code: str | None = None
    failure_detail: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    steps: list[StitchStepRunHttpResponse] = Field(default_factory=list)


__all__ = [
    "BlueprintConfigFieldHttpResponse",
    "BlueprintEventRouteHttpResponse",
    "BlueprintHttpResponse",
    "BlueprintStepHttpResponse",
    "ConnectionSlotHttpResponse",
    "RegisterStitchHttpRequest",
    "StitchHttpResponse",
    "StitchRunHttpResponse",
    "StitchStepRunHttpResponse",
    "TenantHubEntityFieldHttpResponse",
    "TenantHubEntityHttpResponse",
    "TriggerStitchEventHttpRequest",
    "TriggerStitchEventHttpResponse",
    "UpdateStitchHttpRequest",
]
