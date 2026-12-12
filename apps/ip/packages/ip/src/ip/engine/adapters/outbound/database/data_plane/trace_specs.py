"""Trace specifications and workflow outbox staging helper for IP Data Plane."""

from __future__ import annotations

from datetime import UTC, datetime

from ip.engine.adapters.outbound.database.data_plane.mappers import trace_event_to_domain
from ip.engine.adapters.outbound.database.models.data_plane import (
    BatchManifestModel,
    InboundRecordModel,
    IpDataPlaneOutboxRecord,
    IpTraceEventModel,
    NormalizationLedgerModel,
    NormalizationRejectionModel,
    OutboundRecordModel,
    QuarantineRecordModel,
    ReplicaRecordModel,
    ReplicaRejectionModel,
    SyncRunModel,
)
from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.dispatch.enums import OutboundDispatchStatus
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.intervals.enums import BatchManifestStatus
from ip.engine.domain.normalization.enums import NormalizationOutcome
from ip.engine.domain.replication.enums import SyncRunStatus
from ip.engine.domain.trace import IpTraceStatus, map_outbound_status_to_trace_status
from orchestration.adapters.outbound.database.models import WorkflowRunModel
from orchestration.domain.constants import RunStatus
from outbox.domain.constants import OutboxStatus
from seedwork.domain.types import JsonDict
from seedwork.events import EventProcessingLane
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from sqlalchemy import case
from sqlalchemy.ext.asyncio import AsyncSession
from strace.domain import TraceEvent, TraceStageAttemptRow
from strace.orm import (
    TraceEventSpec,
    TraceStageSpec,
    TraceStageSpecPort,
)


def _ip_trace_event_to_orm(event: TraceEvent) -> IpTraceEventModel:
    return IpTraceEventModel(
        id=event.id,
        tenant_id=event.tenant_id,
        trace_id=event.trace_id,
        correlation_id=event.correlation_id,
        event_type=event.event_type,
        actor=event.actor,
        metadata_=dict(event.metadata) if event.metadata is not None else None,
        created_at=event.created_at,
    )


IP_TRACE_EVENT_SPEC: TraceEventSpec[IpTraceEventModel] = TraceEventSpec(
    model_cls=IpTraceEventModel,
    to_domain_fn=trace_event_to_domain,
    to_orm_fn=_ip_trace_event_to_orm,
)

_HTTP_ERROR_STATUS_MIN = 400

_INBOUND_TRACE_STATUS_COL = case(
    (InboundRecordModel.response_status_code >= _HTTP_ERROR_STATUS_MIN, IpTraceStatus.FAILED.value),
    else_=IpTraceStatus.INGESTED.value,
)

_SYNC_RUN_PENDING_STATUSES: tuple[str, ...] = (
    SyncRunStatus.PENDING.value,
    SyncRunStatus.RUNNING.value,
)
_SYNC_RUN_PROCESSED_STATUSES: tuple[str, ...] = (
    SyncRunStatus.SUCCEEDED.value,
    SyncRunStatus.SKIPPED_ALREADY_ACTIVE.value,
)
_SYNC_RUN_FAILED_STATUSES: tuple[str, ...] = (
    SyncRunStatus.FAILED.value,
    SyncRunStatus.CANCELLED.value,
)

_SYNC_RUN_TRACE_STATUS_COL = case(
    (SyncRunModel.status.in_(_SYNC_RUN_PENDING_STATUSES), IpTraceStatus.PENDING.value),
    (SyncRunModel.status.in_(_SYNC_RUN_PROCESSED_STATUSES), IpTraceStatus.PROCESSED.value),
    (SyncRunModel.status.in_(_SYNC_RUN_FAILED_STATUSES), IpTraceStatus.FAILED.value),
    else_=IpTraceStatus.UNKNOWN.value,
)

_OUTBOUND_TRACE_STATUS_COL = case(
    (
        OutboundRecordModel.status == IpTraceStatus.DEAD_LETTERED.value,
        IpTraceStatus.DEAD_LETTERED.value,
    ),
    (
        OutboundRecordModel.status == OutboundDispatchStatus.FAILED.value,
        IpTraceStatus.FAILED.value,
    ),
    (
        OutboundRecordModel.response_status_code >= _HTTP_ERROR_STATUS_MIN,
        IpTraceStatus.FAILED.value,
    ),
    (
        OutboundRecordModel.status == OutboundDispatchStatus.IN_FLIGHT.value,
        IpTraceStatus.PENDING.value,
    ),
    (
        OutboundRecordModel.status == OutboundDispatchStatus.RATE_LIMITED.value,
        IpTraceStatus.RETRY_SCHEDULED.value,
    ),
    else_=OutboundRecordModel.status,
)


