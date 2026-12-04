"""Application service implementing the Two-Phase Outbound Intent Ledger for Layer-5 delivery."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import structlog
from seedwork.domain.types import JsonDict

from ip.engine.domain.constants import MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH
from ip.engine.domain.dispatch.classifier import classify_outbound_http_outcome
from ip.engine.domain.dispatch.enums import (
    FailureDisposition,
    OutboundConflictStrategy,
    OutboundDispatchStatus,
    OutboundFailureCategory,
)
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.exceptions import (
    IpError,
    IpErrorCode,
    Result,
    TenantShardNotFoundError,
)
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

    async def save_and_commit(
        self,
        record: OutboundRecord,
        *,
        shard_info: tuple[str, str] | None = None,
        extra_writes: ExtraUowWritesFn | None = None,
    ) -> Result[None, IpError]:
        """Persists an OutboundRecord mutation (and optional atomic side writes) in one short TX."""
        shard_res = await self._resolve_or_use_shard(record.tenant_id, shard_info)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        async with self._open_uow(record.tenant_id, shard_info=shard_res.unwrap()) as dp_uow:
            await dp_uow.outbound_records.save(record)
            if extra_writes is not None:
                await extra_writes(dp_uow)
            await dp_uow.commit()
        return Result.ok(None)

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

        is_stale_in_flight = (self._clock() - existing.sent_at) >= self._in_flight_stale_timeout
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

            existing.mark_in_flight_attempt(attempt_number=cmd.attempt_number)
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
        bounded_idem = (
            cmd.idempotency_key[:MAX_OUTBOUND_IDEMPOTENCY_KEY_LENGTH] if cmd.idempotency_key else ""
        )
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

    async def record_http_outcome(self, cmd: RecordHttpDeliveryOutcomeCommand) -> DeliveryResult:
        """Phase C: Classify HTTP response, store audit payload, and commit final status."""
        resp_headers: JsonDict = {str(k): str(v) for k, v in cmd.response_headers.items()}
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
            if classification.is_success:
                cmd.record.mark_delivered(
                    response_status_code=cmd.status_code,
                    response_headers=resp_headers,
                    response_body=resp_inline_body if resp_is_inlined else None,
                    response_s3_key=resp_s3_key if not resp_is_inlined else None,
                    duration_ms=cmd.duration_ms,
                    external_record_id=cmd.external_record_id,
                )
            elif classification.failure_category == OutboundFailureCategory.RATE_LIMITED:
                cmd.record.mark_rate_limited(
                    error_message=f"HTTP {cmd.status_code} rate limited by {cmd.target_url}",
                    retry_after_seconds=classification.retry_after_seconds,
                    response_status_code=cmd.status_code,
                    response_headers=resp_headers,
                    response_body=resp_inline_body if resp_is_inlined else None,
                    response_s3_key=resp_s3_key if not resp_is_inlined else None,
                    duration_ms=cmd.duration_ms,
                )
            elif classification.disposition is FailureDisposition.RETRY:
                cmd.record.schedule_retry(
                    error_message=f"HTTP {cmd.status_code} transient response from {cmd.target_url}",
                    next_attempt=cmd.record.attempt_number + 1,
                    response_status_code=cmd.status_code,
                    response_headers=resp_headers,
                    response_body=resp_inline_body if resp_is_inlined else None,
                    response_s3_key=resp_s3_key if not resp_is_inlined else None,
                    duration_ms=cmd.duration_ms,
                    failure_category=(
                        classification.failure_category.value
                        if classification.failure_category is not None
                        else OutboundFailureCategory.TRANSIENT.value
                    ),
                    retry_after_seconds=classification.retry_after_seconds,
                )
            else:
                cmd.record.mark_failed(
                    error_message=f"HTTP {cmd.status_code} response from {cmd.target_url}",
                    response_status_code=cmd.status_code,
                    response_headers=resp_headers,
                    response_body=resp_inline_body if resp_is_inlined else None,
                    response_s3_key=resp_s3_key if not resp_is_inlined else None,
                    duration_ms=cmd.duration_ms,
                    failure_category=(
                        classification.failure_category.value
                        if classification.failure_category is not None
                        else OutboundFailureCategory.TERMINAL.value
                    ),
                )
            save_res = await self.save_and_commit(cmd.record, shard_info=cmd.shard_info)
            if save_res.is_err:
                err = save_res.unwrap_err()
                if err.disposition is FailureDisposition.RETRY:
                    raise RetryablePortError(
                        err.message,
                        error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                    )
                raise ValueError(err.message)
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
    ) -> DeliveryResult:
        try:
            save_res = await self.save_and_commit(record, shard_info=shard_info)
            if save_res.is_err:
                err = save_res.unwrap_err()
                if err.disposition is FailureDisposition.RETRY:
                    raise RetryablePortError(
                        err.message,
                        error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                    )
                raise ValueError(err.message)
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
        )

    async def record_delivery_success(self, cmd: RecordDeliverySuccessCommand) -> DeliveryResult:
        """Phase C: Persist terminal DELIVERED outcome for non-HTTP (Kafka/SFTP) deliveries."""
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
        )

    async def record_delivery_rejection(
        self, cmd: RecordDeliveryRejectionCommand
    ) -> DeliveryResult:
        """Phase C: Persist terminal FAILED rejection outcome for non-HTTP (Kafka/SFTP) deliveries."""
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
        return await self._persist_non_http_result(
            record=cmd.record,
            status_code=cmd.status_code,
            duration_ms=cmd.duration_ms,
            external_record_id=None,
            metadata=cmd.metadata,
            shard_info=cmd.shard_info,
        )

    async def record_transport_failure_safe(
        self, cmd: RecordDeliveryTransportFailureCommand
    ) -> None:
        """Phase C (except path): Persist RETRY_SCHEDULED or FAILED without masking the caller exception."""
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
        try:
            save_res = await self.save_and_commit(cmd.record, shard_info=cmd.shard_info)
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
    "DeliveredOnlyShortCircuitPolicy",
    "DeliveredOrFailedShortCircuitPolicy",
    "ExtraUowWritesFn",
    "OutboundDeliveryLedgerService",
    "RecordDeliveryRejectionCommand",
    "RecordDeliverySuccessCommand",
    "RecordDeliveryTransportFailureCommand",
    "RecordHttpDeliveryOutcomeCommand",
    "StageOutboundIntentCommand",
    "StageOutboundIntentResult",
    "StageShortCircuitPolicyPort",
]
