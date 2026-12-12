"""IP HandlerRegistry translating plain Python developer functions onto orchestration.HandlerSpec."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import timedelta

from ip.engine.application.use_cases.stitch.gem_dependency_coordinator import (
    format_gem_wait_key,
)
from ip.engine.domain.stitch.blueprint import (
    BlueprintManifest,
    BlueprintStepSpec,
    BlueprintVisibility,
    ProcessingLane,
)
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPortErrorCode,
    HandlerPortsFactory,
    HandlerReturnValue,
    HandlerTag,
    IpHandlerBinding,
    IpHandlerRegistrarPort,
    RetryablePortError,
    RetryLater,
    StitchBindingsView,
    WaitForGem,
    resolve_gem_source_connection_id,
)
from orchestration.domain.constants import StepFailureCode
from orchestration.domain.exceptions import DagValidationError, Result
from orchestration.domain.handler import (
    HandlerCompleted,
    HandlerExecutionScope,
    HandlerOutcome,
    HandlerPriority,
    HandlerRetryableFailure,
    HandlerSkipped,
    HandlerSpec,
    HandlerTerminalFailure,
    HandlerWaitDependency,
)
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from seedwork.domain.types import JsonDict, JsonValue

_SAFE_ERROR_METADATA_KEYS: frozenset[str] = frozenset(
    {"request_id", "error_code", "trace_id", "retry_after", "provider_code"}
)
_SENSITIVE_METADATA_SUBSTRINGS: tuple[str, ...] = (
    "secret",
    "token",
    "password",
    "passwd",
    "authorization",
    "cookie",
    "credential",
    "api_key",
    "apikey",
    "private_key",
    "client_secret",
    "signature",
)
_MAX_SUCCESS_METADATA_KEYS = 32
_MAX_METADATA_STR_LEN = 256


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(marker in lowered for marker in _SENSITIVE_METADATA_SUBSTRINGS)


def _sanitize_scalar(value: JsonValue) -> JsonValue | None:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:_MAX_METADATA_STR_LEN]
    return None


def _summarize_safe_metadata(metadata: JsonDict, *, allow_success_keys: bool = False) -> JsonDict:
    if not allow_success_keys:
        return {k: v for k, v in metadata.items() if k in _SAFE_ERROR_METADATA_KEYS}
    sanitized: JsonDict = {}
    for key, raw_val in metadata.items():
        if len(sanitized) >= _MAX_SUCCESS_METADATA_KEYS:
            break
        if _is_sensitive_key(key):
            continue
        scalar = _sanitize_scalar(raw_val)
        if scalar is not None or raw_val is None:
            sanitized[key] = scalar
    return sanitized


def _parse_failure_code(
    raw: HandlerPortErrorCode | str,
    *,
    default: StepFailureCode,
) -> StepFailureCode:
    code_str = raw.value if isinstance(raw, HandlerPortErrorCode) else raw
    try:
        return StepFailureCode(code_str)
    except ValueError:
        return default


def _translate_delivery_result(value: DeliveryResult) -> HandlerOutcome:
    safe_err_meta = _summarize_safe_metadata(value.metadata, allow_success_keys=False)
    if value.status_code == 429:
        return HandlerRetryableFailure(
            error_code=StepFailureCode.RATE_LIMITED,
            message=f"Downstream rate limited (HTTP 429): {safe_err_meta}",
            retry_after=value.retry_after,
        )
    if value.status_code == 408 or value.status_code >= 500:
        return HandlerRetryableFailure(
            error_code=StepFailureCode.UPSTREAM_5XX,
            message=f"Downstream transient failure (HTTP {value.status_code}): {safe_err_meta}",
            retry_after=value.retry_after,
        )
    if 200 <= value.status_code < 300:
        safe_ok_meta = _summarize_safe_metadata(value.metadata, allow_success_keys=True)
        output: JsonDict = {
            "external_id": value.external_id,
            "status_code": value.status_code,
            "metadata": safe_ok_meta,
        }
        if value.connection_id:
            output["connection_id"] = value.connection_id
        return HandlerCompleted(
            output=output,
            external_id=value.external_id,
        )
    return HandlerTerminalFailure(
        error_code=StepFailureCode.UPSTREAM_4XX,
        message=f"Downstream rejected request (HTTP {value.status_code}): {safe_err_meta}",
    )


def _translate_handler_return(
    value: HandlerReturnValue,
    payload: JsonDict,
    scope: HandlerExecutionScope,
) -> HandlerOutcome:
    if value is None:
        return HandlerSkipped(reason="handler_returned_none")
    if isinstance(value, DeliveryResult):
        return _translate_delivery_result(value)
    if isinstance(value, WaitForGem):
        bindings = StitchBindingsView.from_context_metadata(scope.context_metadata)
        dest_conn = (
            value.dest_connection_id
            or scope.resource_scope_id
            or bindings.connection_id("destination")
            or ""
        ).strip()
        source_conn = resolve_gem_source_connection_id(value.source_connection_id, payload)
        if not dest_conn or not source_conn:
            return HandlerTerminalFailure(
                error_code=StepFailureCode.VALIDATION_REJECTED,
                message=(
                    "WaitForGem requires non-empty source_connection_id and dest_connection_id."
                ),
            )
        return HandlerWaitDependency(
            wait_key=format_gem_wait_key(value.entity, source_conn, value.source_id, dest_conn),
            timeout=value.timeout,
            reason=f"Waiting for GEM {value.entity}:{source_conn}:{value.source_id}",
        )
    if isinstance(value, RetryLater):
        return HandlerRetryableFailure(
            error_code=_parse_failure_code(value.error_code, default=StepFailureCode.UPSTREAM_5XX),
            message=value.message,
            retry_after=value.retry_after,
        )
    return HandlerCompleted(output=dict(value))


class IpHandlerRegistry(IpHandlerRegistrarPort, BlueprintRegistryPort):
    """IP registry bridging plain sync Python handlers to orchestration and exposing BlueprintManifests."""

    def __init__(
        self,
        *,
        registry: HandlerRegistryPort,
        ports_factory: HandlerPortsFactory,
    ) -> None:
        self._registry = registry
        self._ports_factory = ports_factory
        self._manifests: dict[str, BlueprintManifest] = {}

    def register(
        self,
        handler_id: str,
        fn: IpHandlerBinding,
        *,
        name: str,
        description: str = "",
        priority: HandlerPriority = HandlerPriority.REALTIME,
        timeout: timedelta = timedelta(minutes=2),
        tags: Sequence[HandlerTag] = (),
        manifest: BlueprintManifest | None = None,
    ) -> Result[HandlerSpec, DagValidationError]:
        async def _bound(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
            # Build sync port bridges on the main asyncio loop thread before offloading fn().
            ports = self._ports_factory(scope, payload)
            try:
                raw_result = await asyncio.to_thread(fn, payload, ports)
            except RetryablePortError as exc:
                return HandlerRetryableFailure(
                    error_code=_parse_failure_code(
                        exc.error_code,
                        default=StepFailureCode.UPSTREAM_5XX,
                    ),
                    message=str(exc),
                    retry_after=exc.retry_after,
                )
            except (ValueError, TypeError) as exc:
                return HandlerTerminalFailure(
                    error_code=StepFailureCode.VALIDATION_REJECTED,
                    message=str(exc),
                )
            except (ConnectionError, OSError) as exc:
                return HandlerRetryableFailure(
                    error_code=StepFailureCode.CONNECTION_ERROR,
                    message=f"Transient transport error in handler '{scope.handler_id}': {exc}",
                )
            return _translate_handler_return(raw_result, payload, scope)

        tag_values: tuple[str, ...] = tuple(tag.value for tag in tags)
        spec = HandlerSpec(
            id=handler_id,
            name=name,
            description=description,
            fn=_bound,
            priority=priority,
            timeout=timeout,
            tags=tag_values,
        )
        reg_res = self._registry.register(spec)
        if reg_res.is_ok:
            resolved_manifest = manifest or BlueprintManifest(
                id=handler_id,
                name=name,
                description=description,
                visibility=BlueprintVisibility.INTERNAL,
                processing_lane=(
                    ProcessingLane.GEAR_2_BATCH_COLUMNAR
                    if priority is HandlerPriority.BULK
                    else ProcessingLane.GEAR_1_TRANSACTIONAL
                ),
                steps=(
                    BlueprintStepSpec(
                        step_id="execute",
                        label=name,
                        handler_id=handler_id,
                        description=description,
                    ),
                ),
                tags=tag_values,
            )
            self._manifests[resolved_manifest.id] = resolved_manifest
        return reg_res

    def list_handlers(self) -> tuple[HandlerSpec, ...]:
        return self._registry.list_handlers()

    def list_public(self) -> tuple[BlueprintManifest, ...]:
        return tuple(
            m for m in self._manifests.values() if m.visibility is BlueprintVisibility.PUBLIC
        )

    def get_public(self, blueprint_id: str) -> BlueprintManifest | None:
        manifest = self._manifests.get(blueprint_id)
        if manifest is None or manifest.visibility is not BlueprintVisibility.PUBLIC:
            return None
        return manifest

    def get_any(self, blueprint_id: str) -> BlueprintManifest | None:
        return self._manifests.get(blueprint_id)


__all__ = [
    "HandlerPortsFactory",
    "IpHandlerBinding",
    "IpHandlerRegistry",
]