def map_sync_run_status_to_trace_status(status: str) -> IpTraceStatus:
    """Maps a Data Plane SyncRun status token to its corresponding IpTraceStatus."""
    if status in _SYNC_RUN_PENDING_STATUSES:
        return IpTraceStatus.PENDING
    if status in _SYNC_RUN_PROCESSED_STATUSES:
        return IpTraceStatus.PROCESSED
    if status in _SYNC_RUN_FAILED_STATUSES:
        return IpTraceStatus.FAILED
    return IpTraceStatus.UNKNOWN


def _derive_inbound_attempt_status(inb: InboundRecordModel) -> IpTraceStatus:
    if inb.response_status_code is not None and inb.response_status_code >= _HTTP_ERROR_STATUS_MIN:
        return IpTraceStatus.FAILED
    return IpTraceStatus.INGESTED


def _derive_outbound_attempt_status(out: OutboundRecordModel) -> IpTraceStatus:
    mapped = map_outbound_status_to_trace_status(out.status)
    if mapped in {IpTraceStatus.DEAD_LETTERED, IpTraceStatus.FAILED}:
        return mapped
    if out.response_status_code is not None and out.response_status_code >= _HTTP_ERROR_STATUS_MIN:
        return IpTraceStatus.FAILED
    return mapped


_MANIFEST_TRACE_STATUS_COL = case(
    (
        BatchManifestModel.status == BatchManifestStatus.PROCESSING.value,
        IpTraceStatus.PENDING.value,
    ),
    (
        BatchManifestModel.status == BatchManifestStatus.COMPLETED.value,
        IpTraceStatus.PROCESSED.value,
    ),
    (
        BatchManifestModel.status == BatchManifestStatus.FAILED.value,
        IpTraceStatus.FAILED.value,
    ),
    (
        BatchManifestModel.status == BatchManifestStatus.QUARANTINED.value,
        IpTraceStatus.DEAD_LETTERED.value,
    ),
    (
        BatchManifestModel.status == BatchManifestStatus.INGESTED.value,
        IpTraceStatus.INGESTED.value,
    ),
    else_=IpTraceStatus.INGESTED.value,
)


def map_manifest_status_to_trace_status(status: BatchManifestStatus | str) -> IpTraceStatus:
    resolved = status if isinstance(status, BatchManifestStatus) else BatchManifestStatus(status)
    if resolved is BatchManifestStatus.PROCESSING:
        return IpTraceStatus.PENDING
    if resolved is BatchManifestStatus.COMPLETED:
        return IpTraceStatus.PROCESSED
    if resolved is BatchManifestStatus.FAILED:
        return IpTraceStatus.FAILED
    if resolved is BatchManifestStatus.QUARANTINED:
        return IpTraceStatus.DEAD_LETTERED
    return IpTraceStatus.INGESTED


_WF_PENDING_STATUSES: tuple[str, ...] = (
    RunStatus.QUEUED.value,
    RunStatus.RUNNING.value,
    RunStatus.WAITING.value,
)
_WF_FAILED_STATUSES: tuple[str, ...] = (
    RunStatus.FAILED.value,
    RunStatus.CANCELLED.value,
    RunStatus.BLOCKED_VERSION_UNAVAILABLE.value,
)


def map_workflow_status_to_trace_status(status: str) -> IpTraceStatus:
    """Maps a WorkflowRun status token to its corresponding IpTraceStatus."""
    if status in _WF_PENDING_STATUSES:
        return IpTraceStatus.PENDING
    if status == RunStatus.SUCCEEDED.value:
        return IpTraceStatus.PROCESSED
    if status in _WF_FAILED_STATUSES:
        return IpTraceStatus.FAILED
    return IpTraceStatus.UNKNOWN


