"""Test-only AuthZ fallback strategies for standalone HTTP router unit-test harnesses."""

from __future__ import annotations

import structlog
from fastapi import HTTPException, Request, status

from identity.domain.authorization import Capability
from identity.domain.identity_context import IdentityContext

logger = structlog.get_logger(__name__)


class StandaloneIdentityAuthzFallback:
    """Evaluates pre-resolved `IdentityContext` capabilities inside isolated unit-test harnesses."""

    def authorize(
        self,
        *,
        request: Request,
        identity: IdentityContext,
        required_capability: str,
    ) -> IdentityContext:
        if required_capability == Capability.PLATFORM_ADMIN.value:
            if not identity.is_platform_admin:
                logger.error(
                    "authz.denied.platform_admin_required",
                    path=request.url.path,
                    subject=identity.subject,
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Platform Administrator privileges required.",
                )
            return identity

        if identity.is_platform_admin:
            return identity

        if Capability.TENANT_ADMIN.value in identity.capabilities:
            return identity

        if required_capability not in identity.capabilities:
            logger.error(
                "authz.denied.missing_capability",
                path=request.url.path,
                tenant_id=identity.tenant_id,
                user_id=identity.subject,
                required_capability=required_capability,
                actual_capabilities=sorted(identity.capabilities),
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden. Missing required capability: {required_capability}",
            )

        return identity


__all__ = ["StandaloneIdentityAuthzFallback"]
