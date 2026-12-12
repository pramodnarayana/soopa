"""Summary and query response DTOs for Blueprint and Stitch use cases."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from orchestration.domain.run import StepRun, WorkflowRun
from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.stitch.blueprint import (
    BlueprintConfigFieldSpec,
    BlueprintEventRoute,
    BlueprintManifest,
    BlueprintStepSpec,
    ConnectionSlotSpec,
)
from ip.engine.domain.stitch.stitch import Stitch


@dataclass(frozen=True)
class BlueprintEventRouteSummaryDTO:
    """Pure boundary DTO describing one event route owned by a Blueprint."""

    canonical_event_type: str
    target_handler_id: str
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""


@dataclass(frozen=True)
class ConnectionSlotSummaryDTO:
    """Pure boundary DTO describing a Blueprint connection slot."""

    key: str
    label: str
    description: str
    role: str
    cardinality: str
    required: bool
    allowed_app_ids: tuple[str, ...] = ()
    allowed_categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlueprintConfigFieldSummaryDTO:
    """Pure boundary DTO describing a typed Blueprint configuration field."""

    key: str
    label: str
    field_type: str
    description: str
    required: bool
    default: JsonValue = None
    enum_values: tuple[str, ...] = ()
    min_value: int | None = None
    max_value: int | None = None


@dataclass(frozen=True)
class BlueprintStepSummaryDTO:
    """Pure boundary DTO describing a logical execution step in a Blueprint."""

    step_id: str
    label: str
    handler_id: str
    description: str = ""


@dataclass(frozen=True)
class BlueprintSummaryDTO:
    """Pure boundary DTO representing a PUBLIC Workflow Blueprint manifest."""

    id: str
    name: str
    description: str
    category: str
    visibility: str
    processing_lane: str
    trigger_mode: str
    event_routes: tuple[BlueprintEventRouteSummaryDTO, ...]
    connection_slots: tuple[ConnectionSlotSummaryDTO, ...]
    supports_mapping_spec: bool
    mapping_target_slot_key: str | None
    supports_filter_condition: bool
    config_fields: tuple[BlueprintConfigFieldSummaryDTO, ...]
    steps: tuple[BlueprintStepSummaryDTO, ...]
    tags: tuple[str, ...]
    version: int


@dataclass(frozen=True)
class StitchSummaryDTO:
    """Pure boundary DTO representing a tenant Stitch activation."""

    id: str
    tenant_id: str
    blueprint_id: str
    blueprint_version: int
    canonical_event_type: str
    status: str
    is_active: bool
    name: str = ""
    description: str = ""
    bindings: dict[str, tuple[str, ...]] = field(default_factory=dict)
    source_connection_entity_id: str | None = None
    source_canonical_type: str | None = None
    mapping_spec_id: str | None = None
    condition: JsonDict | None = None
    config: JsonDict = field(default_factory=dict)
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""


@dataclass(frozen=True)
class StitchStepRunSummaryDTO:
    """Pure boundary DTO representing a StepRun inside a WorkflowRun."""

    step_run_id: str
    node_key: str
    status: str
    retry_count: int
    app_retry_count: int
    internal_retry_count: int
    iteration_count: int
    failure_code: str | None
    failure_detail: str | None
    created_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class StitchRunSummaryDTO:
    """Pure boundary DTO representing a durable Stitch WorkflowRun and its steps."""

    run_id: str
    tenant_id: str
    workflow_id: str
    workflow_version: int
    status: str
    priority: str
    concurrency_key: str | None
    idempotency_key: str
    trace_id: str
    correlation_id: str | None
    failure_code: str | None
    failure_detail: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    steps: tuple[StitchStepRunSummaryDTO, ...]
    stitch_id: str | None = None


def _to_event_route_dto(route: BlueprintEventRoute) -> BlueprintEventRouteSummaryDTO:
    return BlueprintEventRouteSummaryDTO(
        canonical_event_type=route.canonical_event_type,
        target_handler_id=route.target_handler_id,
        idempotency_key_field=route.idempotency_key_field,
        concurrency_key_field=route.concurrency_key_field,
    )


def _to_slot_dto(slot: ConnectionSlotSpec) -> ConnectionSlotSummaryDTO:
    return ConnectionSlotSummaryDTO(
        key=slot.key,
        label=slot.label,
        description=slot.description,
        role=slot.role.value,
        cardinality=slot.cardinality.value,
        required=slot.required,
        allowed_app_ids=slot.allowed_app_ids,
        allowed_categories=slot.allowed_categories,
    )


def _to_config_field_dto(cfg: BlueprintConfigFieldSpec) -> BlueprintConfigFieldSummaryDTO:
    return BlueprintConfigFieldSummaryDTO(
        key=cfg.key,
        label=cfg.label,
        field_type=cfg.field_type.value,
        description=cfg.description,
        required=cfg.required,
        default=cfg.default,
        enum_values=cfg.enum_values,
        min_value=cfg.min_value,
        max_value=cfg.max_value,
    )


def _to_step_spec_dto(step: BlueprintStepSpec) -> BlueprintStepSummaryDTO:
    return BlueprintStepSummaryDTO(
        step_id=step.step_id,
        label=step.label,
        handler_id=step.handler_id,
        description=step.description,
    )


def to_blueprint_dto(manifest: BlueprintManifest) -> BlueprintSummaryDTO:
    return BlueprintSummaryDTO(
        id=manifest.id,
        name=manifest.name,
        description=manifest.description,
        category=manifest.category,
        visibility=manifest.visibility.value,
        processing_lane=manifest.processing_lane.value,
        trigger_mode=manifest.trigger_mode.value,
        event_routes=tuple(_to_event_route_dto(r) for r in manifest.event_routes),
        connection_slots=tuple(_to_slot_dto(s) for s in manifest.connection_slots),
        supports_mapping_spec=manifest.supports_mapping_spec,
        mapping_target_slot_key=manifest.mapping_target_slot_key,
        supports_filter_condition=manifest.supports_filter_condition,
        config_fields=tuple(_to_config_field_dto(c) for c in manifest.config_fields),
        steps=tuple(_to_step_spec_dto(st) for st in manifest.steps),
        tags=manifest.tags,
        version=manifest.version,
    )


def to_stitch_dto(stitch: Stitch) -> StitchSummaryDTO:
    return StitchSummaryDTO(
        id=stitch.id,
        tenant_id=stitch.tenant_id,
        blueprint_id=stitch.blueprint_id,
        blueprint_version=stitch.blueprint_version,
        canonical_event_type=stitch.canonical_event_type,
        status=stitch.status.value,
        is_active=stitch.is_active,
        name=stitch.name,
        description=stitch.description,
        bindings={slot: tuple(ids) for slot, ids in sorted(stitch.bindings.items())},
        source_connection_entity_id=stitch.source_connection_entity_id,
        source_canonical_type=stitch.source_canonical_type,
        mapping_spec_id=stitch.mapping_spec_id,
        condition=stitch.condition.to_dict() if stitch.condition is not None else None,
        config=dict(stitch.config),
        idempotency_key_field=stitch.idempotency_key_field,
        concurrency_key_field=stitch.concurrency_key_field,
    )


def to_step_dto(step: StepRun) -> StitchStepRunSummaryDTO:
    return StitchStepRunSummaryDTO(
        step_run_id=step.id,
        node_key=step.node_key,
        status=step.status.value,
        retry_count=step.retry_count,
        app_retry_count=step.app_retry_count,
        internal_retry_count=step.internal_retry_count,
        iteration_count=step.iteration_count,
        failure_code=step.failure_code,
        failure_detail=step.failure_detail,
        created_at=step.created_at,
        finished_at=step.finished_at,
    )


def to_run_dto(run: WorkflowRun) -> StitchRunSummaryDTO:
    steps = tuple(to_step_dto(s) for s in run.steps.values())
    return StitchRunSummaryDTO(
        run_id=run.id,
        tenant_id=run.tenant_id,
        workflow_id=run.workflow_id,
        workflow_version=run.workflow_version,
        status=run.status.value,
        priority=run.priority.name,
        concurrency_key=run.concurrency_key,
        idempotency_key=run.idempotency_key,
        trace_id=run.trace_id,
        correlation_id=run.correlation_id,
        failure_code=run.failure_code,
        failure_detail=run.failure_detail,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        steps=steps,
        stitch_id=run.trigger_id,
    )


__all__ = [
    "BlueprintConfigFieldSummaryDTO",
    "BlueprintEventRouteSummaryDTO",
    "BlueprintStepSummaryDTO",
    "BlueprintSummaryDTO",
    "ConnectionSlotSummaryDTO",
    "StitchRunSummaryDTO",
    "StitchStepRunSummaryDTO",
    "StitchSummaryDTO",
    "to_blueprint_dto",
    "to_run_dto",
    "to_step_dto",
    "to_stitch_dto",
]
