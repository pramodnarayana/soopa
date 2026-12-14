"""
Shell-level Authentication Middleware.

The authentication middleware for the unified Shell validates the Bearer token
once at the public entrypoint and populates ``request.state.identity``.

Architecture note:
  - The UCP package defines its own authentication middleware for standalone
    deployment scenarios. In the Modular Monolith, however, this middleware
    must live on the Shell so it intercepts ALL requests across core platform
    routers and every registered `LaunchableApiModule` plugin router.
  - This module re-exports the canonical Shell middleware implementations by
    reference so no authentication or tenant-context logic is duplicated.
  - Per-route capability checks (`RequireCapability` and domain guards) rely on
    the verified `request.state.identity` and `request.state.principal`
    attached by `AuthenticationMiddleware`.
"""

from unified_api.adapters.inbound.http.middleware.authentication import AuthenticationMiddleware
from unified_api.adapters.inbound.http.middleware.tenant_context import TenantContextMiddleware

__all__ = ["AuthenticationMiddleware", "TenantContextMiddleware"]
