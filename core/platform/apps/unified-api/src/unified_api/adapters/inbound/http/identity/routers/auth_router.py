"""Authentication & Home Realm Discovery (HRD) HTTP Router."""

from __future__ import annotations

import structlog
from database.provider import DatabaseProvider
from fastapi import APIRouter, HTTPException, Request, status
from identity.application.resolve_home_realm_use_case import ResolveHomeRealmCommand
from identity.domain.constants import MFA_AMR_VALUES
from identity.domain.exceptions import IdentityError, IdentityErrorCode
from identity.domain.identity_context import IdentityContext
from pydantic import BaseModel, Field

from unified_api.bootstrap.identity_authz import IdentityAuthzRuntime

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["Auth"])

_EMAIL_REGEX = r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$"


class AuthMeResponse(BaseModel):
    authenticated: bool
    subject: str | None = None
    email: str | None = None
    name: str | None = None
    tenantId: str | None = None
    idpRealm: str | None = None
    isPlatformAdmin: bool | None = None
    mfaVerified: bool | None = None
    capabilities: list[str] | None = None
    authorizedTenants: list[str] | None = None
    subscribedApps: list[str] | None = None
    errorCode: str | None = None
    errorMessage: str | None = None


class HrdRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=_EMAIL_REGEX)


class HrdResponse(BaseModel):
    """Minimal public HRD response required for OAuth 2.1 redirect (zero internal tenant IDs)."""

    realm: str
    issuer: str
    clientId: str
    requireSso: bool
    ssoProvider: str | None = None
    loginHint: str | None = None


def _extract_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").strip()
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


@router.post("/hrd", response_model=HrdResponse)
async def home_realm_discovery(payload: HrdRequest, request: Request) -> HrdResponse:
    """Public Home Realm Discovery (HRD) HTTP adapter delegating to Composition Root Use Case."""
    try:
        authz_runtime: IdentityAuthzRuntime | None = request.app.state.identity_authz
    except AttributeError:
        authz_runtime = None

    if authz_runtime is None:
        logger.error("auth_hrd_runtime_uninitialized")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity discovery service is unavailable.",
        )

    client_ip = _extract_client_ip(request)
    allowed, retry_after = authz_runtime.hrd_rate_limiter.check_and_record(client_ip)
    if not allowed:
        logger.error("auth_hrd_rate_limited", client_ip=client_ip, retry_after=retry_after)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many sign-in discovery requests. Please wait and try again.",
            headers={"Retry-After": str(retry_after)},
        )

    decision = authz_runtime.home_realm_use_case.execute(
        ResolveHomeRealmCommand(email=payload.email)
    )
    return HrdResponse(
        realm=decision.realm,
        issuer=decision.issuer,
        clientId=decision.client_id,
        requireSso=decision.require_sso,
        ssoProvider=decision.sso_provider,
        loginHint=decision.login_hint,
    )


async def _resolve_authorized_tenant_id(
    *,
    request: Request,
    identity: IdentityContext,
    authz_runtime: IdentityAuthzRuntime | None,
    db_provider: DatabaseProvider | None,
) -> str | None:
    requested_tid = request.headers.get("x-tenant-id")
    if not requested_tid or not requested_tid.strip():
        return identity.tenant_id

    cleaned_tid = requested_tid.strip()
    canonical_tid = str(identity.tenant_mapping.get(cleaned_tid, cleaned_tid))
    has_access = (
        identity.is_platform_admin
        or cleaned_tid in identity.authorized_tenants
        or canonical_tid in identity.authorized_tenants
    )
    if not has_access and authz_runtime is not None and db_provider is not None:
        async with db_provider.session() as session:
            has_access = await authz_runtime.has_hierarchical_tenant_access(
                session=session,
                user_id=identity.subject,
                target_tenant_id=canonical_tid,
            )
    if not has_access:
        logger.error(
            "auth_me_cross_tenant_denied",
            subject=identity.subject,
            requested_tenant_id=canonical_tid,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized for requested tenant context.",
        )
    return canonical_tid