def build_workflow_trace_stage_spec(
    workflow_run_model_cls: type[WorkflowRunModel],
) -> TraceStageSpecPort:
    """Builds a declarative TraceStageSpecPort for durable workflow runs."""
    status_col = case(
        (
            workflow_run_model_cls.status.in_(_WF_PENDING_STATUSES),
            IpTraceStatus.PENDING.value,
        ),
        (workflow_run_model_cls.status == RunStatus.SUCCEEDED.value, IpTraceStatus.PROCESSED.value),
        (
            workflow_run_model_cls.status.in_(_WF_FAILED_STATUSES),
            IpTraceStatus.FAILED.value,
        ),
        else_=IpTraceStatus.UNKNOWN.value,
    )
    return TraceStageSpec(
        model_cls=workflow_run_model_cls,
        tenant_id_col=workflow_run_model_cls.tenant_id,
        trace_id_col=workflow_run_model_cls.trace_id,
        original_trace_id_col=workflow_run_model_cls.original_trace_id,
        replay_count_col=workflow_run_model_cls.replay_count,
        timestamp_col=workflow_run_model_cls.created_at,
        status_col=status_col,
        correlation_cols=(workflow_run_model_cls.correlation_id,),
        to_attempt_row=lambda wf: TraceStageAttemptRow(
            trace_id=wf.trace_id,
            correlation_id=wf.correlation_id,
            status=map_workflow_status_to_trace_status(wf.status),
            primary_layer=PipelineStage.HYDRATE,
            created_at=wf.created_at,
            replay_count=wf.replay_count,
            parent_trace_id=wf.parent_trace_id,
            original_trace_id=wf.original_trace_id,
        ),
    )


SYNC_RUN_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=SyncRunModel,
    tenant_id_col=SyncRunModel.tenant_id,
    trace_id_col=SyncRunModel.trace_id,
    timestamp_col=SyncRunModel.created_at,
    status_col=_SYNC_RUN_TRACE_STATUS_COL,
    correlation_cols=(SyncRunModel.correlation_id,),
    to_attempt_row=lambda run: TraceStageAttemptRow(
        trace_id=run.trace_id,
        correlation_id=run.correlation_id,
        status=map_sync_run_status_to_trace_status(run.status),
        primary_layer=PipelineStage.INGEST,
        created_at=run.created_at,
        replay_count=0,
        parent_trace_id=None,
        original_trace_id=run.trace_id,
    ),
)

INBOUND_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=InboundRecordModel,
    tenant_id_col=InboundRecordModel.tenant_id,
    trace_id_col=InboundRecordModel.trace_id,
    original_trace_id_col=InboundRecordModel.original_trace_id,
    replay_count_col=InboundRecordModel.replay_count,
    timestamp_col=InboundRecordModel.received_at,
    status_col=_INBOUND_TRACE_STATUS_COL,
    correlation_cols=(InboundRecordModel.correlation_id,),
    to_attempt_row=lambda inb: TraceStageAttemptRow(
        trace_id=inb.trace_id,
        correlation_id=inb.correlation_id,
        status=_derive_inbound_attempt_status(inb),
        primary_layer=PipelineStage.INGEST,
        created_at=inb.received_at,
        replay_count=inb.replay_count,
        parent_trace_id=inb.parent_trace_id,
        original_trace_id=inb.original_trace_id,
    ),
)

REPLICA_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=ReplicaRecordModel,
    tenant_id_col=ReplicaRecordModel.tenant_id,
    trace_id_col=ReplicaRecordModel.trace_id,
    original_trace_id_col=ReplicaRecordModel.original_trace_id,
    replay_count_col=ReplicaRecordModel.replay_count,
    timestamp_col=ReplicaRecordModel.updated_at,
    static_status=IpTraceStatus.REPLICATED,
    correlation_cols=(ReplicaRecordModel.correlation_id,),
    to_attempt_row=lambda rep: TraceStageAttemptRow(
        trace_id=rep.trace_id,
        correlation_id=rep.correlation_id,
        status=IpTraceStatus.REPLICATED,
        primary_layer=PipelineStage.REPLICA,
        created_at=rep.updated_at,
        replay_count=rep.replay_count,
        parent_trace_id=rep.parent_trace_id,
        original_trace_id=rep.original_trace_id,
    ),
)

REPLICA_REJECTION_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=ReplicaRejectionModel,
    tenant_id_col=ReplicaRejectionModel.tenant_id,
    trace_id_col=ReplicaRejectionModel.trace_id,
    original_trace_id_col=ReplicaRejectionModel.original_trace_id,
    replay_count_col=ReplicaRejectionModel.replay_count,
    timestamp_col=ReplicaRejectionModel.created_at,
    static_status=IpTraceStatus.REJECTED,
    correlation_cols=(ReplicaRejectionModel.correlation_id,),
    to_attempt_row=lambda rej: TraceStageAttemptRow(
        trace_id=rej.trace_id,
        correlation_id=rej.correlation_id,
        status=IpTraceStatus.REJECTED,
        primary_layer=PipelineStage.REPLICA,
        created_at=rej.created_at,
        replay_count=rej.replay_count,
        parent_trace_id=rej.parent_trace_id,
        original_trace_id=rej.original_trace_id,
    ),
)

