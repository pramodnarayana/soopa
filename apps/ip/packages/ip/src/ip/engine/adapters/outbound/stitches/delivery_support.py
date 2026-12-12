"""Shared credential resolution, connection guard, and ledger staging helpers for L5 adapters."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from database.router import DatabaseRouterPort
from ip.engine.application.use_cases.connections.token_manager_service import (
    GetValidCredentialsCommand,
    ResolvedConnectionCredentialsDTO,
    TokenManagerService,
)
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    StageOutboundIntentResult,
)
from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.dispatch.enums import FailureDisposition, TokenRefreshPolicy
from ip.engine.domain.exceptions import IpError, Result
from ip.engine.ports.outbound.handler_ports import (
    HandlerPortErrorCode,
    RetryablePortError,
    StitchBindingsView,
)
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.token_refresh_lock_port import (
    OAuth2TokenRefresherPort,
    TokenRefreshLockPort,
)
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort
from orchestration.domain.handler import HandlerExecutionScope
from security.ports.cipher_port import CipherPort
from seedwork.domain.types import JsonDict, JsonValue
from sqlalchemy.ext.asyncio import AsyncSession

ControlPlaneUowFromSession = Callable[[AsyncSession], IpControlPlaneUnitOfWorkPort]
ClockFn = Callable[[], datetime]


def utc_now() -> datetime:
    """Default wall-clock provider returning timezone-aware UTC timestamps."""
    return datetime.now(UTC)


def unwrap_staged_or_raise(
    staged_res: Result[StageOutboundIntentResult, IpError],
) -> StageOutboundIntentResult:
    """Unwraps a Phase-A staged ledger result or raises a typed retryable/terminal port error."""
    if staged_res.is_ok and staged_res.value is not None:
        return staged_res.value
    err = staged_res.unwrap_err()
    if err.disposition is FailureDisposition.RETRY:
        raise RetryablePortError(
            err.message,
            error_code=HandlerPortErrorCode.CONNECTION_ERROR,
        )
    raise ValueError(err.message)


class SharedRequestSequence:
    """Thread-safe monotonic request sequence shared across all clients in one HandlerPorts call."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0

    def next_seq(self) -> int:
        with self._lock:
            self._value += 1
            return self._value


def next_scoped_idempotency_key(
    scope: HandlerExecutionScope,
    seq: int,
    *,
    connection_id: str | None = None,
) -> str:
    """Derives a deterministic per-call idempotency key namespaced by connection and sequence."""
    base_key = scope.idempotency_key.strip() or f"{scope.run_id}:{scope.step_run_id}"
    conn_suffix = f":{connection_id.strip()}" if connection_id and connection_id.strip() else ""
    if seq == 1 and not conn_suffix:
        return base_key
    return f"{base_key}{conn_suffix}:{seq}"


def enforce_authorized_connection_binding(
    *,
    scope: HandlerExecutionScope,
    target_connection_id: str,
) -> None:
    """Ensures handlers only call connections authorized by StitchBindingsView or execution scope."""
    bindings = StitchBindingsView.from_context_metadata(scope.context_metadata)
    authorized = set(bindings.authorized_connection_ids())
    if scope.resource_scope_id and scope.resource_scope_id.strip():
        authorized.add(scope.resource_scope_id.strip())
    if authorized and target_connection_id not in authorized:
        raise ValueError(
            f"Connection '{target_connection_id}' is not bound on Stitch "
            f"'{bindings.stitch_id or scope.trigger_id or 'unknown'}'."
        )


def serialize_request_audit_payload(
    body: JsonValue | str | bytes | None,
) -> tuple[bytes, JsonDict | None]:
    """Serializes an arbitrary outbound request body into raw bytes and an audit JsonDict."""
    if body is None:
        return b"", None
    if isinstance(body, bytes):
        try:
            decoded = json.loads(body.decode("utf-8"))
            if isinstance(decoded, dict):
                return body, dict(decoded)
            return body, {"payload": decoded}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body, {"raw_text": body.decode("utf-8", errors="replace")}
    if isinstance(body, str):
        raw_bytes = body.encode("utf-8")
        try:
            decoded = json.loads(body)
            if isinstance(decoded, dict):
                return raw_bytes, dict(decoded)
            return raw_bytes, {"payload": decoded}
        except json.JSONDecodeError:
            return raw_bytes, {"raw_text": body}
    raw_bytes = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if isinstance(body, dict):
        return raw_bytes, dict(body)
    return raw_bytes, {"payload": body}


