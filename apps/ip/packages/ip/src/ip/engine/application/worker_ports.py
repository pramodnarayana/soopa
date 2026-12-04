"""Application-layer worker execution ports for IP Orchestrator and Delivery workers.

Defines the abstract `Protocol` interfaces connecting inbound worker route registries
and outbound sharded adapters to IP Application Use Cases without coupling adapters
to one another.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from orchestration.domain.exceptions import Result as WorkflowResult
from orchestration.domain.exceptions import WorkflowError

from ip.engine.application.use_cases.delivery.deliver_outbound_record_use_case import (
    DeliverOutboundRecordCommand,
    DeliverOutboundRecordResponse,
)
from ip.engine.application.use_cases.ingestion.fetch_record_use_case import (
    FetchRecordCommand,
    FetchRecordResultDTO,
)
from ip.engine.application.use_cases.ingestion.run_sync_use_case import (
    RunSyncCommand,
    RunSyncResultDTO,
)
from ip.engine.application.use_cases.intervals.process_interval_batch_use_case import (
    ProcessIntervalBatchCommand,
    ProcessIntervalBatchResponse,
)
from ip.engine.application.use_cases.normalization.backfill_stream_normalization_use_case import (
    BackfillStreamNormalizationCommand,
    BackfillStreamNormalizationResultDTO,
)
from ip.engine.application.use_cases.normalization.normalize_replica_record_use_case import (
    NormalizeReplicaRecordCommand,
    NormalizeReplicaRecordResultDTO,
)
from ip.engine.application.use_cases.normalization.process_inbound_range_use_case import (
    ProcessInboundRangeCommand,
    ProcessInboundRangeResultDTO,
)
from ip.engine.application.use_cases.stitch.dispatch_canonical_event_to_stitches_use_case import (
    DispatchCanonicalEventResultDTO,
    DispatchCanonicalEventToStitchesCommand,
)
from ip.engine.domain.exceptions import IpError, Result
from ip.engine.ports.inbound.worker_ports import IpStreamDefinitionResolver


@dataclass(frozen=True, kw_only=True)
class ExecuteStitchWorkerTickCommand:
    """Command to claim and execute up to `free_slots` ready Stitch job handler steps."""

    worker_id: str
    queue_name: str = "default"
    free_slots: int = 10
    lease_ttl: timedelta = timedelta(seconds=30)
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, kw_only=True)
class StitchWorkerTickResultDTO:
    """Summary of steps completed, waiting, requeued, reaped, failed/retried, parked, and woken timers."""

    completed_step_ids: tuple[str, ...]
    failed_or_retried_step_ids: tuple[str, ...]
    parked_step_ids: tuple[str, ...]
    woken_timer_step_ids: tuple[str, ...]
    waiting_step_ids: tuple[str, ...] = ()
    requeued_step_ids: tuple[str, ...] = ()
    reaped_step_ids: tuple[str, ...] = ()


class IpProcessInboundRangeExecutorPort(Protocol):
    """Port for executing fused Layer-2 replication + Layer-3 normalization for an L1 range."""

    async def execute(
        self, command: ProcessInboundRangeCommand
    ) -> Result[ProcessInboundRangeResultDTO, IpError]: ...


class IpNormalizeReplicaExecutorPort(Protocol):
    """Port for executing Layer-3 replica normalization."""

    async def execute(
        self, command: NormalizeReplicaRecordCommand
    ) -> Result[NormalizeReplicaRecordResultDTO, IpError]: ...


class IpBackfillStreamNormalizationExecutorPort(Protocol):
    """Port for executing Layer-3 chunked stream normalization backfill."""

    async def execute(
        self, command: BackfillStreamNormalizationCommand
    ) -> Result[BackfillStreamNormalizationResultDTO, IpError]: ...


class IpStitchCanonicalDispatcherPort(Protocol):
    """Port for routing Layer-3 canonical events to Layer-4 Stitch runs and waiting steps."""

    async def execute(
        self, command: DispatchCanonicalEventToStitchesCommand
    ) -> WorkflowResult[DispatchCanonicalEventResultDTO, WorkflowError]: ...


class IpStitchWorkerTickExecutorPort(Protocol):
    """Port for executing a Layer-4 Stitch worker tick."""

    async def execute(
        self, command: ExecuteStitchWorkerTickCommand
    ) -> WorkflowResult[StitchWorkerTickResultDTO, WorkflowError]: ...


class IpOutboundDeliveryExecutorPort(Protocol):
    """Port for executing Layer-5 outbound deliveries."""

    async def execute(
        self, command: DeliverOutboundRecordCommand
    ) -> Result[DeliverOutboundRecordResponse, IpError]: ...


class IpFetchRecordExecutorPort(Protocol):
    """Port for executing Layer-1 Fetch-on-Notify pulls."""

    async def execute(self, command: FetchRecordCommand) -> FetchRecordResultDTO: ...


class IpRunSyncExecutorPort(Protocol):
    """Port for executing Layer-1 checkpointed pull syncs."""

    async def execute(self, command: RunSyncCommand) -> RunSyncResultDTO: ...


class IpProcessIntervalBatchExecutorPort(Protocol):
    """Port for executing vectorized interval batch normalization and L4 rollup commit."""

    async def execute(
        self, command: ProcessIntervalBatchCommand
    ) -> Result[ProcessIntervalBatchResponse, IpError]: ...


@dataclass(frozen=True, kw_only=True)
class WakeGemWaitersCommand:
    """Command waking parked `WaitForGem` Stitch steps when a GEM crosswalk is resolved."""

    tenant_id: str
    gem_id: str
    entity_domain: str
    source_connection_id: str
    source_entity_id: str
    dest_connection_id: str
    dest_entity_id: str
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, kw_only=True)
class WakeGemWaitersResultDTO:
    """Summary of parked Stitch steps woken for a resolved GEM crosswalk key."""

    wait_key: str
    woken_step_ids: tuple[str, ...]


class IpGemWakeupExecutorPort(Protocol):
    """Port waking parked `WaitForGem` Stitch steps under a per-key advisory lock."""

    async def wake_waiters(
        self, command: WakeGemWaitersCommand
    ) -> WorkflowResult[WakeGemWaitersResultDTO, WorkflowError]: ...


__all__ = [
    "ExecuteStitchWorkerTickCommand",
    "IpBackfillStreamNormalizationExecutorPort",
    "IpFetchRecordExecutorPort",
    "IpGemWakeupExecutorPort",
    "IpNormalizeReplicaExecutorPort",
    "IpOutboundDeliveryExecutorPort",
    "IpProcessInboundRangeExecutorPort",
    "IpProcessIntervalBatchExecutorPort",
    "IpRunSyncExecutorPort",
    "IpStitchCanonicalDispatcherPort",
    "IpStitchWorkerTickExecutorPort",
    "IpStreamDefinitionResolver",
    "StitchWorkerTickResultDTO",
    "WakeGemWaitersCommand",
    "WakeGemWaitersResultDTO",
]
