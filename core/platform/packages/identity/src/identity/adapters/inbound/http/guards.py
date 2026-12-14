"""Shared FastAPI HTTP authorization guards and request-context extractors."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from typing import NoReturn, Protocol, TypeVar, runtime_checkable

import structlog
from fastapi import HTTPException, Request, status

from identity.adapters.inbound.http.require_authorization import (
    ResourceResolver,
    http_status_for_authz_reason,
)
from identity.domain.authorization import Capability
from identity.domain.constants import AuthzReasonCode, CoreControlPlaneAppSlug
from identity.domain.dtos import AuthzDecision, AuthzRequest, PrincipalContext
from identity.domain.identity_context import PLATFORM_TENANT_ID, IdentityContext
from identity.ports.outbound.authorization_engine_port import AuthzRuntimePort

logger = structlog.get_logger(__name__)

_SessionT_co = TypeVar("_SessionT_co", covariant=True)
_SessionT = TypeVar("_SessionT")


class SessionProviderPort(Protocol[_SessionT_co]):
    """Minimal session-provider contract required by HTTP authorization guards."""

    def session(self) -> AbstractAsyncContextManager[_SessionT_co]: ...


@runtime_checkable
class AuthzFallbackStrategyPort(Protocol):
    """Explicit strategy invoked only in standalone harnesses without a host 4-Layer PDP runtime."""

    def authorize(
        self,
        *,
        request: Request,
        identity: IdentityContext,
        required_capability: str,
    ) -> IdentityContext: ...


def resolve_authz_fallback_strategy(request: Request) -> AuthzFallbackStrategyPort | None:
    """Return an explicitly registered standalone AuthZ fallback strategy, or `None` to fail closed."""
    scoped_strategy = request.scope.get("authz_fallback_strategy")
    if isinstance(scoped_strategy, AuthzFallbackStrategyPort):
        return scoped_strategy
    try:
        app = request.app
    except KeyError:
        return None
    try:
        strategy: object = app.state.authz_fallback_strategy
    except AttributeError:
        return None
    return strategy if isinstance(strategy, AuthzFallbackStrategyPort) else None


def _raise_pdp_unavailable(event: str, *, path: str, **fields: object) -> NoReturn:
    logger.error(event, path=path, **fields)
    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={
            "code": "AUTHZ_UNAVAILABLE",
            "obligations": [],
        },
    )


def resolve_identity(request: Request) -> IdentityContext | None:
    """Return the verified `IdentityContext` attached by perimeter auth middleware."""
    try:
        identity: IdentityContext | None = request.state.identity
    except AttributeError:
        identity = None
    if identity is not None:
        return identity
    scoped_identity = request.scope.get("identity")
    return scoped_identity if isinstance(scoped_identity, IdentityContext) else None


def resolve_principal(request: Request) -> PrincipalContext | None:
    """Return the immutable `PrincipalContext` attached by perimeter auth middleware."""
    try:
        principal: object = request.state.principal
    except AttributeError:
        principal = None
    if isinstance(principal, PrincipalContext):
        return principal
    scoped_principal = request.scope.get("principal")
    return scoped_principal if isinstance(scoped_principal, PrincipalContext) else None


def resolve_runtime_and_db(
    request: Request,
) -> tuple[AuthzRuntimePort[object] | None, SessionProviderPort[object] | None]:
    """Return `(identity_authz, db_provider)` attached to the host FastAPI `app.state`."""
    try:
        app = request.app
    except KeyError:
        return None, None
    try:
        authz_runtime: AuthzRuntimePort[object] | None = app.state.identity_authz
    except AttributeError:
        authz_runtime = None
    try:
        db_provider: SessionProviderPort[object] | None = app.state.db_provider
    except AttributeError:
        db_provider = None
    return authz_runtime, db_provider


def _resolve_target_tenant_id(
    request: Request,
    identity: IdentityContext,
    required_capability: str,
) -> str | None:
    if required_capability == Capability.PLATFORM_ADMIN.value:
        return PLATFORM_TENANT_ID

    try:
        ucp_tid: object = request.state.ucp_tenant_id
    except AttributeError:
        ucp_tid = None
    if isinstance(ucp_tid, str) and ucp_tid.strip():
        return ucp_tid.strip()

    raw_path_tid = request.path_params.get("tenant_id")
    if isinstance(raw_path_tid, str) and raw_path_tid.strip():
        cleaned = raw_path_tid.strip()
        return str(identity.tenant_mapping.get(cleaned, cleaned))

    header_tid = request.headers.get("x-tenant-id")
    if header_tid and header_tid.strip():
        cleaned = header_tid.strip()
        return str(identity.tenant_mapping.get(cleaned, cleaned))

    try:
        state_tid: object = request.state.tenant_id
    except AttributeError:
        state_tid = None
    if isinstance(state_tid, str) and state_tid.strip():
        cleaned = state_tid.strip()
        return str(identity.tenant_mapping.get(cleaned, cleaned))

    if identity.tenant_id:
        return str(identity.tenant_mapping.get(identity.tenant_id, identity.tenant_id))

    if identity.is_platform_admin:
        return PLATFORM_TENANT_ID
    return None


def _raise_for_denied_decision(decision: AuthzDecision) -> None:
    status_code = http_status_for_authz_reason(decision.reason_code)
    headers = (
        {"WWW-Authenticate": "Bearer"} if status_code == status.HTTP_401_UNAUTHORIZED else None
    )
    raise HTTPException(
        status_code=status_code,
        detail={
            "code": decision.reason_code.value,
            "obligations": [ob.value for ob in decision.obligations],
        },
        headers=headers,
    )


class RequireCapability:
    """
    FastAPI dependency enforcing PBAC / ABAC / ReBAC / Hierarchical authorization
    through the 4-Layer Local PDP (`AuthzRuntimePort`).

    Usage:
        @router.get("/invoices", dependencies=[Depends(RequireCapability(Capability.INVOICES_READ))])
    """

    def __init__(
        self,
        required_capability: str,
        *,
        app_slug: str = CoreControlPlaneAppSlug.UCP.value,
        resource_resolver: ResourceResolver | None = None,
    ) -> None:
        self.required_capability = str(required_capability)
        self.app_slug = str(app_slug)
        self._resource_resolver = resource_resolver

    async def __call__(self, request: Request) -> IdentityContext:
        identity = resolve_identity(request)
        if identity is None:
            logger.error("authz.denied.unauthenticated", path=request.url.path)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Not authenticated",
                headers={"WWW-Authenticate": "Bearer"},
            )

        authz_runtime, db_provider = resolve_runtime_and_db(request)
        principal = resolve_principal(request)
        if authz_runtime is not None:
            if db_provider is None or principal is None:
                _raise_pdp_unavailable(
                    "authz.pdp.runtime_incomplete",
                    path=request.url.path,
                    required_capability=self.required_capability,
                    has_db_provider=db_provider is not None,
                    has_principal=principal is not None,
                )
            return await self._evaluate_via_local_pdp(
                request=request,
                identity=identity,
                principal=principal,
                authz_runtime=authz_runtime,
                db_provider=db_provider,
            )

        fallback_strategy = resolve_authz_fallback_strategy(request)
        if fallback_strategy is None:
            _raise_pdp_unavailable(
                "authz.pdp.runtime_missing",
                path=request.url.path,
                required_capability=self.required_capability,
            )

        logger.debug(
            "authz.guard.standalone_fallback",
            path=request.url.path,
            required_capability=self.required_capability,
        )
        return fallback_strategy.authorize(
            request=request,
            identity=identity,
            required_capability=self.required_capability,
        )

    async def _evaluate_via_local_pdp(
        self,
        *,
        request: Request,
        identity: IdentityContext,
        principal: PrincipalContext,
        authz_runtime: AuthzRuntimePort[_SessionT],
        db_provider: SessionProviderPort[_SessionT],
    ) -> IdentityContext:
        target_tenant_id = _resolve_target_tenant_id(request, identity, self.required_capability)
        if not target_tenant_id:
            logger.error(
                "authz.denied.missing_tenant_id",
                path=request.url.path,
                user_id=principal.user_id,
                required_capability=self.required_capability,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": AuthzReasonCode.DENIED_TENANT_NOT_FOUND.value, "obligations": []},
            )

        resource = (
            await self._resource_resolver(request) if self._resource_resolver is not None else None
        )
        client_ip = request.client.host if request.client is not None else None

        async with db_provider.session() as session:
            engine = authz_runtime.build_engine(session)
            decision = await engine.evaluate(
                AuthzRequest(
                    principal=principal,
                    app_slug=self.app_slug,
                    action=self.required_capability,
                    tenant_id=target_tenant_id,
                    resource=resource,
                    client_ip=client_ip,
                )
            )
            if (
                not decision.is_allowed
                and decision.reason_code == AuthzReasonCode.DENIED_TENANT_NOT_FOUND
                and self.required_capability != Capability.PLATFORM_ADMIN.value
            ):
                platform_decision = await engine.evaluate(
                    AuthzRequest(
                        principal=principal,
                        app_slug=CoreControlPlaneAppSlug.PLATFORM.value,
                        action=Capability.PLATFORM_ADMIN.value,
                        tenant_id=PLATFORM_TENANT_ID,
                        client_ip=client_ip,
                    )
                )
                if platform_decision.is_allowed:
                    return identity

        if not decision.is_allowed:
            _raise_for_denied_decision(decision)

        return identity


_PLATFORM_ADMIN_GUARD = RequireCapability(
    Capability.PLATFORM_ADMIN,
    app_slug=CoreControlPlaneAppSlug.PLATFORM.value,
)


async def require_platform_admin(
    request: Request,
) -> IdentityContext:
    """
    FastAPI dependency enforcing Platform Administrator privileges.

    Delegates fail-closed to the 4-Layer Local PDP whenever `identity_authz` is
    attached to `app.state`. When no PDP runtime is present, fails closed `503`
    unless an explicit `AuthzFallbackStrategyPort` is registered on request/app state.
    """
    identity = resolve_identity(request)
    if identity is None:
        logger.error("authz.denied.platform_unauthenticated", path=request.url.path)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="PLATFORM_GUARD_AUTH_REQUIRED",
            headers={"WWW-Authenticate": "Bearer"},
        )

    authz_runtime, _ = resolve_runtime_and_db(request)
    if authz_runtime is not None:
        return await _PLATFORM_ADMIN_GUARD(request)

    fallback_strategy = resolve_authz_fallback_strategy(request)
    if fallback_strategy is None:
        _raise_pdp_unavailable("authz.pdp.runtime_missing", path=request.url.path)

    return fallback_strategy.authorize(
        request=request,
        identity=identity,
        required_capability=Capability.PLATFORM_ADMIN.value,
    )


__all__ = [
    "AuthzFallbackStrategyPort",
    "RequireCapability",
    "SessionProviderPort",
    "require_platform_admin",
    "resolve_authz_fallback_strategy",
    "resolve_identity",
    "resolve_principal",
    "resolve_runtime_and_db",
]