@router.get("/me", response_model=AuthMeResponse)
async def get_me(request: Request) -> AuthMeResponse:
    """Return the authenticated user's IdP-agnostic IdentityContext, capabilities, and subscribed apps."""
    try:
        identity: IdentityContext | None = request.state.identity
    except AttributeError:
        identity = None
    try:
        middleware_auth_error: IdentityError | None = request.state.auth_error
    except AttributeError:
        middleware_auth_error = None

    if not identity:
        effective_err = middleware_auth_error or IdentityError(
            code=IdentityErrorCode.MISSING_TOKEN,
            message="Missing bearer token.",
        )
        if middleware_auth_error is None:
            logger.error(
                "auth_me_unauthenticated",
                error_code=effective_err.code.value,
                has_authorization_header=bool(request.headers.get("authorization")),
            )
        return AuthMeResponse(
            authenticated=False,
            errorCode=effective_err.code.value,
            errorMessage=effective_err.message,
        )

    subscribed_apps: list[str] = []
    try:
        db_provider = request.app.state.db_provider
        authz_runtime = request.app.state.identity_authz
    except AttributeError:
        db_provider = None
        authz_runtime = None

    active_tenant_id = await _resolve_authorized_tenant_id(
        request=request,
        identity=identity,
        authz_runtime=authz_runtime,
        db_provider=db_provider,
    )

    if active_tenant_id and authz_runtime is not None:
        cached_apps = await authz_runtime.principal_cache.get_enabled_apps(active_tenant_id)
        if cached_apps is not None:
            subscribed_apps = sorted(cached_apps)
        elif db_provider is not None:
            async with db_provider.session() as session:
                entitlements = authz_runtime.build_entitlements(session)
                apps = await entitlements.get_enabled_app_slugs(tenant_id=active_tenant_id)
                await authz_runtime.principal_cache.set_enabled_apps(active_tenant_id, apps)
                subscribed_apps = sorted(apps)

    raw_amr = identity.claims.get("amr")
    amr_values = (
        {str(item).lower() for item in raw_amr}
        if isinstance(raw_amr, (list, tuple, set))
        else set()
    )
    mfa_verified = bool(amr_values & MFA_AMR_VALUES)

    raw_realm = identity.claims.get("owner") or identity.claims.get("idp_realm")
    idp_realm = str(raw_realm) if isinstance(raw_realm, str) and raw_realm else None

    config_error = identity.diagnose_account_configuration(active_tenant_id)
    # Emit a structured error here only when AuthenticationMiddleware did not already record it
    # (prevents duplicate ERROR logs per request in production observability).
    if config_error is not None and middleware_auth_error is None:
        raw_issuer = identity.claims.get("iss")
        logger.error(
            "auth_me_account_configuration_error",
            error_code=config_error.code.value,
            subject=identity.subject,
            idp_issuer=raw_issuer.strip().rstrip("/") if isinstance(raw_issuer, str) else None,
            idp_realm=idp_realm,
            email=str(identity.claims.get("email")) if identity.claims.get("email") else None,
            detail=config_error.message,
        )

    return AuthMeResponse(
        authenticated=True,
        subject=identity.subject,
        email=str(identity.claims.get("email")) if identity.claims.get("email") else None,
        name=str(identity.claims.get("name")) if identity.claims.get("name") else None,
        tenantId=active_tenant_id,
        idpRealm=idp_realm,
        isPlatformAdmin=identity.is_platform_admin,
        mfaVerified=mfa_verified,
        capabilities=sorted(list(identity.capabilities)),
        authorizedTenants=sorted(list(identity.authorized_tenants)),
        subscribedApps=subscribed_apps,
        errorCode=config_error.code.value if config_error is not None else None,
        errorMessage=config_error.message if config_error is not None else None,
    )