NORMALIZATION_LEDGER_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=NormalizationLedgerModel,
    tenant_id_col=NormalizationLedgerModel.tenant_id,
    trace_id_col=NormalizationLedgerModel.trace_id,
    timestamp_col=NormalizationLedgerModel.created_at,
    static_status=IpTraceStatus.NORMALIZED,
    correlation_cols=(NormalizationLedgerModel.correlation_id,),
    extra_where=(NormalizationLedgerModel.outcome == NormalizationOutcome.NORMALIZED.value,),
    to_attempt_row=lambda entry: TraceStageAttemptRow(
        trace_id=entry.trace_id,
        correlation_id=entry.correlation_id,
        status=IpTraceStatus.NORMALIZED,
        primary_layer=PipelineStage.NORMALIZE,
        created_at=entry.created_at,
        replay_count=0,
        parent_trace_id=None,
        original_trace_id=None,
    ),
)

NORMALIZATION_REJECTION_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=NormalizationRejectionModel,
    tenant_id_col=NormalizationRejectionModel.tenant_id,
    trace_id_col=NormalizationRejectionModel.trace_id,
    timestamp_col=NormalizationRejectionModel.created_at,
    static_status=IpTraceStatus.REJECTED,
    correlation_cols=(NormalizationRejectionModel.correlation_id,),
    to_attempt_row=lambda rej: TraceStageAttemptRow(
        trace_id=rej.trace_id,
        correlation_id=rej.correlation_id,
        status=IpTraceStatus.REJECTED,
        primary_layer=PipelineStage.NORMALIZE,
        created_at=rej.created_at,
        replay_count=0,
        parent_trace_id=None,
        original_trace_id=None,
    ),
)

BATCH_MANIFEST_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=BatchManifestModel,
    tenant_id_col=BatchManifestModel.tenant_id,
    trace_id_col=BatchManifestModel.trace_id,
    original_trace_id_col=BatchManifestModel.original_trace_id,
    replay_count_col=BatchManifestModel.replay_count,
    timestamp_col=BatchManifestModel.created_at,
    status_col=_MANIFEST_TRACE_STATUS_COL,
    correlation_cols=(BatchManifestModel.correlation_id,),
    to_attempt_row=lambda bch: TraceStageAttemptRow(
        trace_id=bch.trace_id,
        correlation_id=bch.correlation_id,
        status=map_manifest_status_to_trace_status(bch.status),
        primary_layer=PipelineStage.NORMALIZE,
        created_at=bch.created_at,
        replay_count=bch.replay_count,
        parent_trace_id=bch.parent_trace_id,
        original_trace_id=bch.original_trace_id,
    ),
)

OUTBOUND_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=OutboundRecordModel,
    tenant_id_col=OutboundRecordModel.tenant_id,
    trace_id_col=OutboundRecordModel.trace_id,
    original_trace_id_col=OutboundRecordModel.original_trace_id,
    replay_count_col=OutboundRecordModel.replay_count,
    timestamp_col=OutboundRecordModel.sent_at,
    status_col=_OUTBOUND_TRACE_STATUS_COL,
    correlation_cols=(OutboundRecordModel.correlation_id,),
    to_attempt_row=lambda out: TraceStageAttemptRow(
        trace_id=out.trace_id,
        correlation_id=out.correlation_id,
        status=_derive_outbound_attempt_status(out),
        primary_layer=PipelineStage.DELIVER,
        created_at=out.sent_at,
        replay_count=out.replay_count,
        parent_trace_id=out.parent_trace_id,
        original_trace_id=out.original_trace_id,
    ),
)

