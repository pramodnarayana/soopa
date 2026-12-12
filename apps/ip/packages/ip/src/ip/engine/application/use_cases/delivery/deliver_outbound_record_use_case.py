"""Layer-5 Outbound Delivery Coordinator converged onto OutboundDeliveryLedgerService."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import structlog
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id

from ip.engine.application.use_cases.connections.token_manager_service import (
    GetValidCredentialsCommand,
    ResolvedConnectionCredentialsDTO,
    TokenManagerService,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    DELIVERED_OR_FAILED_SHORT_CIRCUIT_POLICY,
    BuildReturnLegCommand,
    OutboundDeliveryLedgerService,
    RecordDeliveryTransportFailureCommand,
    StageOutboundIntentCommand,
    StageOutboundIntentResult,
)
from ip.engine.domain.connection.enums import AuthType
from ip.engine.domain.constants import (
    DEFAULT_IDEMPOTENCY_HEADER,
    DEFAULT_MAX_CAUSATION_DEPTH,
    DEFAULT_MAX_DELIVERY_ATTEMPTS,
    IpIdPrefix,
)
from ip.engine.domain.dispatch.classifier import (
    OutboundHttpClassification,
    classify_outbound_http_outcome,
    redact_sensitive_headers,
)
from ip.engine.domain.dispatch.enums import (
    BatchFailurePolicy,
    FailureDisposition,
    HttpWriteOperation,
    OutboundConflictStrategy,
    OutboundDispatchStatus,
    OutboundFailureCategory,
    TokenRefreshPolicy,
)
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.dispatch.quarantine_record import QuarantineRecord
from ip.engine.domain.exceptions import (
    ConnectionNotFoundError,
    ConnectorNotFoundError,
    IpError,
    IpErrorCode,
    Result,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.ports.outbound.connector_port import (
    DestinationConnectorPort,
    WriteRecordCommand,
    WriteResultDTO,
)
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class DeliverOutboundRecordCommand:
    """Command payload to execute a single Layer-5 outbound mutation against a destination."""

    tenant_id: str
    connection_id: str
    stream_name: str
    operation: str = HttpWriteOperation.CREATE.value
    payload: JsonDict = field(default_factory=dict)
    record_id: str | None = None
    idempotency_key: str | None = None
    idempotency_header_name: str = DEFAULT_IDEMPOTENCY_HEADER
    headers: Mapping[str, str] = field(default_factory=dict)
    conflict_strategy: OutboundConflictStrategy = OutboundConflictStrategy.FAIL
    trace_id: str | None = None
    correlation_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    attempt_number: int = 1
    causation_depth: int = 0
    return_leg_stream_name: str | None = None


@dataclass(frozen=True)
class DeliverOutboundRecordResponse:
    """Structured result of a Layer-5 outbound dispatch."""

    outbound_record_id: str
    status: OutboundDispatchStatus
    trace_id: str
    idempotency_key: str
    record_id: str
    destination_id: str | None = None
    response_status_code: int | None = None
    response_body: JsonDict | None = None
    response_s3_key: str | None = None
    duration_ms: int | None = None
    was_deduplicated: bool = False
    was_token_refreshed: bool = False
    was_quarantined: bool = False
    return_leg_inbound_record_id: str | None = None
    failure_category: OutboundFailureCategory | None = None
    retry_after_seconds: int | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class DeliverOutboundBatchCommand:
    """Command to execute an item-isolated batch of Layer-5 outbound mutations."""

    tenant_id: str
    connection_id: str
    stream_name: str
    items: Sequence[DeliverOutboundRecordCommand]
    batch_idempotency_prefix: str | None = None
    failure_policy: BatchFailurePolicy = BatchFailurePolicy.CONTINUE_ALL


@dataclass(frozen=True)
class DeliverOutboundBatchResponse:
    """Aggregated outcome of an item-isolated Layer-5 batch delivery."""

    total_count: int
    delivered_count: int
    deduplicated_count: int
    retry_scheduled_count: int
    failed_count: int
    results: tuple[DeliverOutboundRecordResponse, ...]


def compute_deterministic_idempotency_key(command: DeliverOutboundRecordCommand) -> str:
    """Computes a deterministic SHA-256 idempotency key when the caller does not provide one."""
    if command.idempotency_key and command.idempotency_key.strip():
        return command.idempotency_key.strip()
    canonical_payload = json.dumps(command.payload, separators=(",", ":"), sort_keys=True)
    raw = (
        f"{command.tenant_id}:{command.connection_id}:{command.stream_name}:"
        f"{command.operation}:{command.record_id or ''}:{canonical_payload}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class DeliverOutboundRecordUseCase:
    """Layer-5 Outbound Delivery Coordinator delegating ledger persistence to OutboundDeliveryLedgerService.

    Guarantees:
    1. Converged Two-Phase Outbound Ledger: Shares `OutboundDeliveryLedgerService` with L5 HTTP/Kafka/SFTP
       adapters for idempotency short-circuiting, IN_FLIGHT staging, and tiered S3 payload offloading.
    2. Coordinated OAuth2 Token Refresh + Reactive 401 Replay: Proactively refreshes expiring tokens
       under `TokenManagerService` lock and executes at most one reactive refresh + replay on HTTP 401.
    3. Return-Leg Callback & Quarantine Atomicity: Commits return-leg `InboundRecord`, GEM destination
       bindings, or `QuarantineRecord` atomically with the final ledger state transition.
    """

    def __init__(
        self,
        *,
        ledger: OutboundDeliveryLedgerService,
        token_manager: TokenManagerService,
        connectors: Mapping[str, DestinationConnectorPort],
        max_delivery_attempts: int = DEFAULT_MAX_DELIVERY_ATTEMPTS,
        max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH,
    ) -> None:
        self._ledger = ledger
        self._token_manager = token_manager
        self._connectors = connectors
        self._max_delivery_attempts = max(1, max_delivery_attempts)
        self._max_causation_depth = max(1, max_causation_depth)

    async def _store_response_tier(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        write_result: WriteResultDTO,
    ) -> tuple[JsonDict | None, str | None]:
        raw_bytes = write_result.raw_response_bytes
        if raw_bytes is None and write_result.response_body is not None:
            raw_bytes = json.dumps(
                write_result.response_body,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        if not raw_bytes:
            return write_result.response_body, None

        is_inlined, inline_body, s3_key = await self._ledger.store_audit_payload(
            tenant_id=tenant_id,
            trace_id=trace_id,
            payload_bytes=raw_bytes,
            parsed_payload=write_result.response_body,
        )
        if is_inlined:
            return inline_body, None
        return None, s3_key

    async def _build_return_leg_records(
        self,
        *,
        command: DeliverOutboundRecordCommand,
        outbound_record: OutboundRecord,
        app_id: str,
        write_result: WriteResultDTO,
        status_code: int,
        trace_id: str,
        resp_inline_body: JsonDict | None,
        resp_s3_key: str | None,
    ) -> tuple[InboundRecord, ...]:
        return await self._ledger.build_return_leg_records(
            BuildReturnLegCommand(
                outbound_record=outbound_record,
                app_id=app_id,
                stream_name=command.stream_name,
                operation=command.operation,
                status_code=status_code,
                source_record_id=write_result.record_id or command.record_id or outbound_record.id,
                external_id=write_result.destination_id,
                trace_id=trace_id,
                correlation_id=command.correlation_id,
                original_trace_id=command.original_trace_id,
                replay_count=command.replay_count,
                causation_depth=command.causation_depth,
                max_causation_depth=self._max_causation_depth,
                return_leg_stream_name=command.return_leg_stream_name,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
            )
        )

    @staticmethod
    def _build_short_circuited_response(
        *,
        staged: StageOutboundIntentResult,
        command: DeliverOutboundRecordCommand,
        idempotency_key: str,
    ) -> DeliverOutboundRecordResponse:
        existing = staged.record
        if staged.was_terminal_failure:
            return DeliverOutboundRecordResponse(
                outbound_record_id=existing.id,
                status=OutboundDispatchStatus.FAILED,
                trace_id=existing.trace_id,
                idempotency_key=idempotency_key,
                record_id=existing.external_record_id or command.record_id or "",
                destination_id=existing.external_record_id,
                response_status_code=existing.response_status_code,
                response_body=existing.response_body,
                response_s3_key=existing.response_s3_key,
                duration_ms=existing.duration_ms,
                was_deduplicated=True,
                was_quarantined=True,
                error_message=existing.error_message,
            )
        return DeliverOutboundRecordResponse(
            outbound_record_id=existing.id,
            status=OutboundDispatchStatus.DELIVERED,
            trace_id=existing.trace_id,
            idempotency_key=idempotency_key,
            record_id=existing.external_record_id or command.record_id or "",
            destination_id=existing.external_record_id,
            response_status_code=existing.response_status_code,
            response_body=existing.response_body,
            response_s3_key=existing.response_s3_key,
            duration_ms=existing.duration_ms,
            was_deduplicated=True,
        )

    async def _execute_connector_write(
        self,
        *,
        command: DeliverOutboundRecordCommand,
        connector: DestinationConnectorPort,
        resolved_creds: ResolvedConnectionCredentialsDTO,
        idempotency_key: str,
        trace_id: str,
    ) -> tuple[WriteResultDTO, bool]:
        merged_headers = dict(command.headers)
        if trace_id:
            merged_headers.setdefault("x-trace-id", trace_id)
            merged_headers.setdefault("trace_id", trace_id)
        if command.correlation_id:
            merged_headers.setdefault("x-correlation-id", command.correlation_id)
            merged_headers.setdefault("correlation_id", command.correlation_id)

        write_cmd = WriteRecordCommand(
            stream_name=command.stream_name,
            operation=command.operation,
            payload=command.payload,
            record_id=command.record_id,
            idempotency_key=idempotency_key,
            idempotency_header_name=command.idempotency_header_name,
            headers=merged_headers,
            correlation_id=command.correlation_id,
            attempt_number=command.attempt_number,
            trace_id=trace_id,
        )
        write_result = await connector.write_record(
            stream_name=command.stream_name,
            command=write_cmd,
            public_config=resolved_creds.public_config,
            credentials=resolved_creds.credentials,
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
        )
        was_token_refreshed = resolved_creds.was_refreshed
        if write_result.response_status_code == 401 and resolved_creds.auth_type in (
            AuthType.OAUTH2,
            AuthType.OAUTH2_CLIENT_CREDENTIALS,
        ):
            stale_token = str(resolved_creds.credentials.get("access_token") or "")
            reactive_refresh = await self._token_manager.get_valid_credentials(
                GetValidCredentialsCommand(
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    refresh_policy=TokenRefreshPolicy.FORCE_ROTATION,
                    stale_access_token=stale_token,
                )
            )
            if reactive_refresh.is_ok and reactive_refresh.value is not None:
                was_token_refreshed = True
                refreshed_dto = reactive_refresh.value
                write_result = await connector.write_record(
                    stream_name=command.stream_name,
                    command=write_cmd,
                    public_config=refreshed_dto.public_config,
                    credentials=refreshed_dto.credentials,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                )
        return write_result, was_token_refreshed

    async def _bind_destination_entity_maps(
        self,
        uow: IpDataPlaneUnitOfWorkPort,
        command: DeliverOutboundRecordCommand,
        external_id: str,
        *,
        trace_id: str,
    ) -> None:
        if not command.record_id:
            return
        entity_maps = await uow.entity_maps.get_by_canonical_id(
            tenant_id=command.tenant_id,
            canonical_id=command.record_id,
        )
        if not entity_maps:
            return
        target = next(
            (em for em in entity_maps if em.dest_connection_id == command.connection_id),
            None,
        ) or next((em for em in entity_maps if em.dest_connection_id is None), None)
        if target is not None:
            if target.source_connection_id == command.connection_id:
                return
            target.bind_destination(
                dest_connection_id=command.connection_id,
                dest_entity_id=external_id,
            )
            await uow.entity_maps.save(target)
            return
        template = entity_maps[0]
        if template.source_connection_id == command.connection_id:
            return
        new_entry = GlobalEntityMap.create(
            tenant_id=command.tenant_id,
            trace_id=trace_id or template.trace_id,
            correlation_id=command.correlation_id or template.correlation_id,
            entity_domain=template.entity_domain,
            canonical_id=template.canonical_id,
            source_connection_id=template.source_connection_id,
            source_entity_id=template.source_entity_id,
            dest_connection_id=command.connection_id,
            dest_entity_id=external_id,
            natural_key=template.natural_key,
        )
        await uow.entity_maps.save(new_entry)

    @staticmethod
    def _initial_http_method_for_operation(operation: str) -> str:
        normalized = operation.strip().upper()
        if normalized == HttpWriteOperation.DELETE.value:
            return "DELETE"
        if normalized == HttpWriteOperation.UPDATE.value:
            return "PUT"
        if normalized == "PATCH":
            return "PATCH"
        return "POST"

    async def _persist_delivered_outcome(
        self,
        *,
        command: DeliverOutboundRecordCommand,
        outbound_record: OutboundRecord,
        staged_attempt: int,
        resolved_creds: ResolvedConnectionCredentialsDTO,
        write_result: WriteResultDTO,
        classification: OutboundHttpClassification,
        shard_info: tuple[str, str] | None,
        idempotency_key: str,
        trace_id: str,
        external_id: str | None,
        resp_inline_body: JsonDict | None,
        resp_s3_key: str | None,
        was_token_refreshed: bool,
    ) -> Result[DeliverOutboundRecordResponse, IpError]:
        status_code = write_result.response_status_code or 200
        outbound_record.mark_delivered(
            response_status_code=status_code,
            response_headers=write_result.response_headers,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
            duration_ms=write_result.duration_ms,
            external_record_id=external_id,
        )
        return_leg_records = (
            await self._build_return_leg_records(
                command=command,
                outbound_record=outbound_record,
                app_id=resolved_creds.app_id,
                write_result=write_result,
                status_code=status_code,
                trace_id=trace_id,
                resp_inline_body=resp_inline_body,
                resp_s3_key=resp_s3_key,
            )
            if status_code in (200, 201)
            else ()
        )
        return_leg_id = return_leg_records[0].id if return_leg_records else None

        async def _extra_writes(uow: IpDataPlaneUnitOfWorkPort) -> None:
            if return_leg_records:
                await uow.inbound_records.save_batch(return_leg_records)
            if external_id:
                await self._bind_destination_entity_maps(
                    uow,
                    command,
                    external_id,
                    trace_id=trace_id,
                )

        save_res = await self._ledger.save_and_commit(
            outbound_record,
            shard_info=shard_info,
            extra_writes=_extra_writes,
            expected_attempt_number=staged_attempt,
        )
        if save_res.is_err:
            return Result.fail(save_res.unwrap_err())
        if not save_res.unwrap():
            return self._fenced_delivery_error(outbound_record.id)

        logger.info(
            "outbound_delivery_succeeded",
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            outbound_record_id=outbound_record.id,
            idempotency_key=idempotency_key,
            status_code=status_code,
            duration_ms=write_result.duration_ms,
            return_leg_inbound_record_id=return_leg_id,
            trace_id=trace_id,
        )
        return Result.ok(
            DeliverOutboundRecordResponse(
                outbound_record_id=outbound_record.id,
                status=OutboundDispatchStatus.DELIVERED,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                record_id=write_result.record_id or (command.record_id or ""),
                destination_id=external_id,
                response_status_code=status_code,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
                duration_ms=write_result.duration_ms,
                was_deduplicated=False,
                was_token_refreshed=was_token_refreshed,
                return_leg_inbound_record_id=return_leg_id,
                failure_category=classification.failure_category,
            )
        )

    async def execute(
        self,
        command: DeliverOutboundRecordCommand,
    ) -> Result[DeliverOutboundRecordResponse, IpError]:
        trace_id = command.trace_id or generate_id(IpIdPrefix.TRACE.value)
        idempotency_key = compute_deterministic_idempotency_key(command)

        shard_res = await self._ledger.resolve_shard(command.tenant_id)
        if shard_res.is_err:
            return Result.fail(shard_res.unwrap_err())
        shard_info = shard_res.unwrap()

        # ── Phase 1A: Resolve & Proactively Refresh Credentials ──────────────
        creds_res = await self._token_manager.get_valid_credentials(
            GetValidCredentialsCommand(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
            )
        )
        if creds_res.is_err or creds_res.value is None:
            return Result.fail(
                creds_res.error or ConnectionNotFoundError.for_id(command.connection_id)
            )
        resolved_creds: ResolvedConnectionCredentialsDTO = creds_res.value

        connector = self._connectors.get(resolved_creds.app_id)
        if connector is None:
            logger.error(
                "outbound_delivery_connector_not_found",
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                app_id=resolved_creds.app_id,
                trace_id=trace_id,
            )
            return Result.fail(ConnectorNotFoundError.for_app(resolved_creds.app_id))

        # ── Phase 1B: Atomic Advisory-Locked Short-Circuit or IN_FLIGHT Stage ─
        payload_bytes = json.dumps(
            command.payload,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        base_url = str(
            resolved_creds.public_config.get("base_url")
            or resolved_creds.public_config.get("endpoint_url")
            or resolved_creds.public_config.get("host")
            or f"https://{resolved_creds.app_id}.local"
        ).rstrip("/")
        initial_target_url = f"{base_url}/{command.stream_name.lstrip('/')}"
        extra_sensitive = [
            k for k in command.headers if k.lower() != command.idempotency_header_name.lower()
        ]
        redacted_headers = redact_sensitive_headers(
            {
                **command.headers,
                command.idempotency_header_name: idempotency_key,
            },
            extra_sensitive_names=extra_sensitive,
        )
        initial_headers_str = {str(k): str(v) for k, v in redacted_headers.items()}

        initial_http_method = self._initial_http_method_for_operation(command.operation)
        staged_res = await self._ledger.stage_in_flight(
            StageOutboundIntentCommand(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                app_id=resolved_creds.app_id,
                stream_name=command.stream_name,
                target_url=initial_target_url,
                http_method=initial_http_method,
                operation=command.operation,
                trace_id=trace_id,
                correlation_id=command.correlation_id,
                idempotency_key=idempotency_key,
                attempt_number=command.attempt_number,
                request_headers=initial_headers_str,
                request_bytes=payload_bytes,
                parsed_request_body=command.payload,
                external_record_id=command.record_id,
                parent_trace_id=command.parent_trace_id,
                original_trace_id=command.original_trace_id,
                replay_count=command.replay_count,
                causation_depth=command.causation_depth,
            ),
            shard_info=shard_info,
            short_circuit_policy=DELIVERED_OR_FAILED_SHORT_CIRCUIT_POLICY,
        )
        if staged_res.is_err:
            return Result.fail(staged_res.unwrap_err())
        staged = staged_res.unwrap()
        if staged.was_deduplicated:
            return Result.ok(
                self._build_short_circuited_response(
                    staged=staged,
                    command=command,
                    idempotency_key=idempotency_key,
                )
            )
        outbound_record = staged.record
        staged_attempt = outbound_record.attempt_number

        # ── Phase 2A: Execute Outbound Write & Reactive 401 Single-Replay ────
        started_at = time.monotonic()
        try:
            write_result, was_token_refreshed = await self._execute_connector_write(
                command=command,
                connector=connector,
                resolved_creds=resolved_creds,
                idempotency_key=idempotency_key,
                trace_id=trace_id,
            )
        except Exception as exc:
            duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
            logger.exception(
                "outbound_delivery_connector_write_crashed",
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                outbound_record_id=outbound_record.id,
                trace_id=trace_id,
                duration_ms=duration_ms,
            )
            await self._ledger.record_transport_failure_safe(
                RecordDeliveryTransportFailureCommand(
                    record=outbound_record,
                    error_message=str(exc),
                    duration_ms=duration_ms,
                    failure_category=OutboundFailureCategory.TRANSIENT,
                    max_delivery_attempts=self._max_delivery_attempts,
                    shard_info=staged.resolved_shard,
                )
            )
            raise

        # ── Phase 2B: Offload Response (>= 64 KB) & Commit Final Audit State ─
        resp_inline_body, resp_s3_key = await self._store_response_tier(
            tenant_id=command.tenant_id,
            trace_id=trace_id,
            write_result=write_result,
        )
        classification = classify_outbound_http_outcome(
            write_result.response_status_code,
            headers=write_result.response_headers,
            conflict_strategy=command.conflict_strategy,
        )

        outbound_record.update_wire_target(
            target_url=write_result.target_url or initial_target_url,
            http_method=write_result.http_method or initial_http_method,
            request_headers=(
                dict(write_result.request_headers)
                if write_result.request_headers
                else dict(redacted_headers)
            ),
        )

        external_id = write_result.destination_id or write_result.record_id or command.record_id

        is_idempotent_conflict = (
            classification.failure_category is OutboundFailureCategory.CONFLICT_IDEMPOTENT
        )
        is_delivered = (
            write_result.success
            and (classification.is_success or write_result.response_status_code is None)
        ) or is_idempotent_conflict
        if is_delivered:
            return await self._persist_delivered_outcome(
                command=command,
                outbound_record=outbound_record,
                staged_attempt=staged_attempt,
                resolved_creds=resolved_creds,
                write_result=write_result,
                classification=classification,
                shard_info=shard_info,
                idempotency_key=idempotency_key,
                trace_id=trace_id,
                external_id=external_id,
                resp_inline_body=resp_inline_body,
                resp_s3_key=resp_s3_key,
                was_token_refreshed=was_token_refreshed,
            )

        return await self._persist_failed_outcome(
            command=command,
            outbound_record=outbound_record,
            staged_attempt=staged_attempt,
            write_result=write_result,
            classification=classification,
            shard_info=shard_info,
            idempotency_key=idempotency_key,
            trace_id=trace_id,
            external_id=external_id,
            resp_inline_body=resp_inline_body,
            resp_s3_key=resp_s3_key,
            was_token_refreshed=was_token_refreshed,
        )

    @staticmethod
    def _fenced_delivery_error(
        outbound_record_id: str,
    ) -> Result[DeliverOutboundRecordResponse, IpError]:
        return Result.fail(
            IpError(
                code=IpErrorCode.EXTERNAL_API_ERROR,
                message=(
                    f"Outbound delivery '{outbound_record_id}' was superseded by a newer worker attempt."
                ),
                disposition=FailureDisposition.RETRY,
                http_status=409,
            )
        )

    async def _persist_rate_limited_outcome(
        self,
        *,
        command: DeliverOutboundRecordCommand,
        outbound_record: OutboundRecord,
        staged_attempt: int,
        write_result: WriteResultDTO,
        shard_info: tuple[str, str] | None,
        idempotency_key: str,
        trace_id: str,
        external_id: str | None,
        resp_inline_body: JsonDict | None,
        resp_s3_key: str | None,
        was_token_refreshed: bool,
        error_msg: str,
        failure_cat: OutboundFailureCategory,
        retry_after: int | None,
    ) -> Result[DeliverOutboundRecordResponse, IpError]:
        rate_limit_delay = retry_after if retry_after is not None else 5
        outbound_record.mark_rate_limited(
            error_message=error_msg,
            retry_after_seconds=rate_limit_delay,
            response_status_code=write_result.response_status_code,
            response_headers=write_result.response_headers,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
            duration_ms=write_result.duration_ms,
        )
        save_res = await self._ledger.save_and_commit(
            outbound_record,
            shard_info=shard_info,
            expected_attempt_number=staged_attempt,
        )
        if save_res.is_err:
            return Result.fail(save_res.unwrap_err())
        if not save_res.unwrap():
            return self._fenced_delivery_error(outbound_record.id)

        logger.warning(
            "outbound_delivery_rate_limited",
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            outbound_record_id=outbound_record.id,
            idempotency_key=idempotency_key,
            retry_after_seconds=rate_limit_delay,
            attempt_number=outbound_record.attempt_number,
            trace_id=trace_id,
        )
        return Result.ok(
            DeliverOutboundRecordResponse(
                outbound_record_id=outbound_record.id,
                status=OutboundDispatchStatus.RATE_LIMITED,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                record_id=write_result.record_id or (command.record_id or ""),
                destination_id=external_id,
                response_status_code=write_result.response_status_code,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
                duration_ms=write_result.duration_ms,
                was_deduplicated=False,
                was_token_refreshed=was_token_refreshed,
                failure_category=failure_cat,
                retry_after_seconds=rate_limit_delay,
                error_code=write_result.error_code,
                error_message=error_msg,
            )
        )

    async def _persist_retry_scheduled_outcome(
        self,
        *,
        command: DeliverOutboundRecordCommand,
        outbound_record: OutboundRecord,
        staged_attempt: int,
        write_result: WriteResultDTO,
        shard_info: tuple[str, str] | None,
        idempotency_key: str,
        trace_id: str,
        external_id: str | None,
        resp_inline_body: JsonDict | None,
        resp_s3_key: str | None,
        was_token_refreshed: bool,
        error_msg: str,
        failure_cat: OutboundFailureCategory,
        retry_after: int | None,
    ) -> Result[DeliverOutboundRecordResponse, IpError]:
        next_attempt = outbound_record.attempt_number + 1
        backoff_seconds = (
            retry_after
            if retry_after is not None
            else min(300, 5 * (2 ** max(0, outbound_record.attempt_number - 1)))
        )
        outbound_record.schedule_retry(
            error_message=error_msg,
            next_attempt=next_attempt,
            response_status_code=write_result.response_status_code,
            response_headers=write_result.response_headers,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
            duration_ms=write_result.duration_ms,
            failure_category=failure_cat.value,
            retry_after_seconds=backoff_seconds,
        )
        save_res = await self._ledger.save_and_commit(
            outbound_record,
            shard_info=shard_info,
            expected_attempt_number=staged_attempt,
        )
        if save_res.is_err:
            return Result.fail(save_res.unwrap_err())
        if not save_res.unwrap():
            return self._fenced_delivery_error(outbound_record.id)

        logger.warning(
            "outbound_delivery_retry_scheduled",
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            outbound_record_id=outbound_record.id,
            idempotency_key=idempotency_key,
            failure_category=failure_cat.value,
            retry_after_seconds=backoff_seconds,
            next_attempt=next_attempt,
            trace_id=trace_id,
        )
        return Result.ok(
            DeliverOutboundRecordResponse(
                outbound_record_id=outbound_record.id,
                status=OutboundDispatchStatus.RETRY_SCHEDULED,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                record_id=write_result.record_id or (command.record_id or ""),
                destination_id=external_id,
                response_status_code=write_result.response_status_code,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
                duration_ms=write_result.duration_ms,
                was_deduplicated=False,
                was_token_refreshed=was_token_refreshed,
                failure_category=failure_cat,
                retry_after_seconds=backoff_seconds,
                error_code=write_result.error_code,
                error_message=error_msg,
            )
        )

    async def _persist_failed_outcome(
        self,
        *,
        command: DeliverOutboundRecordCommand,
        outbound_record: OutboundRecord,
        staged_attempt: int,
        write_result: WriteResultDTO,
        classification: OutboundHttpClassification,
        shard_info: tuple[str, str] | None,
        idempotency_key: str,
        trace_id: str,
        external_id: str | None,
        resp_inline_body: JsonDict | None,
        resp_s3_key: str | None,
        was_token_refreshed: bool,
    ) -> Result[DeliverOutboundRecordResponse, IpError]:
        error_msg = write_result.error_message or "Outbound delivery failed."
        retry_after = write_result.retry_after_seconds or classification.retry_after_seconds
        failure_cat = classification.failure_category or OutboundFailureCategory.TERMINAL

        if classification.disposition is FailureDisposition.RETRY:
            if failure_cat is OutboundFailureCategory.RATE_LIMITED:
                return await self._persist_rate_limited_outcome(
                    command=command,
                    outbound_record=outbound_record,
                    staged_attempt=staged_attempt,
                    write_result=write_result,
                    shard_info=shard_info,
                    idempotency_key=idempotency_key,
                    trace_id=trace_id,
                    external_id=external_id,
                    resp_inline_body=resp_inline_body,
                    resp_s3_key=resp_s3_key,
                    was_token_refreshed=was_token_refreshed,
                    error_msg=error_msg,
                    failure_cat=failure_cat,
                    retry_after=retry_after,
                )

            if outbound_record.attempt_number < self._max_delivery_attempts:
                return await self._persist_retry_scheduled_outcome(
                    command=command,
                    outbound_record=outbound_record,
                    staged_attempt=staged_attempt,
                    write_result=write_result,
                    shard_info=shard_info,
                    idempotency_key=idempotency_key,
                    trace_id=trace_id,
                    external_id=external_id,
                    resp_inline_body=resp_inline_body,
                    resp_s3_key=resp_s3_key,
                    was_token_refreshed=was_token_refreshed,
                    error_msg=error_msg,
                    failure_cat=failure_cat,
                    retry_after=retry_after,
                )

        outbound_record.mark_failed(
            error_message=error_msg,
            response_status_code=write_result.response_status_code,
            response_headers=write_result.response_headers,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
            duration_ms=write_result.duration_ms,
            failure_category=failure_cat.value,
        )
        quarantine_record = QuarantineRecord.create(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            outbound_record_id=outbound_record.id,
            stream_name=command.stream_name,
            idempotency_key=idempotency_key,
            trace_id=trace_id,
            correlation_id=command.correlation_id,
            failure_category=failure_cat.value,
            error_code=write_result.error_code,
            error_message=error_msg,
            response_status_code=write_result.response_status_code,
            attempt_count=outbound_record.attempt_number,
            request_body=outbound_record.request_body,
            request_s3_key=outbound_record.request_s3_key,
            response_body=resp_inline_body,
            response_s3_key=resp_s3_key,
        )

        async def _save_quarantine(uow: IpDataPlaneUnitOfWorkPort) -> None:
            await uow.quarantine_records.save(quarantine_record)

        save_res = await self._ledger.save_and_commit(
            outbound_record,
            shard_info=shard_info,
            extra_writes=_save_quarantine,
            expected_attempt_number=staged_attempt,
        )
        if save_res.is_err:
            return Result.fail(save_res.unwrap_err())
        if not save_res.unwrap():
            return self._fenced_delivery_error(outbound_record.id)

        logger.error(
            "outbound_delivery_quarantined",
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            outbound_record_id=outbound_record.id,
            quarantine_record_id=quarantine_record.id,
            idempotency_key=idempotency_key,
            failure_category=failure_cat.value,
            status_code=write_result.response_status_code,
            attempt_count=outbound_record.attempt_number,
            error_message=error_msg,
            trace_id=trace_id,
        )
        return Result.ok(
            DeliverOutboundRecordResponse(
                outbound_record_id=outbound_record.id,
                status=OutboundDispatchStatus.FAILED,
                trace_id=trace_id,
                idempotency_key=idempotency_key,
                record_id=write_result.record_id or (command.record_id or ""),
                destination_id=external_id,
                response_status_code=write_result.response_status_code,
                response_body=resp_inline_body,
                response_s3_key=resp_s3_key,
                duration_ms=write_result.duration_ms,
                was_deduplicated=False,
                was_token_refreshed=was_token_refreshed,
                was_quarantined=True,
                failure_category=failure_cat,
                error_code=write_result.error_code,
                error_message=error_msg,
            )
        )

    async def execute_batch(
        self,
        batch_command: DeliverOutboundBatchCommand,
    ) -> Result[DeliverOutboundBatchResponse, IpError]:
        """Executes a batch of outbound mutations with per-item idempotency isolation."""
        results: list[DeliverOutboundRecordResponse] = []
        delivered_count = 0
        deduplicated_count = 0
        retry_scheduled_count = 0
        failed_count = 0

        for idx, item in enumerate(batch_command.items):
            item_idem_key = item.idempotency_key
            if not item_idem_key and batch_command.batch_idempotency_prefix:
                item_idem_key = f"{batch_command.batch_idempotency_prefix}:{idx}"

            scoped_item = DeliverOutboundRecordCommand(
                tenant_id=batch_command.tenant_id,
                connection_id=batch_command.connection_id,
                stream_name=batch_command.stream_name,
                operation=item.operation,
                payload=item.payload,
                record_id=item.record_id,
                idempotency_key=item_idem_key,
                idempotency_header_name=item.idempotency_header_name,
                headers=item.headers,
                conflict_strategy=item.conflict_strategy,
                trace_id=item.trace_id,
                correlation_id=item.correlation_id,
                parent_trace_id=item.parent_trace_id,
                original_trace_id=item.original_trace_id,
                replay_count=item.replay_count,
                attempt_number=item.attempt_number,
                causation_depth=item.causation_depth,
                return_leg_stream_name=item.return_leg_stream_name,
            )
            res = await self.execute(scoped_item)
            if res.is_err or res.value is None:
                err = res.error or ConnectionNotFoundError.for_id(batch_command.connection_id)
                if batch_command.failure_policy is BatchFailurePolicy.CONTINUE_ALL:
                    failed_count += 1
                    results.append(
                        DeliverOutboundRecordResponse(
                            outbound_record_id="",
                            status=OutboundDispatchStatus.FAILED,
                            trace_id=scoped_item.trace_id or "",
                            idempotency_key=compute_deterministic_idempotency_key(scoped_item),
                            record_id=scoped_item.record_id or "",
                            destination_id=None,
                            response_status_code=err.http_status,
                            response_body=None,
                            response_s3_key=None,
                            duration_ms=0,
                            was_deduplicated=False,
                            failure_category=OutboundFailureCategory.TERMINAL,
                            error_code=err.code.value,
                            error_message=err.message,
                        )
                    )
                    continue
                return Result.fail(err)

            outcome = res.value
            results.append(outcome)
            if outcome.status is OutboundDispatchStatus.DELIVERED:
                delivered_count += 1
                if outcome.was_deduplicated:
                    deduplicated_count += 1
            elif outcome.status in (
                OutboundDispatchStatus.RETRY_SCHEDULED,
                OutboundDispatchStatus.RATE_LIMITED,
            ):
                retry_scheduled_count += 1
            else:
                failed_count += 1
                if batch_command.failure_policy is BatchFailurePolicy.HALT_ON_TERMINAL:
                    break

        return Result.ok(
            DeliverOutboundBatchResponse(
                total_count=len(batch_command.items),
                delivered_count=delivered_count,
                deduplicated_count=deduplicated_count,
                retry_scheduled_count=retry_scheduled_count,
                failed_count=failed_count,
                results=tuple(results),
            )
        )


__all__ = [
    "DeliverOutboundBatchCommand",
    "DeliverOutboundBatchResponse",
    "DeliverOutboundRecordCommand",
    "DeliverOutboundRecordResponse",
    "DeliverOutboundRecordUseCase",
    "compute_deterministic_idempotency_key",
]
