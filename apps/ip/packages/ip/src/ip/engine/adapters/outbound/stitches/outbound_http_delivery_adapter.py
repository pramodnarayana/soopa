"""Layer-5 Outbound HTTP & DestinationConnectorPort delivery adapter backed by OutboundDeliveryLedgerService."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlsplit

import httpx
import structlog
from database.router import DatabaseRouterPort
from ip.engine.adapters.outbound.stitches.delivery_support import (
    ClockFn,
    ConnectionCredentialsResolverPort,
    ControlPlaneCredentialsResolver,
    ControlPlaneUowFromSession,
    SharedRequestSequence,
    enforce_authorized_connection_binding,
    enforce_synced_connection_guards,
    next_scoped_idempotency_key,
    serialize_request_audit_payload,
    unwrap_staged_or_raise,
    utc_now,
)
from ip.engine.adapters.outbound.stitches.sync_port_bridge import AsyncHttpClientPort
from ip.engine.application.use_cases.connections.token_manager_service import (
    ResolvedConnectionCredentialsDTO,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    NO_RETURN_LEG_POLICY,
    OutboundDeliveryLedgerService,
    RecordDeliveryTransportFailureCommand,
    RecordHttpDeliveryOutcomeCommand,
    ReturnLegEmissionPolicyPort,
    StageOutboundIntentCommand,
)
from ip.engine.domain.connection.enums import AuthType
from ip.engine.domain.constants import DEFAULT_IDEMPOTENCY_HEADER, DEFAULT_MAX_CAUSATION_DEPTH
from ip.engine.domain.dispatch.classifier import (
    parse_retry_after_seconds,
    redact_sensitive_query_params,
)
from ip.engine.domain.dispatch.enums import (
    HttpWriteOperation,
    OutboundFailureCategory,
    TokenRefreshPolicy,
)
from ip.engine.ports.outbound.auth_resolver_port import AuthStrategyResolverPort
from ip.engine.ports.outbound.connector_port import (
    DestinationConnectorPort,
    WriteRecordCommand,
    WriteResultDTO,
)
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPortErrorCode,
    RetryablePortError,
)
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.token_refresh_lock_port import (
    OAuth2TokenRefresherPort,
    TokenRefreshLockPort,
)
from orchestration.domain.handler import HandlerExecutionScope
from security.ports.cipher_port import CipherPort
from seedwork.domain.types import JsonDict, JsonValue
from shttp import HttpClient as AsyncShttpClient
from shttp import (
    HttpError,
    HttpRequestAuthenticator,
    HttpTimeoutError,
    SsrfSecurityError,
)

logger = structlog.get_logger(__name__)


def _build_safe_target_url(base_url: str, path: str) -> str:
    """Combines `base_url` with relative `path`, rejecting any scheme or host origin escape."""
    base_parts = urlsplit(base_url.strip())
    if base_parts.scheme not in ("http", "https") or not base_parts.netloc:
        raise ValueError(f"Configured base_url '{base_url}' must include http(s) scheme and host.")
    raw_path = path.strip()
    # Reject explicit scheme or protocol-relative paths before joining so credentials can never leak.
    if "://" in raw_path or raw_path.startswith("//"):
        raise ValueError(f"Target path '{path}' cannot override configured origin '{base_url}'.")
    joined = urljoin(base_url.rstrip("/") + "/", raw_path.lstrip("/"))
    joined_parts = urlsplit(joined)
    if joined_parts.scheme != base_parts.scheme or joined_parts.netloc != base_parts.netloc:
        raise ValueError(f"Target URL '{joined}' deviates from configured origin '{base_url}'.")
    return joined


def _extract_retry_after(
    headers: httpx.Headers, *, now: datetime | None = None
) -> timedelta | None:
    seconds = parse_retry_after_seconds({str(k): str(v) for k, v in headers.items()}, now=now)
    return timedelta(seconds=seconds) if seconds is not None else None


def _coerce_id_scalar(val: JsonValue) -> str | None:
    if isinstance(val, str) and val.strip():
        return val.strip()
    if isinstance(val, int) and not isinstance(val, bool):
        return str(val)
    return None


def _extract_external_id_from_body(
    parsed: JsonValue,
    *,
    response_id_path: str | None = None,
) -> str | None:
    """Extracts a destination record ID from parsed response JSON via explicit dotted path or defaults."""
    if response_id_path is not None and response_id_path.strip():
        current: JsonValue = parsed
        for segment in response_id_path.strip().split("."):
            if not isinstance(current, dict) or segment not in current:
                return None
            current = current[segment]
        return _coerce_id_scalar(current)
    if isinstance(parsed, dict):
        for key in ("id", "external_id", "destination_id", "job_id", "Id", "ID"):
            extracted = _coerce_id_scalar(parsed.get(key))
            if extracted is not None:
                return extracted
    return None


def _extract_external_id(
    response: httpx.Response,
    *,
    response_id_path: str | None = None,
) -> str | None:
    try:
        parsed: JsonValue = response.json()
    except ValueError:
        return None
    return _extract_external_id_from_body(parsed, response_id_path=response_id_path)


def _extract_causation_depth(payload: JsonDict | None) -> int:
    if payload is None:
        return 0
    raw = payload.get("causation_depth")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    return 0


def _extract_source_record_id(payload: JsonDict | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    raw = payload.get("source_id")
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def _parse_response_audit_payload(response: httpx.Response) -> tuple[bytes, JsonDict | None]:
    raw_bytes = response.content or b""
    if not raw_bytes:
        return b"", None
    try:
        parsed = response.json()
        if isinstance(parsed, dict):
            return raw_bytes, dict(parsed)
        return raw_bytes, {"payload": parsed}
    except (ValueError, UnicodeDecodeError):
        return raw_bytes, {"raw_text": raw_bytes.decode("utf-8", errors="replace")}


def _resolve_http_write_operation(method: str) -> str:
    upper = method.strip().upper()
    if upper in ("GET", "HEAD", "OPTIONS"):
        return HttpWriteOperation.READ.value
    if upper in ("PUT", "PATCH"):
        return HttpWriteOperation.UPSERT.value
    if upper == "DELETE":
        return HttpWriteOperation.DELETE.value
    return HttpWriteOperation.CREATE.value


def _split_http_body(
    body: JsonValue | str | bytes | None,
) -> tuple[bytes | None, JsonValue | None]:
    if isinstance(body, bytes):
        return body, None
    if isinstance(body, str):
        return body.encode("utf-8"), None
    if body is not None:
        return None, body
    return None, None


class OutboundHttpDeliveryAdapter(AsyncHttpClientPort):
    """Layer-5 outbound HTTP & DestinationConnectorPort delivery adapter.

    1. Phase A: Short-circuit DELIVERED duplicates, reuse existing row on retry, or commit IN_FLIGHT
       before opening external network I/O.
    2. Phase B: Execute authenticated HTTP delivery (or registered DestinationConnectorPort write
       when a target connection has no `base_url`) with origin pinning, idempotency header injection,
       and transparent OAuth2 401 rotation (zero DB connection held open).
    3. Phase C: Commit DELIVERED / RATE_LIMITED / FAILED via OutboundDeliveryLedgerService with
       tiered response storage, solution-controlled external ID extraction, and policy-governed
       return-leg ingestion.
    """

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        http_client: AsyncShttpClient,
        auth_resolver: AuthStrategyResolverPort[HttpRequestAuthenticator],
        ledger: OutboundDeliveryLedgerService,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None,
        db_router: DatabaseRouterPort | None,
        cp_uow_factory: ControlPlaneUowFromSession | None,
        cipher: CipherPort | None,
        token_refresh_lock: TokenRefreshLockPort | None,
        token_refresher: OAuth2TokenRefresherPort | None,
        credentials_resolver: ConnectionCredentialsResolverPort | None = None,
        connectors: Mapping[str, DestinationConnectorPort] | None = None,
        payload: JsonDict | None = None,
        max_causation_depth: int = DEFAULT_MAX_CAUSATION_DEPTH,
        return_leg_policy: ReturnLegEmissionPolicyPort = NO_RETURN_LEG_POLICY,
        allow_private_ips: bool = False,
        clock: ClockFn = utc_now,
        default_connection_id: str | None = None,
        request_sequence: SharedRequestSequence | None = None,
    ) -> None:
        self._scope = scope
        self._http_client = http_client
        self._auth_resolver = auth_resolver
        self._ledger = ledger
        self._runtime_config_registry = runtime_config_registry
        self._credentials_resolver: ConnectionCredentialsResolverPort = (
            credentials_resolver
            or ControlPlaneCredentialsResolver(
                db_router=db_router,
                cp_uow_factory=cp_uow_factory,
                cipher=cipher,
                token_refresh_lock=token_refresh_lock,
                token_refresher=token_refresher,
            )
        )
        self._connectors = connectors
        self._payload = payload
        self._max_causation_depth = max_causation_depth
        self._return_leg_policy = return_leg_policy
        self._allow_private_ips = allow_private_ips
        self._clock = clock
        self._default_connection_id = (
            default_connection_id.strip() if default_connection_id else None
        )
        self._request_sequence = request_sequence or SharedRequestSequence()

    def _resolve_idempotency_key(self, headers: dict[str, str], *, target_conn_id: str) -> str:
        for key, val in headers.items():
            if key.lower() == DEFAULT_IDEMPOTENCY_HEADER.lower() and val.strip():
                return val.strip()
        seq = self._request_sequence.next_seq()
        idempotency_key = next_scoped_idempotency_key(
            self._scope,
            seq,
            connection_id=target_conn_id if self._default_connection_id else None,
        )
        headers[DEFAULT_IDEMPOTENCY_HEADER] = idempotency_key
        return idempotency_key

    async def _send_authenticated_request(
        self,
        *,
        target_conn_id: str,
        resolved: ResolvedConnectionCredentialsDTO,
        method: str,
        target_url: str,
        audited_target_url: str,
        headers: dict[str, str],
        params: dict[str, str] | None,
        raw_content: bytes | None,
        json_payload: JsonValue | None,
    ) -> httpx.Response:
        authenticator = self._auth_resolver.resolve(
            resolved.auth_type,
            resolved.credentials,
            allow_private_ips=self._allow_private_ips,
        )
        req = httpx.Request(
            method=method.upper(),
            url=target_url,
            headers=dict(headers),
            params=params,
            content=raw_content,
            json=json_payload,
        )
        req = authenticator.authenticate_request(req)
        url_without_query = str(req.url).split("?")[0]
        effective_params = dict(req.url.params) if req.url.params else None
        try:
            return await self._http_client.request(
                method=req.method,
                url=url_without_query,
                headers=dict(req.headers),
                params=effective_params,
                content=req.content,
            )
        except SsrfSecurityError as exc:
            raise ValueError(
                f"SSRF security violation for connection '{target_conn_id}' "
                f"({audited_target_url}): {type(exc).__name__}"
            ) from exc
        except (HttpTimeoutError, httpx.TimeoutException) as exc:
            raise RetryablePortError(
                f"HTTP request to '{target_conn_id}' ({audited_target_url}) "
                f"timed out ({type(exc).__name__}).",
                error_code=HandlerPortErrorCode.TIMEOUT,
            ) from exc
        except (HttpError, httpx.HTTPError) as exc:
            raise RetryablePortError(
                f"HTTP transport error for '{target_conn_id}' ({audited_target_url}) "
                f"({type(exc).__name__}).",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            ) from exc

    async def _send_with_oauth_retry(
        self,
        *,
        target_conn_id: str,
        resolved: ResolvedConnectionCredentialsDTO,
        method: str,
        target_url: str,
        audited_target_url: str,
        headers: dict[str, str],
        params: dict[str, str] | None,
        raw_content: bytes | None,
        json_payload: JsonValue | None,
    ) -> httpx.Response:
        response = await self._send_authenticated_request(
            target_conn_id=target_conn_id,
            resolved=resolved,
            method=method,
            target_url=target_url,
            audited_target_url=audited_target_url,
            headers=headers,
            params=params,
            raw_content=raw_content,
            json_payload=json_payload,
        )
        if response.status_code != 401 or resolved.auth_type not in (
            AuthType.OAUTH2,
            AuthType.OAUTH2_CLIENT_CREDENTIALS,
        ):
            return response

        logger.warning(
            "outbound_http_delivery.oauth_token_rotated",
            tenant_id=self._scope.tenant_id,
            trace_id=self._scope.trace_id,
            connection_id=target_conn_id,
            http_method=method.upper(),
        )
        stale_token = str(resolved.credentials.get("access_token") or "")
        rotated = await self._credentials_resolver.resolve(
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
            refresh_policy=TokenRefreshPolicy.FORCE_ROTATION,
            stale_access_token=stale_token or None,
        )
        return await self._send_authenticated_request(
            target_conn_id=target_conn_id,
            resolved=rotated,
            method=method,
            target_url=target_url,
            audited_target_url=audited_target_url,
            headers=headers,
            params=params,
            raw_content=raw_content,
            json_payload=json_payload,
        )

    async def _write_connector_with_oauth_retry(
        self,
        *,
        target_conn_id: str,
        resolved: ResolvedConnectionCredentialsDTO,
        connector: DestinationConnectorPort,
        stream_name: str,
        write_cmd: WriteRecordCommand,
    ) -> WriteResultDTO:
        write_result = await connector.write_record(
            stream_name=stream_name,
            command=write_cmd,
            public_config=resolved.public_config,
            credentials=resolved.credentials,
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )
        if write_result.response_status_code != 401 or resolved.auth_type not in (
            AuthType.OAUTH2,
            AuthType.OAUTH2_CLIENT_CREDENTIALS,
        ):
            return write_result

        logger.warning(
            "outbound_connector_delivery.oauth_token_rotated",
            tenant_id=self._scope.tenant_id,
            trace_id=self._scope.trace_id,
            connection_id=target_conn_id,
            app_id=resolved.app_id,
        )
        stale_token = str(resolved.credentials.get("access_token") or "")
        rotated = await self._credentials_resolver.resolve(
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
            refresh_policy=TokenRefreshPolicy.FORCE_ROTATION,
            stale_access_token=stale_token or None,
        )
        return await connector.write_record(
            stream_name=stream_name,
            command=write_cmd,
            public_config=rotated.public_config,
            credentials=rotated.credentials,
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )

    async def _execute_connector_delivery(
        self,
        *,
        target_conn_id: str,
        resolved: ResolvedConnectionCredentialsDTO,
        connector: DestinationConnectorPort,
        method: str,
        path: str,
        body: JsonValue | str | bytes | None,
        headers: dict[str, str],
        response_id_path: str | None,
        causation_depth: int,
    ) -> DeliveryResult:
        stream_name = path.strip("/") or self._scope.handler_id
        operation = _resolve_http_write_operation(method)
        effective_headers = dict(headers)
        idempotency_key = self._resolve_idempotency_key(
            effective_headers, target_conn_id=target_conn_id
        )
        req_bytes, parsed_req_body = serialize_request_audit_payload(body)
        target_url = f"connector://{resolved.app_id}/{stream_name}"

        staged = unwrap_staged_or_raise(
            await self._ledger.stage_in_flight(
                StageOutboundIntentCommand(
                    tenant_id=self._scope.tenant_id,
                    connection_id=target_conn_id,
                    app_id=resolved.app_id,
                    stream_name=stream_name,
                    target_url=target_url,
                    http_method=method.upper(),
                    operation=operation,
                    trace_id=self._scope.trace_id,
                    correlation_id=self._scope.correlation_id,
                    idempotency_key=idempotency_key,
                    attempt_number=self._scope.retry_count + 1,
                    causation_depth=causation_depth,
                    request_headers=effective_headers,
                    request_bytes=req_bytes,
                    parsed_request_body=parsed_req_body,
                )
            )
        )
        if staged.short_circuited_delivery is not None:
            return staged.short_circuited_delivery

        source_record_id = _extract_source_record_id(self._payload)
        write_cmd = WriteRecordCommand(
            stream_name=stream_name,
            operation=operation,
            payload=dict(parsed_req_body or {}),
            record_id=source_record_id,
            idempotency_key=idempotency_key,
            headers=effective_headers,
            correlation_id=self._scope.correlation_id,
            attempt_number=self._scope.retry_count + 1,
            trace_id=self._scope.trace_id,
        )

        started_at = time.monotonic()
        try:
            write_result = await self._write_connector_with_oauth_retry(
                target_conn_id=target_conn_id,
                resolved=resolved,
                connector=connector,
                stream_name=stream_name,
                write_cmd=write_cmd,
            )
        except Exception as exc:
            duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
            logger.exception(
                "outbound_connector_delivery.transport_failed",
                tenant_id=self._scope.tenant_id,
                trace_id=self._scope.trace_id,
                connection_id=target_conn_id,
                app_id=resolved.app_id,
                outbound_record_id=staged.record.id,
                duration_ms=duration_ms,
            )
            failure_category = (
                OutboundFailureCategory.TRANSIENT
                if isinstance(exc, RetryablePortError)
                else OutboundFailureCategory.TERMINAL
            )
            await self._ledger.record_transport_failure_safe(
                RecordDeliveryTransportFailureCommand(
                    record=staged.record,
                    error_message=str(exc),
                    duration_ms=duration_ms,
                    failure_category=failure_category,
                    shard_info=staged.resolved_shard,
                )
            )
            raise

        duration_ms = (
            write_result.duration_ms
            if write_result.duration_ms is not None
            else max(0, int((time.monotonic() - started_at) * 1000))
        )
        status_code = (
            write_result.response_status_code
            if write_result.response_status_code is not None
            else (200 if write_result.success else 500)
        )
        parsed_resp_body: JsonDict | None = (
            dict(write_result.response_body) if write_result.response_body is not None else None
        )
        if not write_result.success and parsed_resp_body is None and write_result.error_message:
            parsed_resp_body = {"error": write_result.error_message}
        resp_bytes = (
            write_result.raw_response_bytes
            if write_result.raw_response_bytes is not None
            else (
                json.dumps(parsed_resp_body, separators=(",", ":"), sort_keys=True).encode("utf-8")
                if parsed_resp_body is not None
                else b""
            )
        )
        resp_headers = (
            {str(k): str(v) for k, v in write_result.response_headers.items()}
            if write_result.response_headers
            else {}
        )
        retry_after = (
            timedelta(seconds=write_result.retry_after_seconds)
            if write_result.retry_after_seconds is not None
            else None
        )
        if response_id_path is not None and response_id_path.strip():
            external_id = _extract_external_id_from_body(
                parsed_resp_body,
                response_id_path=response_id_path,
            )
        else:
            raw_dest_id = (write_result.destination_id or "").strip()
            external_id = raw_dest_id or _extract_external_id_from_body(parsed_resp_body)

        return await self._ledger.record_http_outcome(
            RecordHttpDeliveryOutcomeCommand(
                record=staged.record,
                target_url=write_result.target_url or target_url,
                status_code=status_code,
                response_headers=resp_headers,
                response_bytes=resp_bytes,
                parsed_response_body=parsed_resp_body,
                duration_ms=duration_ms,
                external_record_id=external_id,
                retry_after=retry_after,
                shard_info=staged.resolved_shard,
                return_leg_policy=self._return_leg_policy,
                source_record_id=source_record_id,
                max_causation_depth=self._max_causation_depth,
            )
        )

    async def _execute_request(
        self,
        *,
        method: str,
        path: str,
        body: JsonValue | str | bytes | None,
        headers: dict[str, str],
        params: dict[str, str] | None,
        connection_id: str | None,
        response_id_path: str | None = None,
    ) -> DeliveryResult:
        target_conn_id = (
            connection_id or self._default_connection_id or self._scope.resource_scope_id or ""
        ).strip()
        if not target_conn_id:
            raise ValueError(
                "OutboundHttpDelivery requires a target connection_id on scope or request."
            )

        enforce_authorized_connection_binding(
            scope=self._scope,
            target_connection_id=target_conn_id,
        )
        enforce_synced_connection_guards(
            runtime_config_registry=self._runtime_config_registry,
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )

        resolved = await self._credentials_resolver.resolve(
            tenant_id=self._scope.tenant_id,
            connection_id=target_conn_id,
        )
        causation_depth = _extract_causation_depth(self._payload)
        base_url = str(
            resolved.public_config.get("base_url") or resolved.public_config.get("endpoint") or ""
        ).strip()
        if not base_url:
            connector = (
                self._connectors.get(resolved.app_id) if self._connectors is not None else None
            )
            if connector is not None:
                return await self._execute_connector_delivery(
                    target_conn_id=target_conn_id,
                    resolved=resolved,
                    connector=connector,
                    method=method,
                    path=path,
                    body=body,
                    headers=headers,
                    response_id_path=response_id_path,
                    causation_depth=causation_depth,
                )
            raise ValueError(f"Connection '{target_conn_id}' has no configured base_url.")
        target_url = _build_safe_target_url(base_url, path)
        audited_target_url = redact_sensitive_query_params(target_url, params)

        effective_headers = dict(headers)
        idempotency_key = self._resolve_idempotency_key(
            effective_headers, target_conn_id=target_conn_id
        )
        raw_content, json_payload = _split_http_body(body)
        req_bytes, parsed_req_body = serialize_request_audit_payload(body)
        stream_name = path.strip("/") or self._scope.handler_id
        operation = _resolve_http_write_operation(method)

        # Phase A: Short TX #1 — idempotency short-circuit, retry reuse, or fresh IN_FLIGHT intent.
        staged = unwrap_staged_or_raise(
            await self._ledger.stage_in_flight(
                StageOutboundIntentCommand(
                    tenant_id=self._scope.tenant_id,
                    connection_id=target_conn_id,
                    app_id=resolved.app_id,
                    stream_name=stream_name,
                    target_url=audited_target_url,
                    http_method=method.upper(),
                    operation=operation,
                    trace_id=self._scope.trace_id,
                    correlation_id=self._scope.correlation_id,
                    idempotency_key=idempotency_key,
                    attempt_number=self._scope.retry_count + 1,
                    causation_depth=causation_depth,
                    request_headers=effective_headers,
                    request_bytes=req_bytes,
                    parsed_request_body=parsed_req_body,
                )
            )
        )
        if staged.short_circuited_delivery is not None:
            return staged.short_circuited_delivery

        # Phase B: External HTTP delivery with zero DB transaction held open.
        started_at = time.monotonic()
        try:
            response = await self._send_with_oauth_retry(
                target_conn_id=target_conn_id,
                resolved=resolved,
                method=method,
                target_url=target_url,
                audited_target_url=audited_target_url,
                headers=effective_headers,
                params=params,
                raw_content=raw_content,
                json_payload=json_payload,
            )
        except Exception as exc:
            duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
            logger.exception(
                "outbound_http_delivery.transport_failed",
                tenant_id=self._scope.tenant_id,
                trace_id=self._scope.trace_id,
                connection_id=target_conn_id,
                outbound_record_id=staged.record.id,
                duration_ms=duration_ms,
            )
            failure_category = (
                OutboundFailureCategory.TRANSIENT
                if isinstance(exc, RetryablePortError)
                else OutboundFailureCategory.TERMINAL
            )
            await self._ledger.record_transport_failure_safe(
                RecordDeliveryTransportFailureCommand(
                    record=staged.record,
                    error_message=str(exc),
                    duration_ms=duration_ms,
                    failure_category=failure_category,
                    shard_info=staged.resolved_shard,
                )
            )
            raise

        # Phase C: Short TX #2 — persist received HTTP response and final delivery status.
        duration_ms = max(0, int((time.monotonic() - started_at) * 1000))
        resp_bytes, parsed_resp_body = _parse_response_audit_payload(response)
        req_id = response.headers.get("X-Request-Id") or response.headers.get("x-request-id")
        external_id = _extract_external_id(response, response_id_path=response_id_path)
        return await self._ledger.record_http_outcome(
            RecordHttpDeliveryOutcomeCommand(
                record=staged.record,
                target_url=audited_target_url,
                status_code=response.status_code,
                response_headers={str(k): str(v) for k, v in response.headers.items()},
                response_bytes=resp_bytes,
                parsed_response_body=parsed_resp_body,
                duration_ms=duration_ms,
                external_record_id=external_id,
                retry_after=_extract_retry_after(response.headers, now=self._clock()),
                request_id=req_id,
                shard_info=staged.resolved_shard,
                return_leg_policy=self._return_leg_policy,
                source_record_id=_extract_source_record_id(self._payload),
                max_causation_depth=self._max_causation_depth,
            )
        )

    async def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult:
        return await self._execute_request(
            method="POST",
            path=path,
            body=body,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            params=None,
            connection_id=None,
            response_id_path=response_id_path,
        )

    async def send(self, request: JsonDict) -> DeliveryResult:
        method = str(request.get("method", "POST"))
        path = str(request.get("path", "/"))
        raw_headers = request.get("headers")
        headers = (
            {str(k): str(v) for k, v in raw_headers.items()}
            if isinstance(raw_headers, dict)
            else {}
        )
        raw_params = request.get("params")
        params = (
            {str(k): str(v) for k, v in raw_params.items()}
            if isinstance(raw_params, dict)
            else None
        )
        raw_conn = request.get("connection_id")
        conn_id = raw_conn.strip() if isinstance(raw_conn, str) and raw_conn.strip() else None
        raw_id_path = request.get("response_id_path")
        response_id_path = (
            raw_id_path.strip() if isinstance(raw_id_path, str) and raw_id_path.strip() else None
        )
        return await self._execute_request(
            method=method,
            path=path,
            body=request.get("body"),
            headers=headers,
            params=params,
            connection_id=conn_id,
            response_id_path=response_id_path,
        )


__all__ = [
    "OutboundHttpDeliveryAdapter",
]
