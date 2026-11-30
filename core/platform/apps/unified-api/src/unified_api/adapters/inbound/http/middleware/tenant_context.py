from __future__ import annotations

from dataclasses import dataclass

import structlog
from database.provider import DatabaseProvider
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from identity.domain.identity_context import PLATFORM_TENANT_ID, IdentityContext
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.routing import Match, Mount, Router
from starlette.types import ASGIApp, Scope

from unified_api.bootstrap.identity_authz import IdentityAuthzRuntime

logger = structlog.get_logger(__name__)

# Paths that require a valid authentication token, but inherently DO NOT have a Tenant ID context.
# Used for exact-match routes like profile discovery or global platform management.
_TENANT_EXEMPT_PATHS: frozenset[str] = frozenset(
    {
        "/api/v1/auth/me",
        "/api/v1/auth/hrd",
        "/api/v1/tenants",  # GET all tenants, POST create tenant
        "/api/v1/tenants/roles",  # GET all global roles
        "/api/v1/apps",  # GET all global apps
    }
)

# Route prefixes that are platform-level administrative endpoints without tenant scoping.
_TENANT_EXEMPT_PREFIXES: tuple[str, ...] = (
    "/api/v1/as2/",
    "/api/v1/edi-tools/",
    "/api/v1/endpoints",
    "/api/v1/internal/",
)


@dataclass(frozen=True)
class _RouteTenantParams:
    tenant_id: str | None = None
    tenant_slug: str | None = None


