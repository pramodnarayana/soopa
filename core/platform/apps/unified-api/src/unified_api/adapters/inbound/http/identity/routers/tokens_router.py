from collections.abc import Callable
from typing import Annotated

from dependency_injector.wiring import Provide, inject
from fastapi import APIRouter, Depends, status
from identity.domain.api_token import ApiToken
from identity.domain.authorization import Capability
from identity.domain.identity_context import IdentityContext
from sqlalchemy.ext.asyncio import AsyncSession
from ucp.application.use_cases.api_tokens import (
    CreateApiTokenUseCase,
    DeleteApiTokenUseCase,
    ListApiTokensUseCase,
    ListGrantableTokenScopesUseCase,
    UpdateApiTokenUseCase,
)
from ucp.application.use_cases.api_tokens.create_api_token_use_case import CreateApiTokenCommand
from ucp.application.use_cases.api_tokens.list_grantable_token_scopes_use_case import (
    GrantableTokenScopeDTO,
    ListGrantableTokenScopesQuery,
)
from ucp.application.use_cases.api_tokens.update_api_token_use_case import UpdateApiTokenCommand
from ucp.bootstrap.container import Container
from ucp.bootstrap.dependencies import get_db_session

from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability
from unified_api.adapters.inbound.http.guards.tenant_auth_guard import require_tenant_member
from unified_api.adapters.inbound.http.identity.dtos.api_token_dtos import (
    ApiTokenCreatedResponse,
    ApiTokenResponse,
    ApiTokenScopeOptionResponse,
    CreateApiTokenRequest,
    UpdateApiTokenRequest,
)
from unified_api.adapters.inbound.http.ucp.error_mapper import raise_http_for_ucp_error

# This is mounted under /tenants/{tenant_id}/tokens, but we define the prefix at include_router
router = APIRouter(tags=["API Tokens"])


def _to_api_token_response(token: ApiToken) -> ApiTokenResponse:
    return ApiTokenResponse(
        id=token.id,
        name=token.name,
        client_id=token.client_id,
        scopes=list(token.scopes),
        active=token.active,
        last_used_at=token.last_used_at,
        expires_at=token.expires_at,
        created_at=token.created_at,
    )


def _to_scope_option_response(dto: GrantableTokenScopeDTO) -> ApiTokenScopeOptionResponse:
    return ApiTokenScopeOptionResponse(
        code=dto.code,
        domain=dto.domain,
        resource=dto.resource,
        action=dto.action,
        display_name=dto.display_name,
        description=dto.description,
        is_sensitive=dto.is_sensitive,
    )


def _extract_caller_authority_inputs(
    tenant_id: str,
    context: IdentityContext,
) -> tuple[frozenset[str], bool, str | None]:
    """
    Extract caller capability inputs for tenant-scoped grant ceiling evaluation.

    Only forwards `context.capabilities` directly when `context.tenant_id == tenant_id`
    (preventing cross-tenant capability leakage for multi-tenant users); the use case
    always resolves authoritative per-tenant roles from `uow.role_repo` using `caller_user_id`.
    """
    is_platform_admin = (
        context.is_platform_admin or Capability.PLATFORM_ADMIN.value in context.capabilities
    )
    same_tenant_caps = (
        frozenset(context.capabilities) if context.tenant_id == tenant_id else frozenset()
    )
    return same_tenant_caps, is_platform_admin, context.subject


@router.get(
    "/scopes",
    response_model=list[ApiTokenScopeOptionResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(RequireCapability(Capability.API_KEYS_READ))],
)
@inject
async def list_grantable_token_scopes(
    tenant_id: str,
    context: Annotated[IdentityContext, Depends(require_tenant_member)],
    session: AsyncSession = Depends(get_db_session),
    use_case_factory: Callable[..., ListGrantableTokenScopesUseCase] = Depends(
        Provide[Container.list_grantable_token_scopes_use_case.provider]
    ),
) -> list[ApiTokenScopeOptionResponse]:
    """
    Lists the authoritative machine-eligible API token scopes grantable for this tenant
    and caller (filtered by `machine_allowed`, active tenant app subscriptions, and
    the caller's privilege ceiling).
    """
    caller_caps, is_admin_caller, caller_user_id = _extract_caller_authority_inputs(
        tenant_id, context
    )
    use_case: ListGrantableTokenScopesUseCase = use_case_factory(uow__session=session)
    options = await use_case.execute(
        ListGrantableTokenScopesQuery(
            tenant_id=tenant_id,
            caller_capabilities=caller_caps,
            is_admin_caller=is_admin_caller,
            caller_user_id=caller_user_id,
        )
    )
    return [_to_scope_option_response(option) for option in options]


