"""Application service implementing the Two-Phase Outbound Intent Ledger for Layer-5 delivery."""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id

from ip.engine.domain.constants import (
    DEFAULT_MAX_CAUSATION_DEPTH,
    MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH,
    RETURN_LEG_STREAM_SUFFIX,
    IpIdPrefix,
)
from ip.engine.domain.dispatch.classifier import (
    OutboundHttpClassification,
    classify_outbound_http_outcome,
)
from ip.engine.domain.dispatch.enums import (
    FailureDisposition,
    OutboundConflictStrategy,
    OutboundDispatchStatus,
    OutboundFailureCategory,
)
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.dispatch.quarantine_record import QuarantineRecord
from ip.engine.domain.dispatch.response_envelope import ResponseEventEnvelope
from ip.engine.domain.exceptions import (
    IpError,
    IpErrorCode,
    Result,
    TenantShardNotFoundError,
)
from ip.engine.domain.replication.enums import IngestionMode
from ip.engine.domain.replication.inbound_record import InboundBatchItemSpec, InboundRecord
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPortErrorCode,
    RetryablePortError,
)
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)

ClockFn = Callable[[], datetime]
ExtraUowWritesFn = Callable[[IpDataPlaneUnitOfWorkPort], Awaitable[None]]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _format_outbound_lock_key(tenant_id: str, connection_id: str, idempotency_key: str) -> str:
    return f"outbound:{tenant_id}:{connection_id}:{idempotency_key}"


def _bound_idempotency_key(raw_key: str | None) -> str:
    """Bounds idempotency keys to DB column width while avoiding prefix collisions via SHA-256."""
    if not raw_key:
        return ""
    if len(raw_key) <= MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH:
        return raw_key
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:32]
    prefix_len = MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH - len(digest) - 1
    return f"{raw_key[:prefix_len]}:{digest}"


def format_return_leg_stream_name(
    stream_name: str,
    *,
    explicit_override: str | None = None,
) -> str:
    """Builds a 128-char-safe return-leg stream name for L5 -> L1 loopback records."""
    if explicit_override:
        return explicit_override
    max_base = 128 - len(RETURN_LEG_STREAM_SUFFIX)
    if len(stream_name) > max_base:
        hash_suffix = hashlib.sha256(stream_name.encode("utf-8")).hexdigest()[:8]
        prefix_len = max_base - 9
        return f"{stream_name[:prefix_len]}_{hash_suffix}{RETURN_LEG_STREAM_SUFFIX}"
    return f"{stream_name}{RETURN_LEG_STREAM_SUFFIX}"


class ReturnLegEmissionPolicyPort(Protocol):
    """Polymorphic policy deciding whether a 2xx outbound delivery emits an L1 return-leg record."""

    def should_emit(
        self,
        *,
        app_id: str,
        stream_name: str,
        status_code: int,
        external_id: str | None,
    ) -> bool: ...


class NeverEmitReturnLegPolicy:
    """Default policy for one-way or webhook-backed targets that do not emit synthetic return-legs."""

    def should_emit(
        self,
        *,
        app_id: str,
        stream_name: str,
        status_code: int,
        external_id: str | None,
    ) -> bool:
        _ = (app_id, stream_name, status_code, external_id)
        return False


class EmitOnSuccessReturnLegPolicy:
    """Emits an L1 return-leg callback record for 200/201 deliveries returning a destination ID."""

    def should_emit(
        self,
        *,
        app_id: str,
        stream_name: str,
        status_code: int,
        external_id: str | None,
    ) -> bool:
        _ = (app_id, stream_name)
        return status_code in (200, 201) and bool((external_id or "").strip())


NO_RETURN_LEG_POLICY = NeverEmitReturnLegPolicy()
SUCCESS_RETURN_LEG_POLICY = EmitOnSuccessReturnLegPolicy()


@dataclass(frozen=True, kw_only=True)
class BuildReturnLegCommand:
    """Co-located CQRS command building echo-loop-guarded L1 return-leg InboundRecords."""

    outbound_record: OutboundRecord
    app_id: str
    stream_name: str
    operation: str
    status_code: int
    source_record_id: str
    external_id: str | None
    trace_id: str
    correlation_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    causation_depth: int = 0
    max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH
    return_leg_stream_name: str | None = None
    response_body: JsonDict | None = None
    response_s3_key: str | None = None


@dataclass(frozen=True)
class StageOutboundIntentCommand:
    """Co-located CQRS command for Phase A staging of an IN_FLIGHT outbound intent ledger record."""

    tenant_id: str
    connection_id: str
    app_id: str
    stream_name: str
    target_url: str
    http_method: str
    operation: str
    trace_id: str
    correlation_id: str | None
    idempotency_key: str
    attempt_number: int
    request_headers: Mapping[str, str]
    request_bytes: bytes
    parsed_request_body: JsonDict | None
    external_record_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    causation_depth: int = 0


@dataclass(frozen=True)
class StageOutboundIntentResult:
    """Outcome of Phase A staging, including resolved shard info and idempotent short-circuit state."""

    record: OutboundRecord
    resolved_shard: tuple[str, str]
    short_circuited_delivery: DeliveryResult | None = None
    was_deduplicated: bool = False
    was_terminal_failure: bool = False


class StageShortCircuitPolicyPort(Protocol):
    """Polymorphic policy deciding whether an existing ledger row short-circuits Phase A."""

    def evaluate(
        self,
        existing: OutboundRecord,
        *,
        resolved_shard: tuple[str, str],
    ) -> StageOutboundIntentResult | None: ...