QUARANTINE_TRACE_STAGE_SPEC: TraceStageSpecPort = TraceStageSpec(
    model_cls=QuarantineRecordModel,
    tenant_id_col=QuarantineRecordModel.tenant_id,
    trace_id_col=QuarantineRecordModel.trace_id,
    timestamp_col=QuarantineRecordModel.quarantined_at,
    static_status=IpTraceStatus.DEAD_LETTERED,
    correlation_cols=(QuarantineRecordModel.correlation_id,),
    to_attempt_row=lambda q: TraceStageAttemptRow(
        trace_id=q.trace_id,
        correlation_id=q.correlation_id,
        status=IpTraceStatus.DEAD_LETTERED,
        primary_layer=PipelineStage.DELIVER,
        created_at=q.quarantined_at,
        replay_count=0,
        parent_trace_id=None,
        original_trace_id=None,
    ),
)

IP_TRACE_STAGE_SPECS: tuple[TraceStageSpecPort, ...] = (
    SYNC_RUN_TRACE_STAGE_SPEC,
    INBOUND_TRACE_STAGE_SPEC,
    REPLICA_TRACE_STAGE_SPEC,
    REPLICA_REJECTION_TRACE_STAGE_SPEC,
    NORMALIZATION_LEDGER_TRACE_STAGE_SPEC,
    NORMALIZATION_REJECTION_TRACE_STAGE_SPEC,
    BATCH_MANIFEST_TRACE_STAGE_SPEC,
    OUTBOUND_TRACE_STAGE_SPEC,
    QUARANTINE_TRACE_STAGE_SPEC,
)


def build_ip_trace_stage_specs(
    workflow_run_model_cls: type[WorkflowRunModel] | None = None,
) -> tuple[TraceStageSpecPort, ...]:
    """Returns strictly upstream -> downstream stage specs so downstream stages take precedence."""
    if workflow_run_model_cls is None:
        return IP_TRACE_STAGE_SPECS
    return (
        SYNC_RUN_TRACE_STAGE_SPEC,
        INBOUND_TRACE_STAGE_SPEC,
        REPLICA_TRACE_STAGE_SPEC,
        REPLICA_REJECTION_TRACE_STAGE_SPEC,
        NORMALIZATION_LEDGER_TRACE_STAGE_SPEC,
        NORMALIZATION_REJECTION_TRACE_STAGE_SPEC,
        BATCH_MANIFEST_TRACE_STAGE_SPEC,
        build_workflow_trace_stage_spec(workflow_run_model_cls),
        OUTBOUND_TRACE_STAGE_SPEC,
        QUARANTINE_TRACE_STAGE_SPEC,
    )


def stage_workflow_outbox_event(
    session: AsyncSession,
    tenant_id: str,
    event_type: str,
    idempotency_key: str | None,
    payload: JsonDict,
) -> None:
    """Stages a workflow domain event into `public.ip_outbox` within the same shard transaction."""
    now = datetime.now(UTC)
    trace_id_raw = payload.get("trace_id")
    corr_id_raw = payload.get("correlation_id")
    session.add(
        IpDataPlaneOutboxRecord(
            id=generate_id(IpIdPrefix.OUTBOX.value),
            tenant_id=tenant_id,
            idempotency_key=idempotency_key or generate_id(SystemIdPrefix.IDEMPOTENCY.value),
            event_type=event_type,
            trace_id=str(trace_id_raw) if isinstance(trace_id_raw, str) and trace_id_raw else None,
            correlation_id=(
                str(corr_id_raw) if isinstance(corr_id_raw, str) and corr_id_raw else None
            ),
            lane=EventProcessingLane.REALTIME.value,
            payload=dict(payload),
            status=OutboxStatus.PENDING.value,
            attempts=0,
            created_at=now,
            updated_at=now,
        )
    )


__all__ = [
    "BATCH_MANIFEST_TRACE_STAGE_SPEC",
    "INBOUND_TRACE_STAGE_SPEC",
    "IP_TRACE_EVENT_SPEC",
    "IP_TRACE_STAGE_SPECS",
    "NORMALIZATION_LEDGER_TRACE_STAGE_SPEC",
    "NORMALIZATION_REJECTION_TRACE_STAGE_SPEC",
    "OUTBOUND_TRACE_STAGE_SPEC",
    "QUARANTINE_TRACE_STAGE_SPEC",
    "REPLICA_REJECTION_TRACE_STAGE_SPEC",
    "REPLICA_TRACE_STAGE_SPEC",
    "SYNC_RUN_TRACE_STAGE_SPEC",
    "build_ip_trace_stage_specs",
    "build_workflow_trace_stage_spec",
    "map_manifest_status_to_trace_status",
    "map_sync_run_status_to_trace_status",
    "map_workflow_status_to_trace_status",
    "stage_workflow_outbox_event",
]