@router.get(
    "",
    response_model=list[ApiTokenResponse],
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(RequireCapability(Capability.API_KEYS_READ))],
)
@inject
async def list_tokens(
    tenant_id: str,
    context: Annotated[IdentityContext, Depends(require_tenant_member)],
    session: AsyncSession = Depends(get_db_session),
    use_case_factory: Callable[..., ListApiTokensUseCase] = Depends(
        Provide[Container.list_api_tokens_use_case.provider]
    ),
) -> list[ApiTokenResponse]:
    """Lists all active and inactive API tokens for the tenant."""
    del context
    use_case: ListApiTokensUseCase = use_case_factory(uow__session=session)
    tokens = await use_case.execute(tenant_id)
    return [_to_api_token_response(token) for token in tokens]


@router.post(
    "",
    response_model=ApiTokenCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(RequireCapability(Capability.API_KEYS_WRITE))],
)
@inject
async def create_token(
    tenant_id: str,
    request: CreateApiTokenRequest,
    context: Annotated[IdentityContext, Depends(require_tenant_member)],
    session: AsyncSession = Depends(get_db_session),
    use_case_factory: Callable[..., CreateApiTokenUseCase] = Depends(
        Provide[Container.create_api_token_use_case.provider]
    ),
) -> ApiTokenCreatedResponse:
    """
    Creates a new API Token.
    The raw secret is only returned ONCE in this response.
    """
    caller_caps, is_admin_caller, caller_user_id = _extract_caller_authority_inputs(
        tenant_id, context
    )
    use_case: CreateApiTokenUseCase = use_case_factory(uow__session=session)
    command = CreateApiTokenCommand(
        name=request.name,
        scopes=tuple(request.scopes) if request.scopes is not None else None,
        expires_at=request.expires_at,
        caller_capabilities=caller_caps,
        is_admin_caller=is_admin_caller,
        caller_user_id=caller_user_id,
    )
    res = await use_case.execute(tenant_id, command)
    if res.is_err:
        raise_http_for_ucp_error(res.unwrap_err())
    result = res.unwrap()
    return ApiTokenCreatedResponse(
        id=result.id,
        name=result.name,
        client_id=result.client_id,
        scopes=list(result.scopes),
        active=result.active,
        last_used_at=result.last_used_at,
        expires_at=result.expires_at,
        created_at=result.created_at,
        token=result.token,
    )


@router.patch(
    "/{token_id}",
    response_model=ApiTokenResponse,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(RequireCapability(Capability.API_KEYS_WRITE))],
)
@inject
async def update_token(
    tenant_id: str,
    token_id: str,
    request: UpdateApiTokenRequest,
    context: Annotated[IdentityContext, Depends(require_tenant_member)],
    session: AsyncSession = Depends(get_db_session),
    use_case_factory: Callable[..., UpdateApiTokenUseCase] = Depends(
        Provide[Container.update_api_token_use_case.provider]
    ),
) -> ApiTokenResponse:
    """Updates token metadata (name, active status, or capability scopes)."""
    caller_caps, is_admin_caller, caller_user_id = _extract_caller_authority_inputs(
        tenant_id, context
    )
    use_case: UpdateApiTokenUseCase = use_case_factory(uow__session=session)
    command = UpdateApiTokenCommand(
        name=request.name,
        active=request.active,
        scopes=tuple(request.scopes) if request.scopes is not None else None,
        caller_capabilities=caller_caps,
        is_admin_caller=is_admin_caller,
        caller_user_id=caller_user_id,
    )
    res = await use_case.execute(token_id, tenant_id, command)
    if res.is_err:
        raise_http_for_ucp_error(res.unwrap_err())
    return _to_api_token_response(res.unwrap())


@router.delete(
    "/{token_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(RequireCapability(Capability.API_KEYS_WRITE))],
)
@inject
async def delete_token(
    tenant_id: str,
    token_id: str,
    context: Annotated[IdentityContext, Depends(require_tenant_member)],
    session: AsyncSession = Depends(get_db_session),
    use_case_factory: Callable[..., DeleteApiTokenUseCase] = Depends(
        Provide[Container.delete_api_token_use_case.provider]
    ),
) -> None:
    """Permanently deletes an API token."""
    del context
    use_case: DeleteApiTokenUseCase = use_case_factory(uow__session=session)
    res = await use_case.execute(token_id, tenant_id)
    if res.is_err:
        raise_http_for_ucp_error(res.unwrap_err())