class DeliveredOnlyShortCircuitPolicy:
    """Short-circuits only already-DELIVERED rows (used by Stitch L5 handler adapters)."""

    def evaluate(
        self,
        existing: OutboundRecord,
        *,
        resolved_shard: tuple[str, str],
    ) -> StageOutboundIntentResult | None:
        if existing.status is not OutboundDispatchStatus.DELIVERED:
            return None
        return StageOutboundIntentResult(
            record=existing,
            resolved_shard=resolved_shard,
            short_circuited_delivery=DeliveryResult(
                external_id=existing.external_record_id,
                status_code=existing.response_status_code or 200,
                metadata={
                    "outbound_record_id": existing.id,
                    "deduplicated": True,
                },
                response_body=existing.response_body,
                connection_id=existing.connection_id,
            ),
            was_deduplicated=True,
        )


class DeliveredOrFailedShortCircuitPolicy:
    """Short-circuits both DELIVERED and terminal FAILED/quarantined rows in a single lookup."""

    def evaluate(
        self,
        existing: OutboundRecord,
        *,
        resolved_shard: tuple[str, str],
    ) -> StageOutboundIntentResult | None:
        if existing.status is OutboundDispatchStatus.DELIVERED:
            return StageOutboundIntentResult(
                record=existing,
                resolved_shard=resolved_shard,
                short_circuited_delivery=DeliveryResult(
                    external_id=existing.external_record_id,
                    status_code=existing.response_status_code or 200,
                    metadata={
                        "outbound_record_id": existing.id,
                        "deduplicated": True,
                    },
                    response_body=existing.response_body,
                    connection_id=existing.connection_id,
                ),
                was_deduplicated=True,
            )
        if existing.status is OutboundDispatchStatus.FAILED:
            return StageOutboundIntentResult(
                record=existing,
                resolved_shard=resolved_shard,
                was_deduplicated=True,
                was_terminal_failure=True,
            )
        return None


DELIVERED_ONLY_SHORT_CIRCUIT_POLICY = DeliveredOnlyShortCircuitPolicy()
DELIVERED_OR_FAILED_SHORT_CIRCUIT_POLICY = DeliveredOrFailedShortCircuitPolicy()


@dataclass(frozen=True)
class RecordHttpDeliveryOutcomeCommand:
    """Co-located CQRS command for Phase C recording of a received HTTP response."""

    record: OutboundRecord
    target_url: str
    status_code: int
    response_headers: Mapping[str, str]
    response_bytes: bytes
    parsed_response_body: JsonDict | None
    duration_ms: int
    external_record_id: str | None = None
    retry_after: timedelta | None = None
    request_id: str | None = None
    shard_info: tuple[str, str] | None = None
    extra_writes: ExtraUowWritesFn | None = None
    return_leg_policy: ReturnLegEmissionPolicyPort = NO_RETURN_LEG_POLICY
    source_record_id: str | None = None
    max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH


@dataclass(frozen=True)
class RecordDeliverySuccessCommand:
    """Co-located CQRS command for Phase C recording of a successful non-HTTP delivery."""

    record: OutboundRecord
    status_code: int
    duration_ms: int
    external_record_id: str | None = None
    response_body: JsonDict | None = None
    metadata: JsonDict | None = None
    shard_info: tuple[str, str] | None = None
    extra_writes: ExtraUowWritesFn | None = None


@dataclass(frozen=True)
class RecordDeliveryRejectionCommand:
    """Co-located CQRS command for Phase C recording of a rejected non-HTTP delivery."""

    record: OutboundRecord
    status_code: int
    duration_ms: int
    error_message: str
    failure_category: OutboundFailureCategory = OutboundFailureCategory.TERMINAL
    response_body: JsonDict | None = None
    metadata: JsonDict | None = None
    shard_info: tuple[str, str] | None = None


@dataclass(frozen=True)
class RecordDeliveryTransportFailureCommand:
    """Co-located CQRS command for Phase C recording of a network/transport failure."""

    record: OutboundRecord
    error_message: str
    duration_ms: int
    failure_category: OutboundFailureCategory
    max_delivery_attempts: int = 1
    shard_info: tuple[str, str] | None = None


