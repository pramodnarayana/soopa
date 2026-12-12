"""Inbound EventEnvelope Route Registry for `ip-orchestrator-worker` (Layers 2, 3, and 4)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping
from decimal import Decimal

import structlog
from ip.engine.adapters.inbound.workers.ip_disposition import (
    IpWorkerResultDispositionHandler,
)
from ip.engine.adapters.inbound.workers.ip_payload_dtos import (
    IpCanonicalRecordChunkPayloadDTO,
    IpFeederOutageDetectedPayloadDTO,
    IpGemMappingResolvedPayloadDTO,
    IpGenerationCompletedPayloadDTO,
    IpInboundRecordChunkPayloadDTO,
    IpIntervalBatchIngestedPayloadDTO,
    IpIntervalBatchProcessedPayloadDTO,
    IpNormalizedRecordChunkPayloadDTO,
    IpReplicaRecordChunkPayloadDTO,
    IpStreamBackfillPayloadDTO,
)
from ip.engine.application.use_cases.intervals.process_interval_batch_use_case import (
    ProcessIntervalBatchCommand,
)
from ip.engine.application.use_cases.normalization.backfill_stream_normalization_use_case import (
    BackfillStreamNormalizationCommand,
)
from ip.engine.application.use_cases.normalization.normalize_replica_record_use_case import (
    NormalizeReplicaRecordCommand,
    NormalizeReplicaRecordResultDTO,
)
from ip.engine.application.use_cases.normalization.process_inbound_range_use_case import (
    CanonicalChangeItemDTO,
    ProcessInboundRangeCommand,
)
from ip.engine.application.use_cases.replication.replicate_records_use_case import (
    ReplicateRecordsCommand,
    ReplicateRecordsUseCase,
    ReplicationSummary,
)
from ip.engine.application.use_cases.replication.sweep_stale_replicas_use_case import (
    SweepStaleReplicasCommand,
    SweepStaleReplicasSummary,
    SweepStaleReplicasUseCase,
)
from ip.engine.application.use_cases.stitch.dispatch_canonical_event_to_stitches_use_case import (
    DispatchCanonicalEventResultDTO,
    DispatchCanonicalEventToStitchesCommand,
)
from ip.engine.application.worker_ports import (
    ExecuteStitchWorkerTickCommand,
    IpBackfillStreamNormalizationExecutorPort,
    IpGemWakeupExecutorPort,
    IpNormalizeReplicaExecutorPort,
    IpProcessInboundRangeExecutorPort,
    IpProcessIntervalBatchExecutorPort,
    IpStitchCanonicalDispatcherPort,
    IpStitchWorkerTickExecutorPort,
    IpStreamDefinitionResolver,
    WakeGemWaitersCommand,
)
from ip.engine.domain.constants import DEFAULT_MAX_CAUSATION_DEPTH
from ip.engine.domain.dispatch.enums import FailureDisposition
from ip.engine.domain.enums import IpEventType
from ip.engine.domain.exceptions import IpError, IpErrorCode, Result
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.stream_definition import StreamDefinition
from ip.engine.ports.outbound.record_extractor_port import RecordExtractorRegistry
from ip.engine.ports.outbound.tiered_storage_port import (
    TieredStoragePort,
    TieredStorageResultDTO,
)
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort
from orchestration.domain.constants import WorkflowErrorCode
from orchestration.domain.exceptions import WorkflowError
from pubsub.enums import ConsumerAction
from pubsub.envelope_dispatcher import EventEnvelopeDispatcher
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope

logger = structlog.get_logger(__name__)


def _sanitize_json_dict(raw: Mapping[str, JsonValue | Decimal]) -> JsonDict:
    sanitized: JsonDict = {}
    for k, v in raw.items():
        if isinstance(v, Decimal):
            sanitized[k] = str(v)
        else:
            sanitized[k] = v
    return sanitized


_TERMINAL_WORKFLOW_ERROR_CODES: frozenset[WorkflowErrorCode] = frozenset(
    {
        WorkflowErrorCode.DAG_VALIDATION_FAILED,
        WorkflowErrorCode.STEP_HANDLER_NOT_FOUND,
        WorkflowErrorCode.VERSION_UNAVAILABLE,
        WorkflowErrorCode.CODEC_ERROR,
    }
)


def _workflow_error_to_ip_error(err: WorkflowError) -> IpError:
    disposition = (
        FailureDisposition.FAIL
        if err.code in _TERMINAL_WORKFLOW_ERROR_CODES
        else FailureDisposition.RETRY
    )
    return IpError(
        code=IpErrorCode.INTERNAL_ERROR,
        message=err.message,
        details=dict(err.details),
        disposition=disposition,
    )


class IpOrchestratorRouteRegistry:
    """Wires IP L2, L3, and L4 chunk-pointer event handlers into `EventEnvelopeDispatcher`.

    Enforces:
    - Consumer idempotency via `uow.record_idempotency(tenant_id, idempotency_key)`.
    - Bounded per-chunk concurrency via `asyncio.Semaphore(max_chunk_concurrency)`.
    - First-class error disposition (`Result[T, IpError]` -> `ConsumerAction`).
    """

    def __init__(
        self,
        *,
        dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        normalize_use_case: IpNormalizeReplicaExecutorPort,
        backfill_use_case: IpBackfillStreamNormalizationExecutorPort,
        process_inbound_range_use_case: IpProcessInboundRangeExecutorPort | None = None,
        process_interval_batch_use_case: IpProcessIntervalBatchExecutorPort | None = None,
        extractor_registry: RecordExtractorRegistry | None = None,
        tiered_storage: TieredStoragePort | None = None,
        stitch_dispatcher: IpStitchCanonicalDispatcherPort | None = None,
        stitch_worker_tick: IpStitchWorkerTickExecutorPort | None = None,
        gem_wakeup_executor: IpGemWakeupExecutorPort | None = None,
        wake_stitch_tick: Callable[[], None] | None = None,
        stream_definition_resolver: IpStreamDefinitionResolver | None = None,
        max_chunk_concurrency: int = 20,
        max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH,
        worker_id: str = "ip-orchestrator-worker",
    ) -> None:
        self._dp_uow_provider = dp_uow_provider
        self._normalize_use_case = normalize_use_case
        self._backfill_use_case = backfill_use_case
        self._process_inbound_range_use_case = process_inbound_range_use_case
        self._process_interval_batch_use_case = process_interval_batch_use_case
        self._extractor_registry = extractor_registry or RecordExtractorRegistry()
        self._tiered_storage = tiered_storage
        self._stitch_dispatcher = stitch_dispatcher
        self._stitch_worker_tick = stitch_worker_tick
        self._gem_wakeup_executor = gem_wakeup_executor
        self._wake_stitch_tick = wake_stitch_tick
        self._stream_definition_resolver = stream_definition_resolver
        self._max_chunk_concurrency = max(1, max_chunk_concurrency)
        self._max_causation_depth = max(1, max_causation_depth)
        self._worker_id = worker_id

    def register_routes(self, dispatcher: EventEnvelopeDispatcher) -> None:
        """Subscribes all IP Layer 2, Layer 3, and Layer 4 handlers on `dispatcher`."""
        dispatcher.subscribe(
            IpEventType.INBOUND_RECORD_CREATED.value,
            self.handle_inbound_record_created,
        )
        dispatcher.subscribe(
            IpEventType.REPLICA_RECORD_CHANGED.value,
            self.handle_replica_record_changed,
        )
        dispatcher.subscribe(
            IpEventType.CANONICAL_RECORD_CHANGED.value,
            self.handle_canonical_record_changed,
        )
        dispatcher.subscribe(
            IpEventType.NORMALIZED_RECORD_CREATED.value,
            self.handle_normalized_record_created,
        )
        dispatcher.subscribe(
            IpEventType.GENERATION_COMPLETED.value,
            self.handle_generation_completed,
        )
        dispatcher.subscribe(
            IpEventType.INTERVAL_BATCH_INGESTED.value,
            self.handle_interval_batch_ingested,
        )
        dispatcher.subscribe(
            IpEventType.INTERVAL_BATCH_PROCESSED.value,
            self.handle_interval_batch_processed,
        )
        dispatcher.subscribe(
            IpEventType.FEEDER_OUTAGE_DETECTED.value,
            self.handle_feeder_outage_detected,
        )
        dispatcher.subscribe(
            IpEventType.GEM_MAPPING_RESOLVED.value,
            self.handle_gem_mapping_resolved,
        )
        dispatcher.subscribe(
            IpEventType.STREAM_BACKFILL_REQUESTED.value,
            self.handle_stream_backfill_requested,
        )

    async def _run_with_idempotency(
        self,
        envelope: EventEnvelope,
        tenant_id: str,
        fn: Callable[[str, str], asyncio.Future[ConsumerAction] | object],
    ) -> ConsumerAction:
        shard_res = await self._dp_uow_provider.resolve_shard_info(tenant_id)
        if shard_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, shard_res)
        shard_id, shard_dsn = shard_res.unwrap()

        if envelope.idempotency_key:
            async with self._dp_uow_provider.get_data_plane_uow(
                tenant_id, shard_id, shard_dsn
            ) as idem_uow:
                claimed = await idem_uow.record_idempotency(tenant_id, envelope.idempotency_key)
                if not claimed:
                    logger.info(
                        "ip_orchestrator_duplicate_envelope_skipped",
                        event_id=envelope.id,
                        event_type=envelope.event_type,
                        idempotency_key=envelope.idempotency_key,
                        tenant_id=tenant_id,
                    )
                    return ConsumerAction.ACK
                await idem_uow.commit()

        try:
            action = await self._invoke_chunk_fn(fn, shard_id, shard_dsn)
        except (Exception, asyncio.CancelledError):
            if envelope.idempotency_key:
                async with self._dp_uow_provider.get_data_plane_uow(
                    tenant_id, shard_id, shard_dsn
                ) as release_uow:
                    await release_uow.release_idempotency(tenant_id, envelope.idempotency_key)
                    await release_uow.commit()
                logger.info(
                    "ip_orchestrator_idempotency_released_on_exception",
                    event_id=envelope.id,
                    event_type=envelope.event_type,
                    idempotency_key=envelope.idempotency_key,
                    tenant_id=tenant_id,
                )
            raise

        if action is ConsumerAction.NACK and envelope.idempotency_key:
            async with self._dp_uow_provider.get_data_plane_uow(
                tenant_id, shard_id, shard_dsn
            ) as release_uow:
                await release_uow.release_idempotency(tenant_id, envelope.idempotency_key)
                await release_uow.commit()
            logger.info(
                "ip_orchestrator_idempotency_released_on_nack",
                event_id=envelope.id,
                event_type=envelope.event_type,
                idempotency_key=envelope.idempotency_key,
                tenant_id=tenant_id,
            )
        return action

    @staticmethod
    async def _invoke_chunk_fn(
        fn: Callable[[str, str], object],
        shard_id: str,
        shard_dsn: str,
    ) -> ConsumerAction:
        coro = fn(shard_id, shard_dsn)
        if asyncio.iscoroutine(coro):
            res: ConsumerAction = await coro
            return res
        return ConsumerAction.ACK

    async def handle_inbound_record_created(self, envelope: EventEnvelope) -> ConsumerAction:
        parsed_res = IpInboundRecordChunkPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        return await self._run_with_idempotency(
            envelope,
            dto.tenant_id,
            lambda s_id, s_dsn: self._execute_inbound_record_created_chunk(
                envelope, dto, s_id, s_dsn
            ),
        )

    @staticmethod
    def _is_command_stream(
        stream_name: str,
        stream_def: StreamDefinition | None = None,
    ) -> bool:
        norm = stream_name.strip().lower()
        if norm in ("historical_extract_requests", "extract_requests", "commands"):
            return True
        if norm.endswith(("_requests", "_commands", "_command")):
            return True
        if any(k in norm for k in ("command", "extract_request", "extract_req")):
            return True
        return bool(stream_def is not None and stream_def.stream_type == "COMMAND")

    async def _resolve_inbound_record_payload(
        self,
        record: InboundRecord,
        tenant_id: str,
    ) -> JsonDict:
        payload: JsonDict = dict(record.request_body or {})
        if not record.request_s3_key or self._tiered_storage is None:
            return payload

        storage_dto = TieredStorageResultDTO(
            is_inlined=False,
            raw_payload=None,
            s3_key=record.request_s3_key,
            payload_size_bytes=record.request_size_bytes,
            payload_sha256=record.request_sha256,
        )
        retrieved = await self._tiered_storage.retrieve(storage_dto)
        if retrieved.is_ok and retrieved.value is not None:
            try:
                parsed_payload = json.loads(retrieved.value.decode("utf-8"))
                if isinstance(parsed_payload, dict):
                    return dict(parsed_payload)
            except (json.JSONDecodeError, UnicodeDecodeError):
                logger.error(
                    "ip_orchestrator_command_payload_decode_failed",
                    tenant_id=tenant_id,
                    record_id=record.id,
                    s3_key=record.request_s3_key,
                )
        return payload

    async def _execute_command_inbound_stream(
        self,
        envelope: EventEnvelope,
        dto: IpInboundRecordChunkPayloadDTO,
        shard_id: str,
        shard_dsn: str,
    ) -> ConsumerAction:
        if self._stitch_dispatcher is None:
            logger.info(
                "ip_orchestrator_command_stream_skipped_no_stitch_dispatcher",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                stream_name=dto.stream_name,
            )
            return ConsumerAction.ACK

        async with self._dp_uow_provider.get_data_plane_uow(
            dto.tenant_id, shard_id, shard_dsn
        ) as uow:
            inbound_records = await uow.inbound_records.list_by_range(
                dto.tenant_id,
                batch_id=dto.batch_id,
                range_start=dto.range_start,
                range_end=dto.range_end,
                record_ids=dto.record_ids,
            )

        if not inbound_records:
            logger.error(
                "ip_orchestrator_command_records_not_found",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                stream_name=dto.stream_name,
            )
            return ConsumerAction.ACK

        started_any = False
        for record in inbound_records:
            payload = await self._resolve_inbound_record_payload(record, dto.tenant_id)
            command_payload: JsonDict = dict(payload)
            command_payload.setdefault("source_inbound_record_id", record.id)
            command_payload.setdefault("connection_id", record.connection_id)
            command_payload.setdefault("stream_name", record.stream_name)

            dispatch_cmd = DispatchCanonicalEventToStitchesCommand(
                tenant_id=dto.tenant_id,
                canonical_event_type=f"command.{dto.stream_name}",
                event_id=f"cmd:{record.id}",
                payload=command_payload,
                trace_id=dto.trace_id or record.trace_id,
                correlation_id=dto.correlation_id or record.correlation_id,
            )
            res = await self._stitch_dispatcher.execute(dispatch_cmd)
            if res.is_err:
                logger.error(
                    "ip_orchestrator_command_stitch_dispatch_failed",
                    tenant_id=dto.tenant_id,
                    record_id=record.id,
                    stream_name=dto.stream_name,
                    error=res.unwrap_err().message,
                )
                return ConsumerAction.NACK
            if res.value is not None and (
                res.value.started_run_ids or res.value.signalled_step_ids
            ):
                started_any = True

        if started_any:
            await self._trigger_stitch_tick()

        return ConsumerAction.ACK

    async def _execute_inbound_record_created_chunk(
        self,
        envelope: EventEnvelope,
        dto: IpInboundRecordChunkPayloadDTO,
        shard_id: str,
        shard_dsn: str,
    ) -> ConsumerAction:
        sem = asyncio.Semaphore(self._max_chunk_concurrency)
        stream_def = (
            self._stream_definition_resolver(dto.tenant_id, dto.connection_id, dto.stream_name)
            if self._stream_definition_resolver is not None
            else None
        )

        if self._is_command_stream(dto.stream_name, stream_def):
            return await self._execute_command_inbound_stream(envelope, dto, shard_id, shard_dsn)

        if self._process_inbound_range_use_case is not None:
            range_res = await self._process_inbound_range_use_case.execute(
                ProcessInboundRangeCommand(
                    tenant_id=dto.tenant_id,
                    connection_id=dto.connection_id,
                    stream=dto.stream_name,
                    batch_id=dto.batch_id,
                    range_start=dto.range_start,
                    range_end=dto.range_end,
                    record_ids=dto.record_ids,
                    count=dto.count,
                    generation_id=dto.generation_id,
                    sync_id=dto.sync_run_id or dto.batch_id or dto.range_start,
                    trace_id=dto.trace_id,
                    correlation_id=dto.correlation_id,
                    causation_depth=dto.causation_depth,
                    stream_definition=stream_def,
                )
            )
            if range_res.is_err:
                return IpWorkerResultDispositionHandler.to_consumer_action(envelope, range_res)
            range_dto = range_res.unwrap()
            if not range_dto.canonical_changes or self._stitch_dispatcher is None:
                return ConsumerAction.ACK
            if dto.causation_depth >= self._max_causation_depth:
                logger.info(
                    "ip_orchestrator_stitch_dispatch_suppressed_causation_depth",
                    event_id=envelope.id,
                    tenant_id=dto.tenant_id,
                    causation_depth=dto.causation_depth,
                    max_causation_depth=self._max_causation_depth,
                )
                return ConsumerAction.ACK
            return await self._dispatch_canonical_changes_in_memory(
                envelope=envelope,
                tenant_id=dto.tenant_id,
                causation_depth=dto.causation_depth,
                changes=range_dto.canonical_changes,
                sem=sem,
            )

        if not dto.record_ids:
            logger.error(
                "ip_orchestrator_range_event_without_range_executor_rejected",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                stream_name=dto.stream_name,
                batch_id=dto.batch_id,
                range_start=dto.range_start,
            )
            return ConsumerAction.DLQ

        async def _replicate_one(
            inbound_record_id: str,
        ) -> Result[ReplicationSummary, IpError]:
            async with (
                sem,
                self._dp_uow_provider.get_data_plane_uow(dto.tenant_id, shard_id, shard_dsn) as uow,
            ):
                use_case = ReplicateRecordsUseCase(
                    uow=uow,
                    extractor_registry=self._extractor_registry,
                    tiered_storage=self._tiered_storage,
                )
                return await use_case.execute(
                    ReplicateRecordsCommand(
                        tenant_id=dto.tenant_id,
                        connection_id=dto.connection_id,
                        stream=dto.stream_name,
                        inbound_record_id=inbound_record_id,
                        generation_id=dto.generation_id,
                        sync_id=dto.sync_run_id or inbound_record_id,
                        trace_id=dto.trace_id,
                        correlation_id=dto.correlation_id,
                        stream_definition=stream_def,
                    )
                )

        outcomes = await asyncio.gather(*(_replicate_one(rec_id) for rec_id in dto.record_ids))
        return IpWorkerResultDispositionHandler.to_chunk_consumer_action(envelope, outcomes)

    async def _dispatch_canonical_changes_in_memory(
        self,
        *,
        envelope: EventEnvelope,
        tenant_id: str,
        causation_depth: int,
        changes: tuple[CanonicalChangeItemDTO, ...],
        sem: asyncio.Semaphore,
    ) -> ConsumerAction:
        dispatcher = self._stitch_dispatcher
        if dispatcher is None:
            raise RuntimeError(
                "Stitch dispatcher must be configured for in-memory canonical dispatch."
            )

        async def _dispatch_change(
            change: CanonicalChangeItemDTO,
        ) -> Result[DispatchCanonicalEventResultDTO, IpError]:
            async with sem:
                payload_data = _sanitize_json_dict(change.canonical_payload)
                payload_data.setdefault("source_id", change.source_id)
                payload_data.setdefault("canonical_type", change.canonical_type)
                payload_data.setdefault("action", change.action)
                if change.connection_id:
                    payload_data.setdefault("connection_id", change.connection_id)
                    payload_data.setdefault("source_connection_id", change.connection_id)
                payload_data["causation_depth"] = causation_depth
                res = await dispatcher.execute(
                    DispatchCanonicalEventToStitchesCommand(
                        tenant_id=tenant_id,
                        canonical_event_type=change.canonical_type,
                        event_id=(
                            f"{envelope.id}:{change.canonical_type}:"
                            f"{change.source_id}:{change.replica_version}"
                        ),
                        payload=payload_data,
                        trace_id=change.trace_id or envelope.trace_id or "",
                        correlation_id=change.correlation_id or envelope.correlation_id,
                    )
                )
                if res.is_err:
                    return Result.err(_workflow_error_to_ip_error(res.unwrap_err()))
                return Result.ok(res.unwrap())

        outcomes = await asyncio.gather(*(_dispatch_change(item) for item in changes))
        action = IpWorkerResultDispositionHandler.to_chunk_consumer_action(envelope, outcomes)
        if action is ConsumerAction.ACK:
            has_ready_steps = any(
                r.is_ok
                and r.value is not None
                and (r.value.started_run_ids or r.value.signalled_step_ids)
                for r in outcomes
            )
            if has_ready_steps:
                await self._trigger_stitch_tick()
        return action

    async def handle_replica_record_changed(self, envelope: EventEnvelope) -> ConsumerAction:
        parsed_res = IpReplicaRecordChunkPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        async def _execute_chunk(_shard_id: str, _shard_dsn: str) -> ConsumerAction:
            sem = asyncio.Semaphore(self._max_chunk_concurrency)

            async def _normalize_one(
                replica_record_id: str,
            ) -> Result[NormalizeReplicaRecordResultDTO, IpError]:
                async with sem:
                    return await self._normalize_use_case.execute(
                        NormalizeReplicaRecordCommand(
                            tenant_id=dto.tenant_id,
                            connection_id=dto.connection_id,
                            stream=dto.stream,
                            replica_record_id=replica_record_id,
                            replica_version=dto.version,
                            trace_id=dto.trace_id,
                            correlation_id=dto.correlation_id,
                            parent_trace_id=dto.parent_trace_id,
                            original_trace_id=dto.original_trace_id,
                            replay_count=dto.replay_count,
                        )
                    )

            outcomes = await asyncio.gather(*(_normalize_one(rep_id) for rep_id in dto.record_ids))
            return IpWorkerResultDispositionHandler.to_chunk_consumer_action(envelope, outcomes)

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_chunk)

    async def handle_canonical_record_changed(self, envelope: EventEnvelope) -> ConsumerAction:
        parsed_res = IpCanonicalRecordChunkPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        if self._stitch_dispatcher is None:
            logger.info(
                "ip_orchestrator_canonical_event_skipped_no_stitch_dispatcher",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                canonical_type=dto.canonical_type,
            )
            return ConsumerAction.ACK

        async def _execute_chunk(shard_id: str, shard_dsn: str) -> ConsumerAction:
            sem = asyncio.Semaphore(self._max_chunk_concurrency)
            dispatcher = self._stitch_dispatcher
            if dispatcher is None:
                raise RuntimeError(
                    "Stitch dispatcher must be configured to dispatch canonical chunks."
                )

            async def _dispatch_one(
                source_id: str,
            ) -> Result[DispatchCanonicalEventResultDTO, IpError]:
                async with sem:
                    payload_data = await self._load_canonical_payload_by_source(
                        tenant_id=dto.tenant_id,
                        shard_id=shard_id,
                        shard_dsn=shard_dsn,
                        canonical_type=dto.canonical_type,
                        source_id=source_id,
                        connection_id=dto.connection_id or None,
                        fallback_payload=envelope.payload,
                    )
                    res = await dispatcher.execute(
                        DispatchCanonicalEventToStitchesCommand(
                            tenant_id=dto.tenant_id,
                            canonical_event_type=dto.canonical_type,
                            event_id=f"{envelope.id}:{source_id}",
                            payload=payload_data,
                            trace_id=dto.trace_id,
                            correlation_id=dto.correlation_id,
                        )
                    )
                    if res.is_err:
                        return Result.err(_workflow_error_to_ip_error(res.unwrap_err()))
                    return Result.ok(res.unwrap())

            outcomes = await asyncio.gather(*(_dispatch_one(src_id) for src_id in dto.record_ids))
            action = IpWorkerResultDispositionHandler.to_chunk_consumer_action(envelope, outcomes)
            if action is ConsumerAction.ACK:
                has_ready_steps = any(
                    r.is_ok
                    and r.value is not None
                    and (r.value.started_run_ids or r.value.signalled_step_ids)
                    for r in outcomes
                )
                if has_ready_steps:
                    await self._trigger_stitch_tick()
            return action

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_chunk)

    async def _build_replayed_canonical_payload(
        self,
        *,
        dto: IpNormalizedRecordChunkPayloadDTO,
        shard_id: str,
        shard_dsn: str,
        norm_record_id: str,
        fallback_payload: JsonDict,
    ) -> JsonDict:
        if dto.canonical_data is None:
            return await self._load_canonical_payload_by_record_id(
                tenant_id=dto.tenant_id,
                shard_id=shard_id,
                shard_dsn=shard_dsn,
                record_id=norm_record_id,
                canonical_type=dto.canonical_type,
                source_id=dto.source_id or None,
                connection_id=dto.connection_id or None,
                fallback_payload=fallback_payload,
            )
        payload_data = _sanitize_json_dict(dto.canonical_data)
        if dto.source_id:
            payload_data.setdefault("source_id", dto.source_id)
        payload_data.setdefault("canonical_type", dto.canonical_type)
        if dto.connection_id:
            payload_data.setdefault("connection_id", dto.connection_id)
            payload_data.setdefault("source_connection_id", dto.connection_id)
        return payload_data

    async def handle_normalized_record_created(self, envelope: EventEnvelope) -> ConsumerAction:
        """Handles `ip.normalized_record.created`.

        For normal normalization (`replay_count == 0`), `ip.canonical_record.changed` already
        triggers L4 Stitches, so this event is acknowledged as an audit event.
        When an operator triggers `ReplayStage.RETRY_STITCH` (`replay_count > 0`), this handler
        dispatches the cloned `NormalizedRecord` directly into L4 Stitches.
        """
        parsed_res = IpNormalizedRecordChunkPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        dispatcher = self._stitch_dispatcher
        if dto.replay_count == 0 or dispatcher is None:
            logger.info(
                "ip_orchestrator_normalized_audit_event_acknowledged",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                canonical_type=dto.canonical_type,
                replay_count=dto.replay_count,
            )
            return ConsumerAction.ACK

        async def _execute_chunk(shard_id: str, shard_dsn: str) -> ConsumerAction:
            sem = asyncio.Semaphore(self._max_chunk_concurrency)

            async def _dispatch_replayed_one(
                norm_record_id: str,
            ) -> Result[DispatchCanonicalEventResultDTO, IpError]:
                async with sem:
                    payload_data = await self._build_replayed_canonical_payload(
                        dto=dto,
                        shard_id=shard_id,
                        shard_dsn=shard_dsn,
                        norm_record_id=norm_record_id,
                        fallback_payload=envelope.payload,
                    )
                    res = await dispatcher.execute(
                        DispatchCanonicalEventToStitchesCommand(
                            tenant_id=dto.tenant_id,
                            canonical_event_type=dto.canonical_type,
                            event_id=f"{envelope.id}:{norm_record_id}",
                            payload=payload_data,
                            trace_id=dto.trace_id,
                            correlation_id=dto.correlation_id,
                            parent_trace_id=dto.parent_trace_id,
                            original_trace_id=dto.original_trace_id,
                            replay_count=dto.replay_count,
                        )
                    )
                    if res.is_err:
                        return Result.err(_workflow_error_to_ip_error(res.unwrap_err()))
                    return Result.ok(res.unwrap())

            outcomes = await asyncio.gather(
                *(_dispatch_replayed_one(rec_id) for rec_id in dto.record_ids)
            )
            action = IpWorkerResultDispositionHandler.to_chunk_consumer_action(envelope, outcomes)
            if action is ConsumerAction.ACK:
                await self._trigger_stitch_tick()
            return action

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_chunk)

    async def handle_stream_backfill_requested(self, envelope: EventEnvelope) -> ConsumerAction:
        parsed_res = IpStreamBackfillPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        async def _execute_backfill(_shard_id: str, _shard_dsn: str) -> ConsumerAction:
            res = await self._backfill_use_case.execute(
                BackfillStreamNormalizationCommand(
                    tenant_id=dto.tenant_id,
                    connection_id=dto.connection_id,
                    stream=dto.stream,
                    trace_id=dto.trace_id,
                )
            )
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, res)

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_backfill)

    async def handle_generation_completed(self, envelope: EventEnvelope) -> ConsumerAction:
        parsed_res = IpGenerationCompletedPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        async def _execute_sweep(shard_id: str, shard_dsn: str) -> ConsumerAction:
            async with self._dp_uow_provider.get_data_plane_uow(
                dto.tenant_id, shard_id, shard_dsn
            ) as uow:
                sweeper = SweepStaleReplicasUseCase(uow=uow)
                res: Result[SweepStaleReplicasSummary, IpError] = await sweeper.execute(
                    SweepStaleReplicasCommand(
                        tenant_id=dto.tenant_id,
                        connection_id=dto.connection_id,
                        stream=dto.stream,
                        current_generation=dto.generation_id,
                        trace_id=dto.trace_id,
                    )
                )
                return IpWorkerResultDispositionHandler.to_consumer_action(envelope, res)

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_sweep)

    async def handle_interval_batch_ingested(self, envelope: EventEnvelope) -> ConsumerAction:
        """Handles `ip.interval_batch.ingested` by running vectorized normalization and rollup commit."""
        parsed_res = IpIntervalBatchIngestedPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        if self._process_interval_batch_use_case is None:
            logger.info(
                "ip_orchestrator_interval_batch_skipped_no_processor",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                batch_id=dto.batch_id,
            )
            return ConsumerAction.ACK

        processor = self._process_interval_batch_use_case

        async def _execute_batch(_shard_id: str, _shard_dsn: str) -> ConsumerAction:
            res = await processor.execute(
                ProcessIntervalBatchCommand(
                    tenant_id=dto.tenant_id,
                    batch_id=dto.batch_id,
                )
            )
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, res)

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_batch)

    async def handle_interval_batch_processed(self, envelope: EventEnvelope) -> ConsumerAction:
        """Handles `ip.interval_batch.processed` by dispatching Gear-2 batch events to active Stitches."""
        parsed_res = IpIntervalBatchProcessedPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        if self._stitch_dispatcher is None:
            logger.info(
                "ip_orchestrator_interval_batch_processed_skipped_no_stitch_dispatcher",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                batch_id=dto.batch_id,
            )
            return ConsumerAction.ACK

        dispatcher = self._stitch_dispatcher

        async def _execute_batch_dispatch(_shard_id: str, _shard_dsn: str) -> ConsumerAction:
            payload_data: JsonDict = {
                "batch_id": dto.batch_id,
                "connection_id": dto.connection_id,
                "source_connection_id": dto.connection_id,
                "stream_name": dto.stream_name,
                "raw_ingested_count": dto.raw_ingested_count,
                "duplicates_dropped_count": dto.duplicates_dropped_count,
                "valid_canonical_count": dto.valid_canonical_count,
                "quarantined_held_count": dto.quarantined_held_count,
                "promoted_outage_clusters_count": dto.promoted_outage_clusters_count,
                "l2_replica_uri": dto.l2_replica_uri,
                "l3_canonical_uri": dto.l3_canonical_uri,
                "correlation_id": dto.correlation_id or dto.batch_id,
                "source_id": dto.batch_id,
                "canonical_type": IpEventType.INTERVAL_BATCH_PROCESSED.value,
            }
            res = await dispatcher.execute(
                DispatchCanonicalEventToStitchesCommand(
                    tenant_id=dto.tenant_id,
                    canonical_event_type=IpEventType.INTERVAL_BATCH_PROCESSED.value,
                    event_id=f"{envelope.id}:{dto.batch_id}",
                    payload=payload_data,
                    trace_id=dto.trace_id,
                    correlation_id=dto.correlation_id,
                )
            )
            if res.is_err:
                return IpWorkerResultDispositionHandler.to_consumer_action(
                    envelope,
                    Result.err(_workflow_error_to_ip_error(res.unwrap_err())),
                )
            dispatch_dto = res.unwrap()
            if dispatch_dto.started_run_ids or dispatch_dto.signalled_step_ids:
                await self._trigger_stitch_tick()
            return ConsumerAction.ACK

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_batch_dispatch)

    async def handle_feeder_outage_detected(self, envelope: EventEnvelope) -> ConsumerAction:
        """Handles storm-promoted `ip.feeder_outage.detected` on the P0_CRITICAL real-time bridge lane."""
        parsed_res = IpFeederOutageDetectedPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        if self._stitch_dispatcher is None:
            logger.info(
                "ip_orchestrator_feeder_outage_acknowledged_no_stitch_dispatcher",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                cluster_id=dto.cluster_id,
                feeder_id=dto.feeder_id,
            )
            return ConsumerAction.ACK

        dispatcher = self._stitch_dispatcher

        async def _execute_outage_stitch(_shard_id: str, _shard_dsn: str) -> ConsumerAction:
            payload_data: JsonDict = {
                "cluster_id": dto.cluster_id,
                "connection_id": dto.connection_id,
                "batch_id": dto.batch_id,
                "feeder_id": dto.feeder_id,
                "substation_id": dto.substation_id,
                "outage_meter_count": dto.outage_meter_count,
                "affected_meter_ids": list(dto.affected_meter_ids),
                "outage_start_utc": dto.outage_start_utc,
                "source_id": dto.cluster_id,
                "canonical_type": IpEventType.FEEDER_OUTAGE_DETECTED.value,
            }
            res = await dispatcher.execute(
                DispatchCanonicalEventToStitchesCommand(
                    tenant_id=dto.tenant_id,
                    canonical_event_type=IpEventType.FEEDER_OUTAGE_DETECTED.value,
                    event_id=f"{envelope.id}:{dto.cluster_id}",
                    payload=payload_data,
                    trace_id=dto.trace_id,
                    correlation_id=dto.correlation_id,
                )
            )
            if res.is_err:
                return IpWorkerResultDispositionHandler.to_consumer_action(
                    envelope,
                    Result.err(_workflow_error_to_ip_error(res.unwrap_err())),
                )
            await self._trigger_stitch_tick()
            return ConsumerAction.ACK

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_outage_stitch)

    async def handle_gem_mapping_resolved(self, envelope: EventEnvelope) -> ConsumerAction:
        """Handles `ip.gem.mapping_resolved` by waking parked `WaitForGem` Stitch runs."""
        parsed_res = IpGemMappingResolvedPayloadDTO.from_envelope(envelope)
        if parsed_res.is_err:
            return IpWorkerResultDispositionHandler.to_consumer_action(envelope, parsed_res)
        dto = parsed_res.unwrap()

        if self._gem_wakeup_executor is None:
            logger.info(
                "ip_orchestrator_gem_wakeup_skipped_no_executor",
                event_id=envelope.id,
                tenant_id=dto.tenant_id,
                gem_id=dto.gem_id,
                entity_domain=dto.entity_domain,
            )
            return ConsumerAction.ACK

        wakeup_executor = self._gem_wakeup_executor

        async def _execute_wakeup(_shard_id: str, _shard_dsn: str) -> ConsumerAction:
            res = await wakeup_executor.wake_waiters(
                WakeGemWaitersCommand(
                    tenant_id=dto.tenant_id,
                    gem_id=dto.gem_id,
                    entity_domain=dto.entity_domain,
                    source_connection_id=dto.source_connection_id,
                    source_entity_id=dto.source_entity_id,
                    dest_connection_id=dto.dest_connection_id,
                    dest_entity_id=dto.dest_entity_id,
                )
            )
            if res.is_err:
                return IpWorkerResultDispositionHandler.to_consumer_action(
                    envelope,
                    Result.err(_workflow_error_to_ip_error(res.unwrap_err())),
                )
            woken = res.unwrap()
            if woken.woken_step_ids:
                await self._trigger_stitch_tick()
            return ConsumerAction.ACK

        return await self._run_with_idempotency(envelope, dto.tenant_id, _execute_wakeup)

    async def _load_canonical_payload_by_source(
        self,
        *,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
        canonical_type: str,
        source_id: str,
        connection_id: str | None = None,
        fallback_payload: JsonDict,
    ) -> JsonDict:
        async with self._dp_uow_provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
            records = await uow.normalized_records.list_by_source(
                tenant_id=tenant_id,
                canonical_type=canonical_type,
                source_id=source_id,
                connection_id=connection_id,
            )
            if records:
                latest = records[0]
                merged = _sanitize_json_dict(latest.canonical_data)
                merged.setdefault("source_id", source_id)
                merged.setdefault("canonical_type", canonical_type)
                merged.setdefault("connection_id", latest.connection_id)
                merged.setdefault("source_connection_id", latest.connection_id)
                return merged
            replica_id_raw = fallback_payload.get("replica_id")
            if isinstance(replica_id_raw, str) and replica_id_raw.strip():
                replica = await uow.replica_records.get_by_id(tenant_id, replica_id_raw.strip())
                if replica is not None:
                    merged = _sanitize_json_dict(replica.data)
                    merged.setdefault("source_id", source_id)
                    merged.setdefault("canonical_type", canonical_type)
                    merged.setdefault("connection_id", replica.connection_id)
                    merged.setdefault("source_connection_id", replica.connection_id)
                    return merged
        merged_fallback = dict(fallback_payload)
        merged_fallback.setdefault("source_id", source_id)
        merged_fallback.setdefault("canonical_type", canonical_type)
        if connection_id:
            merged_fallback.setdefault("connection_id", connection_id)
            merged_fallback.setdefault("source_connection_id", connection_id)
        return merged_fallback

    async def _load_canonical_payload_by_record_id(
        self,
        *,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
        record_id: str,
        canonical_type: str | None = None,
        source_id: str | None = None,
        connection_id: str | None = None,
        fallback_payload: JsonDict,
    ) -> JsonDict:
        async with self._dp_uow_provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
            record = await uow.normalized_records.get_by_id(
                record_id=record_id,
                tenant_id=tenant_id,
                canonical_type=canonical_type,
            )
            if record is not None:
                merged = _sanitize_json_dict(record.canonical_data)
                merged.setdefault("source_id", record.source_id)
                merged.setdefault("canonical_type", record.canonical_type)
                merged.setdefault("connection_id", record.connection_id)
                merged.setdefault("source_connection_id", record.connection_id)
                return merged
            if canonical_type and source_id:
                records = await uow.normalized_records.list_by_source(
                    tenant_id=tenant_id,
                    canonical_type=canonical_type,
                    source_id=source_id,
                    connection_id=connection_id,
                )
                if records:
                    latest = records[0]
                    merged = _sanitize_json_dict(latest.canonical_data)
                    merged.setdefault("source_id", latest.source_id)
                    merged.setdefault("canonical_type", latest.canonical_type)
                    merged.setdefault("connection_id", latest.connection_id)
                    merged.setdefault("source_connection_id", latest.connection_id)
                    return merged
            replica = await uow.replica_records.get_by_id(tenant_id, record_id)
            if replica is not None:
                merged = _sanitize_json_dict(replica.data)
                merged.setdefault("source_id", source_id or replica.record_key)
                if canonical_type:
                    merged.setdefault("canonical_type", canonical_type)
                merged.setdefault("connection_id", replica.connection_id)
                merged.setdefault("source_connection_id", replica.connection_id)
                return merged
        return dict(fallback_payload)

    async def _trigger_stitch_tick(self) -> None:
        """Signals the background stitch tick loop without blocking Pub/Sub leases."""
        if self._wake_stitch_tick is not None:
            self._wake_stitch_tick()
            return
        if self._stitch_worker_tick is not None:
            await self._drain_inline_stitch_ticks()

    async def _drain_inline_stitch_ticks(self, max_rounds: int = 10) -> None:
        if self._stitch_worker_tick is None:
            return
        for _ in range(max_rounds):
            tick_res = await self._stitch_worker_tick.execute(
                ExecuteStitchWorkerTickCommand(
                    worker_id=self._worker_id,
                    free_slots=self._max_chunk_concurrency,
                )
            )
            if tick_res.is_err:
                break
            dto = tick_res.unwrap()
            if not dto.completed_step_ids and not dto.failed_or_retried_step_ids:
                break


__all__ = [
    "IpBackfillStreamNormalizationExecutorPort",
    "IpGemWakeupExecutorPort",
    "IpNormalizeReplicaExecutorPort",
    "IpOrchestratorRouteRegistry",
    "IpProcessInboundRangeExecutorPort",
    "IpProcessIntervalBatchExecutorPort",
    "IpStitchCanonicalDispatcherPort",
    "IpStitchWorkerTickExecutorPort",
    "IpStreamDefinitionResolver",
]