def enforce_synced_connection_guards(
    *,
    runtime_config_registry: IpRuntimeConfigRegistryPort | None,
    tenant_id: str,
    connection_id: str,
) -> None:
    """Rejects outbound delivery against disabled, deactivated, or unauthenticated connections."""
    if runtime_config_registry is None:
        return
    policy = runtime_config_registry.get_connection_policy(
        tenant_id=tenant_id,
        connection_id=connection_id,
    )
    if policy is not None and not policy.is_enabled:
        raise ValueError(f"Connection '{connection_id}' is disabled by ConnectionPolicy.")
    meta = runtime_config_registry.get_connection(
        tenant_id=tenant_id,
        connection_id=connection_id,
    )
    if meta is not None and meta.status is ConnectionStatus.DEACTIVATED:
        raise ValueError(f"Connection '{connection_id}' is deactivated.")
    if meta is not None and meta.status is ConnectionStatus.PENDING_AUTH:
        raise ValueError(f"Connection '{connection_id}' is pending authentication.")


class ConnectionCredentialsResolverPort(Protocol):
    """Port resolving and optionally rotating connection credentials for L5 delivery adapters."""

    async def resolve(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
        stale_access_token: str | None = None,
    ) -> ResolvedConnectionCredentialsDTO: ...


async def resolve_connection_credentials(
    *,
    tenant_id: str,
    connection_id: str,
    db_router: DatabaseRouterPort | None,
    cp_uow_factory: ControlPlaneUowFromSession | None,
    cipher: CipherPort | None,
    token_refresh_lock: TokenRefreshLockPort | None,
    token_refresher: OAuth2TokenRefresherPort | None,
    refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
    stale_access_token: str | None = None,
) -> ResolvedConnectionCredentialsDTO:
    """Resolves and optionally rotates connection credentials via Control Plane TokenManagerService."""
    if db_router is None or cp_uow_factory is None or cipher is None:
        raise ValueError(
            "Connection credential resolution requires db_router, cp_uow_factory, and cipher."
        )
    async with db_router.global_session_scope() as global_session:
        cp_uow = cp_uow_factory(global_session)
        token_mgr = TokenManagerService(
            control_plane_uow=cp_uow,
            cipher=cipher,
            lock_port=token_refresh_lock,
            token_refresher=token_refresher,
        )
        res = await token_mgr.get_valid_credentials(
            GetValidCredentialsCommand(
                tenant_id=tenant_id,
                connection_id=connection_id,
                refresh_policy=refresh_policy,
                stale_access_token=stale_access_token,
            )
        )
        if res.is_err or res.value is None:
            err = res.error
            if err is not None and err.disposition is FailureDisposition.RETRY:
                raise RetryablePortError(
                    err.message,
                    error_code=HandlerPortErrorCode.CONNECTION_ERROR,
                )
            raise ValueError(
                err.message
                if err is not None
                else f"Failed to resolve connection '{connection_id}'."
            )
        return res.value


class ControlPlaneCredentialsResolver:
    """Default Control-Plane-backed ConnectionCredentialsResolverPort implementation."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort | None,
        cp_uow_factory: ControlPlaneUowFromSession | None,
        cipher: CipherPort | None,
        token_refresh_lock: TokenRefreshLockPort | None,
        token_refresher: OAuth2TokenRefresherPort | None,
    ) -> None:
        self._db_router = db_router
        self._cp_uow_factory = cp_uow_factory
        self._cipher = cipher
        self._token_refresh_lock = token_refresh_lock
        self._token_refresher = token_refresher

    async def resolve(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        refresh_policy: TokenRefreshPolicy = TokenRefreshPolicy.PROACTIVE_IF_EXPIRING,
        stale_access_token: str | None = None,
    ) -> ResolvedConnectionCredentialsDTO:
        return await resolve_connection_credentials(
            tenant_id=tenant_id,
            connection_id=connection_id,
            db_router=self._db_router,
            cp_uow_factory=self._cp_uow_factory,
            cipher=self._cipher,
            token_refresh_lock=self._token_refresh_lock,
            token_refresher=self._token_refresher,
            refresh_policy=refresh_policy,
            stale_access_token=stale_access_token,
        )


__all__ = [
    "ClockFn",
    "ConnectionCredentialsResolverPort",
    "ControlPlaneCredentialsResolver",
    "ControlPlaneUowFromSession",
    "enforce_synced_connection_guards",
    "next_scoped_idempotency_key",
    "serialize_request_audit_payload",
    "unwrap_staged_or_raise",
    "utc_now",
]