class OutboundDeliveryLedgerService:
    """Single source of truth for Layer-5 Two-Phase Outbound Intent Ledger persistence.

    Enforces:
    1. Phase A short DB TX under per-key PostgreSQL advisory lock (`pg_advisory_xact_lock`):
       idempotency short-circuit, concurrent IN_FLIGHT conflict rejection, single-row reuse on
       retries, or fresh IN_FLIGHT intent creation committed strictly before network I/O
       (single UoW checkout when payloads are inlined; zero open DB TX during >=64 KB S3 offload,
       followed by locked re-check to prevent TOCTOU races).
    2. Phase C short DB TX: tiered response payload storage for HTTP & non-HTTP transports,
       deterministic outcome classification (including RETRY_SCHEDULED on transient 5xx),
       atomic extra writes (quarantine/return-leg/GEM), and guarded failure persistence that
       never masks transport exceptions.
    """

    def __init__(
        self,
        *,
        dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        tiered_storage: TieredStoragePort | None = None,
        clock: ClockFn = _utc_now,
        in_flight_stale_timeout: timedelta = timedelta(minutes=5),
    ) -> None:
        self._dp_uow_provider = dp_uow_provider
        self._tiered_storage = tiered_storage
        self._clock = clock
        self._in_flight_stale_timeout = in_flight_stale_timeout

    async def resolve_shard(self, tenant_id: str) -> Result[tuple[str, str], IpError]:
        """Resolves the tenant's Data Plane shard info as a first-class Result."""
        shard_res = await self._dp_uow_provider.resolve_shard_info(tenant_id)
        if shard_res.is_err:
            return Result.err(
                TenantShardNotFoundError(
                    tenant_id=tenant_id,
                    message=(
                        f"Tenant shard resolution failed for tenant {tenant_id}: "
                        f"{shard_res.unwrap_err().message}"
                    ),
                    details={"tenant_id": tenant_id},
                )
            )
        return Result.ok(shard_res.unwrap())

    async def store_audit_payload(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        payload_bytes: bytes,
        parsed_payload: JsonDict | None,
    ) -> tuple[bool, JsonDict | None, str | None]:
        """Stores payloads inline (<64 KB) or offloaded to S3 (>=64 KB) via TieredStoragePort."""
        if self._tiered_storage is not None and payload_bytes:
            stored = await self._tiered_storage.store(
                tenant_id=tenant_id,
                trace_id=trace_id,
                payload_bytes=payload_bytes,
                parsed_payload=parsed_payload,
            )
            return stored.is_inlined, stored.raw_payload, stored.s3_key
        return True, parsed_payload, None

    async def _store_json_audit_body(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        body: JsonDict | None,
    ) -> tuple[JsonDict | None, str | None]:
        if body is None:
            return None, None
        raw_bytes = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
        is_inlined, inline_body, s3_key = await self.store_audit_payload(
            tenant_id=tenant_id,
            trace_id=trace_id,
            payload_bytes=raw_bytes,
            parsed_payload=body,
        )
        return (inline_body, None) if is_inlined else (None, s3_key)

    @contextlib.asynccontextmanager
    async def _open_uow(
        self,
        tenant_id: str,
        *,
        shard_info: tuple[str, str],
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        shard_id, shard_dsn = shard_info
        async with self._dp_uow_provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as uow:
            yield uow

    async def _resolve_or_use_shard(
        self,
        tenant_id: str,
        shard_info: tuple[str, str] | None,
    ) -> Result[tuple[str, str], IpError]:
        if shard_info is not None:
            return Result.ok(shard_info)
        return await self.resolve_shard(tenant_id)

    async def build_return_leg_records(
        self, cmd: BuildReturnLegCommand
    ) -> tuple[InboundRecord, ...]:
        """Builds echo-loop-guarded L1 return-leg InboundRecords for a delivered outbound mutation."""
        destination_id = (cmd.external_id or "").strip()
        if not destination_id:
            return ()
        if cmd.causation_depth >= cmd.max_causation_depth:
            logger.info(
                "outbound_return_leg_suppressed_causation_depth",
                tenant_id=cmd.outbound_record.tenant_id,
                connection_id=cmd.outbound_record.connection_id,
                outbound_record_id=cmd.outbound_record.id,
                causation_depth=cmd.causation_depth,
                max_causation_depth=cmd.max_causation_depth,
                trace_id=cmd.trace_id,
            )
            return ()

        next_causation_depth = cmd.causation_depth + 1
        originating_trace = cmd.original_trace_id or cmd.trace_id
        return_leg_trace_id = generate_id(IpIdPrefix.TRACE.value)
        envelope_vo = ResponseEventEnvelope(
            outbound_record_id=cmd.outbound_record.id,
            source_record_id=cmd.source_record_id or cmd.outbound_record.id,
            destination_id=destination_id,
            connection_id=cmd.outbound_record.connection_id,
            app_id=cmd.app_id,
            stream_name=cmd.stream_name,
            operation=cmd.operation,
            status_code=cmd.status_code,
            originating_trace_id=originating_trace,
            causation_depth=next_causation_depth,
            correlation_id=cmd.correlation_id,
            response_body=cmd.response_body,
            response_s3_key=cmd.response_s3_key,
        )
        envelope_payload = envelope_vo.to_payload()
        envelope_bytes = json.dumps(
            envelope_payload,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        ret_inlined, ret_inline_body, ret_s3_key = await self.store_audit_payload(
            tenant_id=cmd.outbound_record.tenant_id,
            trace_id=return_leg_trace_id,
            payload_bytes=envelope_bytes,
            parsed_payload=envelope_payload,
        )
        target_stream = format_return_leg_stream_name(
            cmd.stream_name,
            explicit_override=cmd.return_leg_stream_name,
        )
        return InboundRecord.create_range_batch(
            tenant_id=cmd.outbound_record.tenant_id,
            connection_id=cmd.outbound_record.connection_id,
            app_id=cmd.app_id,
            stream_name=target_stream,
            items=(
                InboundBatchItemSpec(
                    payload_bytes=envelope_bytes,
                    is_inlined=ret_inlined,
                    request_body=ret_inline_body,
                    request_s3_key=ret_s3_key,
                    external_event_id=f"retleg:{cmd.outbound_record.id}",
                ),
            ),
            causation_depth=next_causation_depth,
            trace_id=return_leg_trace_id,
            correlation_id=cmd.correlation_id or cmd.source_record_id,
            parent_trace_id=cmd.trace_id,
            original_trace_id=originating_trace,
            replay_count=cmd.replay_count,
            ingestion_mode=IngestionMode.RETURN_LEG_CALLBACK,
        )

    async def save_and_commit(
        self,
        record: OutboundRecord,
        *,
        shard_info: tuple[str, str] | None = None,
        extra_writes: ExtraUowWritesFn | None = None,
        expected_attempt_number: int | None = None,
    ) -> Result[bool, IpError]:
        """Persists an OutboundRecord mutation (and optional atomic side writes) in one short TX.

        When `expected_attempt_number` is supplied, enforces optimistic SQL fencing on
        `(attempt_number, status = IN_FLIGHT)` so a stalled worker can never overwrite a
        `DELIVERED` or newer-attempt outcome. Returns `Result.ok(False)` when fenced.
        """
        shard_res = await self._resolve_or_use_shard(record.tenant_id, shard_info)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        async with self._open_uow(record.tenant_id, shard_info=shard_res.unwrap()) as dp_uow:
            if expected_attempt_number is not None:
                saved = await dp_uow.outbound_records.save_fenced(
                    record,
                    expected_attempt_number=expected_attempt_number,
                    expected_status=OutboundDispatchStatus.IN_FLIGHT.value,
                )
                if not saved:
                    logger.warning(
                        "outbound_delivery_ledger.fenced_stale_worker",
                        tenant_id=record.tenant_id,
                        trace_id=record.trace_id,
                        connection_id=record.connection_id,
                        outbound_record_id=record.id,
                        expected_attempt_number=expected_attempt_number,
                    )
                    return Result.ok(False)
            else:
                await dp_uow.outbound_records.save(record)
            if extra_writes is not None:
                await extra_writes(dp_uow)
            await dp_uow.commit()
        return Result.ok(True)

    def _build_in_flight_record(
        self,
        cmd: StageOutboundIntentCommand,
        *,
        bounded_idempotency_key: str,
        is_inlined: bool,
        inline_body: JsonDict | None,
        s3_key: str | None,
    ) -> OutboundRecord:
        return OutboundRecord.create_in_flight(
            tenant_id=cmd.tenant_id,
            connection_id=cmd.connection_id,
            app_id=cmd.app_id,
            stream_name=cmd.stream_name,
            target_url=cmd.target_url,
            http_method=cmd.http_method,
            payload_bytes=cmd.request_bytes,
            is_inlined=is_inlined,
            trace_id=cmd.trace_id,
            correlation_id=cmd.correlation_id,
            parent_trace_id=cmd.parent_trace_id,
            original_trace_id=cmd.original_trace_id,
            replay_count=cmd.replay_count,
            operation=cmd.operation,
            idempotency_key=bounded_idempotency_key or None,
            external_record_id=cmd.external_record_id,
            request_headers=dict(cmd.request_headers),
            request_body=inline_body if is_inlined else None,
            request_s3_key=s3_key if not is_inlined else None,
            attempt_number=cmd.attempt_number,
            causation_depth=cmd.causation_depth,
            sent_at=self._clock(),
        )

    def _check_existing_under_lock(
        self,
        existing: OutboundRecord,
        *,
        cmd: StageOutboundIntentCommand,
        bounded_idem: str,
        resolved_shard: tuple[str, str],
        short_circuit_policy: StageShortCircuitPolicyPort,
    ) -> Result[StageOutboundIntentResult | None, IpError]:
        short_circuited = short_circuit_policy.evaluate(
            existing,
            resolved_shard=resolved_shard,
        )
        if short_circuited is not None:
            logger.info(
                "outbound_delivery_ledger.short_circuited",
                tenant_id=cmd.tenant_id,
                trace_id=cmd.trace_id,
                connection_id=cmd.connection_id,
                outbound_record_id=existing.id,
                status=existing.status.value,
                idempotency_key=bounded_idem,
            )
            return Result.ok(short_circuited)

        in_flight_ref_ts = existing.in_flight_started_at or existing.sent_at
        is_stale_in_flight = (self._clock() - in_flight_ref_ts) >= self._in_flight_stale_timeout
        if (
            existing.status is OutboundDispatchStatus.IN_FLIGHT
            and cmd.attempt_number <= existing.attempt_number
            and not is_stale_in_flight
        ):
            logger.warning(
                "outbound_delivery_ledger.concurrent_in_flight_conflict",
                tenant_id=cmd.tenant_id,
                trace_id=cmd.trace_id,
                connection_id=cmd.connection_id,
                outbound_record_id=existing.id,
                existing_attempt=existing.attempt_number,
                incoming_attempt=cmd.attempt_number,
                idempotency_key=bounded_idem,
            )
            return Result.err(
                IpError(
                    code=IpErrorCode.EXTERNAL_API_ERROR,
                    message=(
                        f"Outbound delivery '{existing.id}' for idempotency key "
                        f"'{bounded_idem}' is already IN_FLIGHT."
                    ),
                    disposition=FailureDisposition.RETRY,
                    http_status=409,
                    details={
                        "outbound_record_id": existing.id,
                        "idempotency_key": bounded_idem,
                    },
                )
            )
        return Result.ok(None)

    async def _stage_existing_or_new_in_tx(
        self,
        dp_uow: IpDataPlaneUnitOfWorkPort,
        *,
        cmd: StageOutboundIntentCommand,
        bounded_idem: str,
        resolved_shard: tuple[str, str],
        short_circuit_policy: StageShortCircuitPolicyPort,
        prepared_storage: tuple[bool, JsonDict | None, str | None] | None,
    ) -> Result[StageOutboundIntentResult | None, IpError]:
        existing: OutboundRecord | None = None
        if bounded_idem:
            await dp_uow.acquire_advisory_xact_lock(
                _format_outbound_lock_key(cmd.tenant_id, cmd.connection_id, bounded_idem)
            )
            existing = await dp_uow.outbound_records.get_by_idempotency_key(
                tenant_id=cmd.tenant_id,
                connection_id=cmd.connection_id,
                idempotency_key=bounded_idem,
            )

        if existing is not None:
            check_res = self._check_existing_under_lock(
                existing,
                cmd=cmd,
                bounded_idem=bounded_idem,
                resolved_shard=resolved_shard,
                short_circuit_policy=short_circuit_policy,
            )
            if check_res.is_err or check_res.value is not None:
                return check_res

            next_fencing_attempt = (
                max(cmd.attempt_number, existing.attempt_number + 1)
                if existing.status is OutboundDispatchStatus.IN_FLIGHT
                else max(cmd.attempt_number, existing.attempt_number)
            )
            existing.mark_in_flight_attempt(
                attempt_number=next_fencing_attempt,
                started_at=self._clock(),
            )
            existing.update_wire_target(
                target_url=cmd.target_url,
                http_method=cmd.http_method,
                request_headers=dict(cmd.request_headers),
            )
            await dp_uow.outbound_records.save(existing)
            await dp_uow.commit()
            logger.info(
                "outbound_delivery_ledger.retrying_in_flight",
                tenant_id=cmd.tenant_id,
                trace_id=cmd.trace_id,
                connection_id=cmd.connection_id,
                outbound_record_id=existing.id,
                attempt_number=existing.attempt_number,
                idempotency_key=bounded_idem,
            )
            return Result.ok(
                StageOutboundIntentResult(record=existing, resolved_shard=resolved_shard)
            )

        if prepared_storage is None:
            return Result.ok(None)

        req_is_inlined, req_inline_body, req_s3_key = prepared_storage
        outbound_record = self._build_in_flight_record(
            cmd,
            bounded_idempotency_key=bounded_idem,
            is_inlined=req_is_inlined,
            inline_body=req_inline_body,
            s3_key=req_s3_key,
        )
        await dp_uow.outbound_records.save(outbound_record)
        await dp_uow.commit()
        self._log_staged(outbound_record)
        return Result.ok(
            StageOutboundIntentResult(record=outbound_record, resolved_shard=resolved_shard)
        )

    async def stage_in_flight(
        self,
        cmd: StageOutboundIntentCommand,
        *,
        shard_info: tuple[str, str] | None = None,
        short_circuit_policy: StageShortCircuitPolicyPort = DELIVERED_ONLY_SHORT_CIRCUIT_POLICY,
    ) -> Result[StageOutboundIntentResult, IpError]:
        """Phase A: Advisory-locked short-circuit, retry reuse, or fresh IN_FLIGHT staging."""
        bounded_idem = _bound_idempotency_key(cmd.idempotency_key)
        shard_res = await self._resolve_or_use_shard(cmd.tenant_id, shard_info)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        resolved_shard = shard_res.unwrap()

        requires_s3_offload = (
            self._tiered_storage is not None
            and bool(cmd.request_bytes)
            and self._tiered_storage.should_offload(len(cmd.request_bytes))
        )

        # Small payloads (<64 KB) compute inline representation without network I/O so Phase A
        # completes in a single advisory-locked database transaction.
        prepared_inline: tuple[bool, JsonDict | None, str | None] | None = None
        if not requires_s3_offload:
            prepared_inline = await self.store_audit_payload(
                tenant_id=cmd.tenant_id,
                trace_id=cmd.trace_id,
                payload_bytes=cmd.request_bytes,
                parsed_payload=cmd.parsed_request_body,
            )

        async with self._open_uow(cmd.tenant_id, shard_info=resolved_shard) as dp_uow:
            tx1_res = await self._stage_existing_or_new_in_tx(
                dp_uow,
                cmd=cmd,
                bounded_idem=bounded_idem,
                resolved_shard=resolved_shard,
                short_circuit_policy=short_circuit_policy,
                prepared_storage=prepared_inline,
            )
            if tx1_res.is_err:
                return Result.err(tx1_res.unwrap_err())
            if tx1_res.value is not None:
                return Result.ok(tx1_res.value)

        # Large payloads (>=64 KB): offload to S3 strictly outside any open DB transaction,
        # then re-acquire the advisory lock and re-check to prevent TOCTOU races.
        offloaded = await self.store_audit_payload(
            tenant_id=cmd.tenant_id,
            trace_id=cmd.trace_id,
            payload_bytes=cmd.request_bytes,
            parsed_payload=cmd.parsed_request_body,
        )
        async with self._open_uow(cmd.tenant_id, shard_info=resolved_shard) as dp_uow:
            tx2_res = await self._stage_existing_or_new_in_tx(
                dp_uow,
                cmd=cmd,
                bounded_idem=bounded_idem,
                resolved_shard=resolved_shard,
                short_circuit_policy=short_circuit_policy,
                prepared_storage=offloaded,
            )
            if tx2_res.is_err:
                return Result.err(tx2_res.unwrap_err())
            staged = tx2_res.value
            if staged is None:
                return Result.err(
                    IpError(
                        code=IpErrorCode.INTERNAL_ERROR,
                        message="Phase A outbound staging produced no record.",
                        disposition=FailureDisposition.RETRY,
                    )
                )
            return Result.ok(staged)

    async def _compose_http_outcome_extra_writes(
        self,
        cmd: RecordHttpDeliveryOutcomeCommand,
        *,
        is_success: bool,
        resp_inline_body: JsonDict | None,
        resp_s3_key: str | None,
    ) -> ExtraUowWritesFn | None:
        if not is_success or not cmd.return_leg_policy.should_emit(
            app_id=cmd.record.app_id,
            stream_name=cmd.record.stream_name,
            status_code=cmd.status_code,
            external_id=cmd.external_record_id,
        ):
            return cmd.extra_writes

        return_leg_records = await self.build_return_leg_records(
            BuildReturnLegCommand(
                outbound_record=cmd.record,
                app_id=cmd.record.app_id,
                stream_name=cmd.record.stream_name,
                operation=cmd.record.operation,
                status_code=cmd.status_code,
                source_record_id=cmd.source_record_id or cmd.record.id,
                external_id=cmd.external_record_id,
                trace_id=cmd.record.trace_id,
                correlation_id=cmd.record.correlation_id,
                original_trace_id=cmd.record.original_trace_id or cmd.record.trace_id,
                replay_count=cmd.record.replay_count,
                causation_depth=cmd.record.causation_depth,
                max_causation_depth=cmd.max_causation_depth,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
            )
        )
        if not return_leg_records:
            return cmd.extra_writes

        base_extra = cmd.extra_writes

        async def _combined_writes(uow: IpDataPlaneUnitOfWorkPort) -> None:
            await uow.inbound_records.save_batch(return_leg_records)
            if base_extra is not None:
                await base_extra(uow)

        return _combined_writes

    def _apply_http_classification_to_record(
        self,
        cmd: RecordHttpDeliveryOutcomeCommand,
        *,
        classification: OutboundHttpClassification,
        resp_headers: JsonDict,
        resp_inline_body: JsonDict | None,
        resp_s3_key: str | None,
        staged_attempt: int,
    ) -> QuarantineRecord | None:
        if classification.is_success:
            cmd.record.mark_delivered(
                response_status_code=cmd.status_code,
                response_headers=resp_headers,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
                duration_ms=cmd.duration_ms,
                external_record_id=cmd.external_record_id,
            )
            return None
        if classification.failure_category == OutboundFailureCategory.RATE_LIMITED:
            cmd.record.mark_rate_limited(
                error_message=f"HTTP {cmd.status_code} rate limited by {cmd.target_url}",
                retry_after_seconds=classification.retry_after_seconds,
                response_status_code=cmd.status_code,
                response_headers=resp_headers,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
                duration_ms=cmd.duration_ms,
            )
            return None
        if classification.disposition is FailureDisposition.RETRY:
            cmd.record.schedule_retry(
                error_message=f"HTTP {cmd.status_code} transient response from {cmd.target_url}",
                next_attempt=cmd.record.attempt_number + 1,
                response_status_code=cmd.status_code,
                response_headers=resp_headers,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
                duration_ms=cmd.duration_ms,
                failure_category=(
                    classification.failure_category.value
                    if classification.failure_category is not None
                    else OutboundFailureCategory.TRANSIENT.value
                ),
                retry_after_seconds=classification.retry_after_seconds,
            )
            return None
        terminal_category = (
            classification.failure_category.value
            if classification.failure_category is not None
            else OutboundFailureCategory.TERMINAL.value
        )
        error_msg = f"HTTP {cmd.status_code} response from {cmd.target_url}"
        cmd.record.mark_failed(
            error_message=error_msg,
            response_status_code=cmd.status_code,
            response_headers=resp_headers,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
            duration_ms=cmd.duration_ms,
            failure_category=terminal_category,
        )
        return QuarantineRecord.create(
            tenant_id=cmd.record.tenant_id,
            connection_id=cmd.record.connection_id,
            outbound_record_id=cmd.record.id,
            stream_name=cmd.record.stream_name,
            idempotency_key=cmd.record.idempotency_key,
            trace_id=cmd.record.trace_id,
            correlation_id=cmd.record.correlation_id,
            failure_category=terminal_category,
            error_message=error_msg,
            response_status_code=cmd.status_code,
            attempt_count=staged_attempt,
            request_body=cmd.record.request_body,
            request_s3_key=cmd.record.request_s3_key,
            response_body=cmd.record.response_body,
            response_s3_key=cmd.record.response_s3_key,
        )

    async def record_http_outcome(self, cmd: RecordHttpDeliveryOutcomeCommand) -> DeliveryResult:
        """Phase C: Classify HTTP response, store audit payload, and commit final status."""
        resp_headers: JsonDict = {str(k): str(v) for k, v in cmd.response_headers.items()}
        staged_attempt = cmd.record.attempt_number
        try:
            resp_is_inlined, resp_inline_body, resp_s3_key = await self.store_audit_payload(
                tenant_id=cmd.record.tenant_id,
                trace_id=cmd.record.trace_id,
                payload_bytes=cmd.response_bytes,
                parsed_payload=cmd.parsed_response_body,
            )
            try:
                conflict_strategy = OutboundConflictStrategy(cmd.record.conflict_strategy)
            except ValueError:
                conflict_strategy = OutboundConflictStrategy.FAIL
            classification = classify_outbound_http_outcome(
                cmd.status_code,
                headers=resp_headers,
                conflict_strategy=conflict_strategy,
                now=self._clock(),
            )
            effective_inline_body = resp_inline_body if resp_is_inlined else None
            effective_s3_key = resp_s3_key if not resp_is_inlined else None
            terminal_quarantine = self._apply_http_classification_to_record(
                cmd,
                classification=classification,
                resp_headers=resp_headers,
                resp_inline_body=effective_inline_body,
                resp_s3_key=effective_s3_key,
                staged_attempt=staged_attempt,
            )
            combined_extra_writes = await self._compose_http_outcome_extra_writes(
                cmd,
                is_success=classification.is_success,
                resp_inline_body=effective_inline_body,
                resp_s3_key=effective_s3_key,
            )
            if terminal_quarantine is not None:
                prior_writes = combined_extra_writes
                quarantine_to_save = terminal_quarantine

                async def _with_quarantine(dp_uow: IpDataPlaneUnitOfWorkPort) -> None:
                    if prior_writes is not None:
                        await prior_writes(dp_uow)
                    await dp_uow.quarantine_records.save(quarantine_to_save)

                combined_extra_writes = _with_quarantine

            save_res = await self.save_and_commit(
                cmd.record,
                shard_info=cmd.shard_info,
                extra_writes=combined_extra_writes,
                expected_attempt_number=staged_attempt,
            )
            if save_res.is_err:
                err = save_res.unwrap_err()
                if err.disposition is FailureDisposition.RETRY:
                    raise RetryablePortError(
                        err.message,
                        error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                    )
                return DeliveryResult(
                    external_id=cmd.external_record_id,
                    status_code=err.http_status or 400,
                    retry_after=cmd.retry_after,
                    metadata={
                        "outbound_record_id": cmd.record.id,
                        "ledger_error_code": str(err.code),
                        "ledger_error_message": err.message,
                    },
                    response_body=cmd.parsed_response_body,
                )
            if not save_res.unwrap():
                logger.warning(
                    "outbound_delivery_ledger.http_outcome_fenced",
                    tenant_id=cmd.record.tenant_id,
                    trace_id=cmd.record.trace_id,
                    connection_id=cmd.record.connection_id,
                    outbound_record_id=cmd.record.id,
                    staged_attempt=staged_attempt,
                )
                return DeliveryResult(
                    external_id=cmd.external_record_id,
                    status_code=cmd.status_code,
                    retry_after=cmd.retry_after,
                    metadata={"outbound_record_id": cmd.record.id, "fenced": True},
                    response_body=cmd.parsed_response_body,
                )
        except Exception:
            logger.exception(
                "outbound_delivery_ledger.record_http_outcome_failed",
                tenant_id=cmd.record.tenant_id,
                trace_id=cmd.record.trace_id,
                connection_id=cmd.record.connection_id,
                outbound_record_id=cmd.record.id,
                status_code=cmd.status_code,
                external_record_id=cmd.external_record_id,
            )
            raise

        self._log_outcome(cmd.record, duration_ms=cmd.duration_ms)

        metadata: JsonDict = {"outbound_record_id": cmd.record.id}
        if cmd.request_id:
            metadata["request_id"] = cmd.request_id
        return DeliveryResult(
            external_id=cmd.external_record_id,
            status_code=cmd.status_code,
            retry_after=cmd.retry_after,
            metadata=metadata,
            response_body=cmd.parsed_response_body,
            connection_id=cmd.record.connection_id,
        )

    async def _persist_non_http_result(
        self,
        *,
        record: OutboundRecord,
        status_code: int,
        duration_ms: int,
        external_record_id: str | None,
        metadata: JsonDict | None,
        shard_info: tuple[str, str] | None,
        response_body: JsonDict | None = None,
        extra_writes: ExtraUowWritesFn | None = None,
        expected_attempt_number: int | None = None,
    ) -> DeliveryResult:
        try:
            save_res = await self.save_and_commit(
                record,
                shard_info=shard_info,
                extra_writes=extra_writes,
                expected_attempt_number=expected_attempt_number,
            )
            if save_res.is_err:
                err = save_res.unwrap_err()
                if err.disposition is FailureDisposition.RETRY:
                    raise RetryablePortError(
                        err.message,
                        error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                    )
                return DeliveryResult(
                    external_id=external_record_id,
                    status_code=err.http_status or 400,
                    metadata={
                        "outbound_record_id": record.id,
                        "ledger_error_code": str(err.code),
                        "ledger_error_message": err.message,
                    },
                    response_body=response_body,
                )
            if not save_res.unwrap():
                logger.warning(
                    "outbound_delivery_ledger.non_http_outcome_fenced",
                    tenant_id=record.tenant_id,
                    trace_id=record.trace_id,
                    connection_id=record.connection_id,
                    outbound_record_id=record.id,
                    staged_attempt=expected_attempt_number,
                )
                fenced_metadata: JsonDict = {"outbound_record_id": record.id, "fenced": True}
                if metadata:
                    fenced_metadata.update(metadata)
                return DeliveryResult(
                    external_id=external_record_id,
                    status_code=status_code,
                    metadata=fenced_metadata,
                    response_body=response_body,
                )
        except Exception:
            logger.exception(
                "outbound_delivery_ledger.record_non_http_outcome_failed",
                tenant_id=record.tenant_id,
                trace_id=record.trace_id,
                connection_id=record.connection_id,
                outbound_record_id=record.id,
                status_code=status_code,
            )
            raise

        self._log_outcome(record, duration_ms=duration_ms)
        merged_metadata: JsonDict = {"outbound_record_id": record.id}
        if metadata:
            merged_metadata.update(metadata)
        return DeliveryResult(
            external_id=external_record_id,
            status_code=status_code,
            metadata=merged_metadata,
            response_body=response_body,
            connection_id=record.connection_id,
        )

    async def record_delivery_success(self, cmd: RecordDeliverySuccessCommand) -> DeliveryResult:
        """Phase C: Persist terminal DELIVERED outcome for non-HTTP (Kafka/SFTP) deliveries."""
        staged_attempt = cmd.record.attempt_number
        resp_inline_body, resp_s3_key = await self._store_json_audit_body(
            tenant_id=cmd.record.tenant_id,
            trace_id=cmd.record.trace_id,
            body=cmd.response_body,
        )
        cmd.record.mark_delivered(
            response_status_code=cmd.status_code,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
            duration_ms=cmd.duration_ms,
            external_record_id=cmd.external_record_id,
        )
        return await self._persist_non_http_result(
            record=cmd.record,
            status_code=cmd.status_code,
            duration_ms=cmd.duration_ms,
            external_record_id=cmd.external_record_id,
            metadata=cmd.metadata,
            shard_info=cmd.shard_info,
            response_body=cmd.response_body,
            extra_writes=cmd.extra_writes,
            expected_attempt_number=staged_attempt,
        )

    async def record_delivery_rejection(
        self, cmd: RecordDeliveryRejectionCommand
    ) -> DeliveryResult:
        """Phase C: Persist terminal FAILED rejection outcome for non-HTTP (Kafka/SFTP) deliveries."""
        staged_attempt = cmd.record.attempt_number
        resp_inline_body, resp_s3_key = await self._store_json_audit_body(
            tenant_id=cmd.record.tenant_id,
            trace_id=cmd.record.trace_id,
            body=cmd.response_body,
        )
        cmd.record.mark_failed(
            error_message=cmd.error_message,
            response_status_code=cmd.status_code,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
            duration_ms=cmd.duration_ms,
            failure_category=cmd.failure_category.value,
        )
        quarantine_record = QuarantineRecord.create(
            tenant_id=cmd.record.tenant_id,
            connection_id=cmd.record.connection_id,
            outbound_record_id=cmd.record.id,
            stream_name=cmd.record.stream_name,
            idempotency_key=cmd.record.idempotency_key,
            trace_id=cmd.record.trace_id,
            correlation_id=cmd.record.correlation_id,
            failure_category=cmd.failure_category.value,
            error_message=cmd.error_message,
            response_status_code=cmd.status_code,
            attempt_count=staged_attempt,
            request_body=cmd.record.request_body,
            request_s3_key=cmd.record.request_s3_key,
            response_body=cmd.record.response_body,
            response_s3_key=cmd.record.response_s3_key,
        )

        async def _persist_rejection_quarantine(dp_uow: IpDataPlaneUnitOfWorkPort) -> None:
            await dp_uow.quarantine_records.save(quarantine_record)

        return await self._persist_non_http_result(
            record=cmd.record,
            status_code=cmd.status_code,
            duration_ms=cmd.duration_ms,
            external_record_id=None,
            metadata=cmd.metadata,
            shard_info=cmd.shard_info,
            response_body=cmd.response_body,
            extra_writes=_persist_rejection_quarantine,
            expected_attempt_number=staged_attempt,
        )

    async def record_transport_failure_safe(
        self, cmd: RecordDeliveryTransportFailureCommand
    ) -> None:
        """Phase C (except path): Persist RETRY_SCHEDULED or FAILED without masking the caller exception."""
        staged_attempt = cmd.record.attempt_number
        quarantine_writes: ExtraUowWritesFn | None = None
        if (
            cmd.failure_category is OutboundFailureCategory.TRANSIENT
            and cmd.record.attempt_number < cmd.max_delivery_attempts
        ):
            cmd.record.schedule_retry(
                error_message=cmd.error_message,
                next_attempt=cmd.record.attempt_number + 1,
                duration_ms=cmd.duration_ms,
                failure_category=cmd.failure_category.value,
            )
        else:
            cmd.record.mark_failed(
                error_message=cmd.error_message,
                duration_ms=cmd.duration_ms,
                failure_category=cmd.failure_category.value,
            )
            quarantine_record = QuarantineRecord.create(
                tenant_id=cmd.record.tenant_id,
                connection_id=cmd.record.connection_id,
                outbound_record_id=cmd.record.id,
                stream_name=cmd.record.stream_name,
                idempotency_key=cmd.record.idempotency_key,
                trace_id=cmd.record.trace_id,
                correlation_id=cmd.record.correlation_id,
                failure_category=cmd.failure_category.value,
                error_message=cmd.error_message,
                response_status_code=cmd.record.response_status_code,
                attempt_count=staged_attempt,
                request_body=cmd.record.request_body,
                request_s3_key=cmd.record.request_s3_key,
                response_body=cmd.record.response_body,
                response_s3_key=cmd.record.response_s3_key,
            )

            async def _persist_quarantine(dp_uow: IpDataPlaneUnitOfWorkPort) -> None:
                await dp_uow.quarantine_records.save(quarantine_record)

            quarantine_writes = _persist_quarantine
        try:
            save_res = await self.save_and_commit(
                cmd.record,
                shard_info=cmd.shard_info,
                extra_writes=quarantine_writes,
                expected_attempt_number=staged_attempt,
            )
            if save_res.is_err:
                logger.error(
                    "outbound_delivery_ledger.persist_transport_failure_failed",
                    tenant_id=cmd.record.tenant_id,
                    trace_id=cmd.record.trace_id,
                    connection_id=cmd.record.connection_id,
                    outbound_record_id=cmd.record.id,
                    failure_category=cmd.failure_category.value,
                    error_message=save_res.unwrap_err().message,
                )
        except Exception:
            logger.exception(
                "outbound_delivery_ledger.persist_transport_failure_failed",
                tenant_id=cmd.record.tenant_id,
                trace_id=cmd.record.trace_id,
                connection_id=cmd.record.connection_id,
                outbound_record_id=cmd.record.id,
                failure_category=cmd.failure_category.value,
            )

    @staticmethod
    def _log_staged(record: OutboundRecord) -> None:
        logger.info(
            "outbound_delivery_ledger.staged_in_flight",
            tenant_id=record.tenant_id,
            trace_id=record.trace_id,
            connection_id=record.connection_id,
            outbound_record_id=record.id,
            http_method=record.http_method,
            stream_name=record.stream_name,
            attempt_number=record.attempt_number,
        )

    @staticmethod
    def _log_outcome(record: OutboundRecord, *, duration_ms: int) -> None:
        fields = {
            "tenant_id": record.tenant_id,
            "trace_id": record.trace_id,
            "connection_id": record.connection_id,
            "outbound_record_id": record.id,
            "status": record.status.value,
            "status_code": record.response_status_code,
            "duration_ms": duration_ms,
            "attempt_number": record.attempt_number,
        }
        if record.status is OutboundDispatchStatus.DELIVERED:
            logger.info("outbound_delivery_ledger.delivered", **fields)
        elif record.status in (
            OutboundDispatchStatus.RATE_LIMITED,
            OutboundDispatchStatus.RETRY_SCHEDULED,
        ):
            logger.warning(
                "outbound_delivery_ledger.retry_or_rate_limited",
                retry_after_seconds=record.retry_after_seconds,
                **fields,
            )
        else:
            logger.error(
                "outbound_delivery_ledger.failed",
                failure_category=record.failure_category,
                **fields,
            )


__all__ = [
    "DELIVERED_ONLY_SHORT_CIRCUIT_POLICY",
    "DELIVERED_OR_FAILED_SHORT_CIRCUIT_POLICY",
    "NO_RETURN_LEG_POLICY",
    "SUCCESS_RETURN_LEG_POLICY",
    "BuildReturnLegCommand",
    "DeliveredOnlyShortCircuitPolicy",
    "DeliveredOrFailedShortCircuitPolicy",
    "EmitOnSuccessReturnLegPolicy",
    "ExtraUowWritesFn",
    "NeverEmitReturnLegPolicy",
    "OutboundDeliveryLedgerService",
    "RecordDeliveryRejectionCommand",
    "RecordDeliverySuccessCommand",
    "RecordDeliveryTransportFailureCommand",
    "RecordHttpDeliveryOutcomeCommand",
    "ReturnLegEmissionPolicyPort",
    "StageOutboundIntentCommand",
    "StageOutboundIntentResult",
    "StageShortCircuitPolicyPort",
    "format_return_leg_stream_name",
]