class TenantContextMiddleware(BaseHTTPMiddleware):
    """
    ASGI Middleware: Resolves the active Tenant ID for the request and validates
    that the authenticated IdentityContext is authorized to access it.

    This runs after the AuthenticationMiddleware. It extracts the tenant context
    from the x-tenant-id header (for Gateway UI requests) or from the IdentityContext
    directly (for M2M API Keys), and sets `request.state.tenant_id`.
    """

    def __init__(
        self,
        app: ASGIApp,
        public_paths: frozenset[str],
        tenant_exempt_paths: frozenset[str] | None = None,
    ) -> None:
        super().__init__(app)
        self.public_paths = public_paths
        self.tenant_exempt_paths = tenant_exempt_paths or frozenset()

    def _extract_route_tenant_params(self, router: ASGIApp, scope: Scope) -> _RouteTenantParams:
        """
        Recursively traverses the FastAPI/Starlette routing tree to resolve the route
        for the current request and extract `tenant_id` or `tenant_slug` path parameters
        without hardcoding URL path string manipulation.
        """
        if not isinstance(router, Router):
            return _RouteTenantParams()

        for route in router.routes:
            match, child_scope = route.matches(scope)
            if match == Match.FULL:
                if isinstance(route, Mount):
                    merged_scope: Scope = dict(scope)
                    merged_scope.update(child_scope)
                    return self._extract_route_tenant_params(route.app, merged_scope)
                path_params = child_scope.get("path_params")
                if isinstance(path_params, dict):
                    raw_tid = path_params.get("tenant_id")
                    raw_slug = path_params.get("tenant_slug")
                    return _RouteTenantParams(
                        tenant_id=raw_tid if isinstance(raw_tid, str) else None,
                        tenant_slug=raw_slug if isinstance(raw_slug, str) else None,
                    )
                return _RouteTenantParams()
        return _RouteTenantParams()

    def _extract_tenant_id_from_route(self, router: ASGIApp, scope: Scope) -> str | None:
        """Extracts the `tenant_id` path parameter from the matched Starlette route."""
        return self._extract_route_tenant_params(router, scope).tenant_id

    @staticmethod
    def _resolve_identity(request: Request) -> IdentityContext | None:
        scoped_identity = request.scope.get("identity")
        if isinstance(scoped_identity, IdentityContext):
            return scoped_identity
        scope_state = request.scope.get("state")
        if isinstance(scope_state, dict):
            state_identity = scope_state.get("identity")
            if isinstance(state_identity, IdentityContext):
                return state_identity
        return None

    @staticmethod
    async def _has_hierarchical_access(
        *,
        request: Request,
        user_id: str,
        target_tenant_id: str,
    ) -> bool:
        try:
            authz_runtime: IdentityAuthzRuntime | None = request.app.state.identity_authz
            db_provider: DatabaseProvider | None = request.app.state.db_provider
        except AttributeError:
            return False
        if authz_runtime is None or db_provider is None:
            return False
        async with db_provider.session() as session:
            return await authz_runtime.has_hierarchical_tenant_access(
                session=session,
                user_id=user_id,
                target_tenant_id=target_tenant_id,
            )

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request.state.tenant_id = None

        if request.url.path in self.public_paths:
            return await call_next(request)

        # Retrieve the IdentityContext populated by AuthenticationMiddleware
        identity = self._resolve_identity(request)
        if identity is None:
            # If no identity exists, either it failed authentication (and was ignored to let a guard catch it),
            # or it's a completely unauthenticated route. We don't enforce tenant context here if there's no identity.
            return await call_next(request)

        # 1. Resolve Active Tenant ID
        # Path parameter (extracted dynamically from the routing tree) is authoritative when present.
        # Reject conflicting header/query tenant overrides to prevent cross-tenant privilege confusion.
        # Header (x-tenant-id) is injected by API Gateway for UI requests without a tenant path param.
        # Query parameter (tenant_id) is used as a fallback for EventSource (SSE) which cannot send headers.
        # IdentityContext (identity.tenant_id) is the primary fallback for M2M API requests.

        route_params = self._extract_route_tenant_params(request.app.router, request.scope)
        header_tid = request.headers.get("x-tenant-id")
        query_tid = request.query_params.get("tenant_id")

        if route_params.tenant_id and (
            (header_tid and header_tid != route_params.tenant_id)
            or (query_tid and query_tid != route_params.tenant_id)
        ):
            logger.error(
                "tenant_context_conflicting_tenant_id",
                path=request.url.path,
                route_tenant_id=route_params.tenant_id,
                header_tenant_id=header_tid,
                query_tenant_id=query_tid,
            )
            return JSONResponse(
                status_code=400,
                content={"detail": "Conflicting tenant_id between path and header/query."},
            )

        active_tenant_id = route_params.tenant_id or header_tid or query_tid or identity.tenant_id

        is_platform_admin = identity.is_platform_admin

        # For platform administrators performing global platform management where no specific
        # tenant is targeted in the path, query, or headers, default to the Sentinel Platform Tenant.
        if not active_tenant_id and is_platform_admin:
            active_tenant_id = PLATFORM_TENANT_ID

        # Always set it on state so we never throw AttributeError later
        request.state.tenant_id = active_tenant_id

        # ONLY exempt exact-match or prefix-matched routes that inherently lack a tenant context
        normalized_path = request.url.path.rstrip("/")
        is_exempt = normalized_path in self.tenant_exempt_paths or any(
            normalized_path.startswith(prefix) for prefix in _TENANT_EXEMPT_PREFIXES
        )

        if not active_tenant_id:
            if is_exempt or route_params.tenant_slug is not None:
                return await call_next(request)
            logger.error(
                "tenant_context_missing_tenant_id",
                path=request.url.path,
                is_exempt=is_exempt,
            )
            return JSONResponse(
                status_code=400,
                content={"detail": "Tenant ID missing from request."},
            )

        # 2. Validate Authorization (direct membership or L1-cached ltree subtree inheritance)
        canonical_target = str(identity.tenant_mapping.get(active_tenant_id, active_tenant_id))
        has_direct_access = (
            active_tenant_id in identity.authorized_tenants
            or canonical_target in identity.authorized_tenants
        )
        if not is_platform_admin and not has_direct_access and not is_exempt:
            has_inherited_access = await self._has_hierarchical_access(
                request=request,
                user_id=identity.subject,
                target_tenant_id=canonical_target,
            )
            if not has_inherited_access:
                logger.error(
                    "tenant_context_unauthorized_tenant",
                    identity_subject=identity.subject,
                    active_tenant_id=active_tenant_id,
                )
                return JSONResponse(
                    status_code=403,
                    content={
                        "detail": f"Token does not grant access to tenant {active_tenant_id}."
                    },
                )

        # 3. Inject Context
        logger.debug(
            "tenant_context_resolved",
            active_tenant_id=active_tenant_id,
        )

        return await call_next(request)
