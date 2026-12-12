"""Use case bridging L3 Canonical Events to Stitch WorkflowRun triggers (100% local Data Plane)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import structlog
from seedwork.domain.types import JsonDict

from ip.engine.domain.exceptions import IpError, Result
from ip.engine.domain.stitch.routing_decision import (
    StitchRoutingDecision,
    StitchRoutingOutcome,
)
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.handler_ports import BoundConnection, StitchBindingsView
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.stitch_catalog_registry_port import (
    StitchCatalogRegistryPort,
)
from ip.engine.ports.outbound.stitch_routing_decision_repository_port import (
    StitchRoutingDecisionRepositoryPort,
)
from ip.engine.ports.outbound.workflow_orchestrator_port import (
    StartWorkflowRunCommand,
    WorkflowOrchestratorPort,
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class DispatchCanonicalEventToStitchesCommand:
    """Command emitted when an L3 Canonical Entity event arrives from the Normalization Engine."""

    tenant_id: str
    canonical_event_type: str
    event_id: str
    payload: JsonDict
    trace_id: str
    correlation_id: str | None = None
    target_stitch_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, kw_only=True)
class DispatchCanonicalEventResultDTO:
    """Summary of Stitch runs started and routing decisions recorded for a canonical event."""

    started_run_ids: tuple[str, ...]
    deduplicated_run_ids: tuple[str, ...]
    signalled_step_ids: tuple[str, ...] = ()
    filtered_stitch_ids: tuple[str, ...] = ()
    failed_stitch_ids: tuple[str, ...] = ()


class DispatchCanonicalEventToStitchesUseCase:
    """Routes an incoming L3 Canonical Event to locally replicated active Stitches (zero Control Plane fallback)."""

    def __init__(
        self,
        *,
        stitch_catalog: StitchCatalogRegistryPort,
        orchestrator: WorkflowOrchestratorPort,
        routing_decision_repo: StitchRoutingDecisionRepositoryPort | None = None,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None = None,
    ) -> None:
        self._stitch_catalog = stitch_catalog
        self._orchestrator = orchestrator
        self._routing_decision_repo = routing_decision_repo
        self._runtime_config_registry = runtime_config_registry

    def _build_bindings_view(self, tenant_id: str, stitch: Stitch) -> StitchBindingsView:
        hydrated_bindings: dict[str, tuple[BoundConnection, ...]] = {}
        for slot_key, conn_ids in sorted(stitch.bindings.items()):
            slot_conns: list[BoundConnection] = []
            for conn_id in conn_ids:
                app_id = ""
                if self._runtime_config_registry is not None:
                    conn_meta = self._runtime_config_registry.get_connection(
                        tenant_id=tenant_id,
                        connection_id=conn_id,
                    )
                    if conn_meta is not None:
                        app_id = conn_meta.app_id
                slot_conns.append(BoundConnection(connection_id=conn_id, app_id=app_id))
            if slot_conns:
                hydrated_bindings[slot_key] = tuple(slot_conns)
        return StitchBindingsView(
            stitch_id=stitch.id,
            blueprint_id=stitch.blueprint_id,
            bindings=hydrated_bindings,
            config=dict(stitch.config),
            mapping_spec_id=stitch.mapping_spec_id,
            source_connection_entity_id=stitch.source_connection_entity_id,
            source_canonical_type=stitch.source_canonical_type,
        )

    async def execute(
        self, command: DispatchCanonicalEventToStitchesCommand
    ) -> Result[DispatchCanonicalEventResultDTO, IpError]:
        matched_routes = tuple(
            (stitch, route)
            for stitch, route in self._stitch_catalog.list_stitch_routes_for_event(
                tenant_id=command.tenant_id,
                canonical_event_type=command.canonical_event_type,
            )
            if not command.target_stitch_id or stitch.id == command.target_stitch_id
        )
        started_run_ids: list[str] = []
        deduplicated_run_ids: list[str] = []
        filtered_stitch_ids: list[str] = []
        failed_stitch_ids: list[str] = []

        for stitch, route in matched_routes:
            if not stitch.is_active:
                continue

            eval_res = stitch.evaluate_payload(command.payload)
            if eval_res.is_err:
                mismatch = eval_res.unwrap_err()
                filtered_stitch_ids.append(stitch.id)
                if self._routing_decision_repo is not None:
                    await self._routing_decision_repo.save(
                        StitchRoutingDecision.create(
                            tenant_id=command.tenant_id,
                            trace_id=command.trace_id,
                            correlation_id=command.correlation_id,
                            stitch_id=stitch.id,
                            canonical_event_type=command.canonical_event_type,
                            outcome=StitchRoutingOutcome.FILTERED,
                            reason=mismatch.detail,
                            now=command.now,
                        )
                    )
                logger.info(
                    "stitch_event_filtered_out",
                    tenant_id=command.tenant_id,
                    stitch_id=stitch.id,
                    blueprint_id=stitch.blueprint_id,
                    target_handler_id=route.target_handler_id,
                    canonical_event_type=command.canonical_event_type,
                    reason=mismatch.detail,
                )
                continue

            idempotency_key = stitch.extract_idempotency_key(
                command.payload,
                command.event_id,
                route=route,
            )
            concurrency_key = (
                stitch.extract_concurrency_key(command.payload, route=route)
                or command.correlation_id
            )
            bindings_view = self._build_bindings_view(command.tenant_id, stitch)
            start_res = await self._orchestrator.start_run(
                StartWorkflowRunCommand(
                    tenant_id=command.tenant_id,
                    workflow_id=route.target_handler_id,
                    idempotency_key=idempotency_key,
                    concurrency_key=concurrency_key,
                    input_payload=dict(command.payload),
                    trace_id=command.trace_id,
                    correlation_id=command.correlation_id,
                    stitch_id=stitch.id,
                    target_connection_id=stitch.primary_connection_id(),
                    parent_trace_id=command.parent_trace_id,
                    original_trace_id=command.original_trace_id,
                    replay_count=command.replay_count,
                    context_metadata=bindings_view.to_context_metadata(),
                    deduplicate_if_exists=True,
                    now=command.now,
                )
            )
            if start_res.is_err:
                start_err = start_res.unwrap_err()
                failed_stitch_ids.append(stitch.id)
                if self._routing_decision_repo is not None:
                    await self._routing_decision_repo.save(
                        StitchRoutingDecision.create(
                            tenant_id=command.tenant_id,
                            trace_id=command.trace_id,
                            correlation_id=command.correlation_id,
                            stitch_id=stitch.id,
                            canonical_event_type=command.canonical_event_type,
                            outcome=StitchRoutingOutcome.FAILED,
                            reason=start_err.message,
                            now=command.now,
                        )
                    )
                logger.error(
                    "stitch_dispatch_start_run_failed",
                    tenant_id=command.tenant_id,
                    stitch_id=stitch.id,
                    blueprint_id=stitch.blueprint_id,
                    target_handler_id=route.target_handler_id,
                    error=start_err.message,
                )
                continue
            dto = start_res.unwrap()
            if self._routing_decision_repo is not None:
                await self._routing_decision_repo.save(
                    StitchRoutingDecision.create(
                        tenant_id=command.tenant_id,
                        trace_id=command.trace_id,
                        correlation_id=command.correlation_id,
                        stitch_id=stitch.id,
                        canonical_event_type=command.canonical_event_type,
                        outcome=StitchRoutingOutcome.MATCHED,
                        workflow_run_id=dto.run_id,
                        now=command.now,
                    )
                )
            if dto.was_deduplicated:
                deduplicated_run_ids.append(dto.run_id)
            else:
                started_run_ids.append(dto.run_id)

        logger.info(
            "canonical_event_dispatched_to_stitches",
            tenant_id=command.tenant_id,
            canonical_event_type=command.canonical_event_type,
            started_count=len(started_run_ids),
            deduplicated_count=len(deduplicated_run_ids),
            filtered_count=len(filtered_stitch_ids),
            failed_count=len(failed_stitch_ids),
        )

        return Result.ok(
            DispatchCanonicalEventResultDTO(
                started_run_ids=tuple(started_run_ids),
                deduplicated_run_ids=tuple(deduplicated_run_ids),
                signalled_step_ids=(),
                filtered_stitch_ids=tuple(filtered_stitch_ids),
                failed_stitch_ids=tuple(failed_stitch_ids),
            )
        )


__all__ = [
    "DispatchCanonicalEventResultDTO",
    "DispatchCanonicalEventToStitchesCommand",
    "DispatchCanonicalEventToStitchesUseCase",
]
