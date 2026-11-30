"""Zero-monkeypatch full-stack HTTP tests exercising the real M2M AuthN -> 4-Layer Local PDP pipeline."""

from __future__ import annotations

import contextlib
import hashlib
import secrets
from collections.abc import AsyncIterator, Callable, Sequence
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from edi.domain.enums import EDI_CONFIG_APP_ID
from fastapi import Depends, FastAPI
from identity.adapters.outbound.cache.in_memory_global_authz_catalog import (
    InMemoryGlobalAuthzCatalog,
)
from identity.adapters.outbound.cache.l1_lru_principal_cache import L1LruPrincipalCache
from identity.application.authorize_use_case import HybridLocalAuthorizationEngine
from identity.domain.api_token import ApiToken
from identity.domain.authorization import Capability, CapabilityDescriptor
from identity.domain.constants import (
    AuthzReasonCode,
    TenantIsolationMode,
    TenantTierType,
)
from identity.domain.dtos import (
    PrincipalSnapshotDTO,
    RoleDefinitionDTO,
    TenantNodeDTO,
)
from identity.domain.identity_context import M2M_API_KEY_PREFIX, IdentityContext
from identity.ports.outbound.authorization_engine_port import AuthorizationEnginePort
from identity.ports.outbound.tenant_entitlement_port import TenantEntitlementPort
from identity.ports.outbound.tenant_hierarchy_port import AuthzDirectoryPort
from seedwork.constants import LifecycleStatus
from ucp.application.use_cases.api_tokens.create_api_token_use_case import (
    CreateApiTokenCommand,
    CreateApiTokenUseCase,
)
from ucp.application.use_cases.api_tokens.list_grantable_token_scopes_use_case import (
    ListGrantableTokenScopesQuery,
    ListGrantableTokenScopesUseCase,
)
from ucp.application.use_cases.authenticators.api_key_strategy import ApiKeyStrategy
from ucp.bootstrap.dependencies import get_db_session
from ucp.testing.fakes import DummyApiTokenRepository, FakeUcpUnitOfWork

from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability
from unified_api.adapters.inbound.http.guards.tenant_auth_guard import require_tenant_member
from unified_api.adapters.inbound.http.identity.dtos.api_token_dtos import (
    ApiTokenCreatedResponse,
    ApiTokenScopeOptionResponse,
    CreateApiTokenRequest,
)
from unified_api.adapters.inbound.http.identity.routers.tokens_router import (
    _extract_caller_authority_inputs,
    _to_scope_option_response,
)
from unified_api.adapters.inbound.http.middleware.authentication import AuthenticationMiddleware
from unified_api.adapters.inbound.http.middleware.tenant_context import TenantContextMiddleware
from unified_api.adapters.inbound.http.ucp.error_mapper import raise_http_for_ucp_error

TENANT_ID = "iam_ten_m2m_pipeline"
OTHER_TENANT_ID = "iam_ten_other_org"


class _InMemoryAuthzDirectory(AuthzDirectoryPort):
    def __init__(self, tenants: dict[str, TenantNodeDTO]) -> None:
        self._tenants = tenants

    async def get_principal_snapshot(self, *, user_id: str) -> PrincipalSnapshotDTO | None:
        del user_id
        return None

    async def get_tenant_ancestor_chain(self, *, tenant_id: str) -> tuple[TenantNodeDTO, ...]:
        node = self._tenants.get(tenant_id)
        return (node,) if node is not None else ()

    async def get_roles_by_ids(self, *, role_ids: Sequence[str]) -> dict[str, RoleDefinitionDTO]:
        del role_ids
        return {}


class _InMemoryEntitlements(TenantEntitlementPort):
    def __init__(self, enabled_apps: frozenset[str]) -> None:
        self._enabled_apps = enabled_apps

    async def get_enabled_app_slugs(self, *, tenant_id: str) -> frozenset[str]:
        del tenant_id
        return self._enabled_apps

    async def is_app_enabled(self, *, tenant_id: str, app_slug: str) -> bool:
        del tenant_id
        return app_slug.strip().lower() in self._enabled_apps


class _DummySessionContext:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object,
    ) -> None:
        del exc_type, exc_val, exc_tb


class _InMemoryDbProvider:
    def session(self) -> _DummySessionContext:
        return _DummySessionContext()


class _InMemoryAuthzRuntime:
    def __init__(
        self,
        *,
        catalog: InMemoryGlobalAuthzCatalog,
        directory: AuthzDirectoryPort,
        entitlements: TenantEntitlementPort,
    ) -> None:
        self.global_catalog = catalog
        self.principal_cache = L1LruPrincipalCache(max_principals=128, ttl_seconds=60.0)
        self._directory = directory
        self._entitlements = entitlements

    def build_engine(self, session: object) -> AuthorizationEnginePort:
        del session
        return HybridLocalAuthorizationEngine(
            directory=self._directory,
            global_catalog=self.global_catalog,
            entitlements=self._entitlements,
            cache=self.principal_cache,
        )

    async def has_hierarchical_tenant_access(
        self,
        *,
        session: object,
        user_id: str,
        target_tenant_id: str,
    ) -> bool:
        del session
        engine = HybridLocalAuthorizationEngine(
            directory=self._directory,
            global_catalog=self.global_catalog,
            entitlements=self._entitlements,
            cache=self.principal_cache,
        )
        return await engine.has_active_tenant_access(
            user_id=user_id,
            target_tenant_id=target_tenant_id,
        )


def _build_full_stack_m2m_app(
    *,
    scopes: tuple[str, ...],
    enabled_apps: frozenset[str] = frozenset({EDI_CONFIG_APP_ID}),
    tamper_stored_scopes: tuple[str, ...] | None = None,
) -> tuple[FastAPI, str, ApiToken, DummyApiTokenRepository]:
    token_repo = DummyApiTokenRepository()
    client_id = f"cli_{secrets.token_hex(8)}"
    raw_secret = f"sec_{secrets.token_hex(16)}"
    raw_bearer = f"{M2M_API_KEY_PREFIX}{client_id}.{raw_secret}"
    secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

    token = ApiToken.create(
        tenant_id=TENANT_ID,
        name="ERP Outbound Integration",
        client_id=client_id,
        secret_hash=secret_hash,
        scopes=scopes,
    ).unwrap()
    if tamper_stored_scopes is not None:
        token.scopes = tamper_stored_scopes
    token_repo.tokens.append(token)

    catalog = InMemoryGlobalAuthzCatalog(
        capabilities=(
            CapabilityDescriptor(
                code=Capability.EDI_TRANSACTIONS_WRITE.value,
                domain="edi",
                resource="transactions",
                action="write",
                display_name="EDI Transactions Write",
                description="Send outbound EDI JSON messages.",
                is_sensitive=True,
                machine_allowed=True,
            ),
            CapabilityDescriptor(
                code=Capability.EDI_TRANSACTIONS_READ.value,
                domain="edi",
                resource="transactions",
                action="read",
                display_name="EDI Transactions Read",
                description="Read EDI transactions.",
                machine_allowed=True,
            ),
            CapabilityDescriptor(
                code=Capability.API_KEYS_READ.value,
                domain="identity",
                resource="api_keys",
                action="read",
                display_name="View API Keys",
                description="Inspect API keys.",
                machine_allowed=False,
            ),
        )
    )
    valid_after = datetime.now(UTC) - timedelta(hours=1)
    directory = _InMemoryAuthzDirectory(
        tenants={
            TENANT_ID: TenantNodeDTO(
                id=TENANT_ID,
                parent_tenant_id=None,
                hierarchy_path=TENANT_ID,
                tier_type=TenantTierType.ORGANIZATION,
                isolation_mode=TenantIsolationMode.POOLED_REALM,
                status=LifecycleStatus.ACTIVE.value,
                block_parent_inheritance=False,
                tokens_valid_after=valid_after,
            ),
            OTHER_TENANT_ID: TenantNodeDTO(
                id=OTHER_TENANT_ID,
                parent_tenant_id=None,
                hierarchy_path=OTHER_TENANT_ID,
                tier_type=TenantTierType.ORGANIZATION,
                isolation_mode=TenantIsolationMode.POOLED_REALM,
                status=LifecycleStatus.ACTIVE.value,
                block_parent_inheritance=False,
                tokens_valid_after=valid_after,
            ),
        }
    )
    runtime = _InMemoryAuthzRuntime(
        catalog=catalog,
        directory=directory,
        entitlements=_InMemoryEntitlements(enabled_apps),
    )

    @contextlib.asynccontextmanager
    async def token_repo_factory() -> AsyncIterator[DummyApiTokenRepository]:
        yield token_repo

    app = FastAPI()
    app.state.db_provider = _InMemoryDbProvider()
    app.state.identity_authz = runtime
    app.add_middleware(TenantContextMiddleware, public_paths=frozenset())
    app.add_middleware(
        AuthenticationMiddleware,
        strategies=[ApiKeyStrategy(token_repo_factory=token_repo_factory)],
        public_paths=frozenset(),
    )

    @app.post(
        "/api/v1/edi_json",
        status_code=202,
        dependencies=[
            Depends(
                RequireCapability(
                    Capability.EDI_TRANSACTIONS_WRITE,
                    app_slug=EDI_CONFIG_APP_ID,
                )
            )
        ],
    )
    async def submit_edi_json() -> dict[str, str]:
        return {"status": "accepted"}

    @app.get(
        "/api/v1/tenants/{tenant_id}/tokens",
        dependencies=[Depends(RequireCapability(Capability.API_KEYS_READ))],
    )
    async def list_tokens_stub(tenant_id: str) -> dict[str, str]:
        return {"tenant_id": tenant_id}

    return app, raw_bearer, token, token_repo


@pytest.mark.asyncio
async def test_m2m_http_pipeline_allows_edi_json_with_write_scope_and_records_usage() -> None:
    app, raw_bearer, token, _ = _build_full_stack_m2m_app(
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,)
    )
    assert token.last_used_at is None

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        res = await client.post(
            "/api/v1/edi_json",
            headers={"Authorization": f"Bearer {raw_bearer}"},
        )

    assert res.status_code == 202
    assert res.json() == {"status": "accepted"}
    assert token.last_used_at is not None


@pytest.mark.asyncio
async def test_m2m_http_pipeline_denies_edi_json_without_write_scope() -> None:
    app, raw_bearer, _, _ = _build_full_stack_m2m_app(
        scopes=(Capability.EDI_TRANSACTIONS_READ.value,)
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        res = await client.post(
            "/api/v1/edi_json",
            headers={"Authorization": f"Bearer {raw_bearer}"},
        )

    assert res.status_code == 403
    assert res.json()["detail"]["code"] == AuthzReasonCode.DENIED_MISSING_CAPABILITY.value


@pytest.mark.asyncio
async def test_m2m_http_pipeline_blocks_human_only_endpoint_even_if_db_scopes_tampered() -> None:
    app, raw_bearer, _, _ = _build_full_stack_m2m_app(
        scopes=(Capability.EDI_TRANSACTIONS_READ.value,),
        tamper_stored_scopes=(Capability.API_KEYS_READ.value,),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        res = await client.get(
            f"/api/v1/tenants/{TENANT_ID}/tokens",
            headers={"Authorization": f"Bearer {raw_bearer}"},
        )

    assert res.status_code == 403
    assert res.json()["detail"]["code"] == AuthzReasonCode.DENIED_MACHINE_ACTION_FORBIDDEN.value


@pytest.mark.asyncio
async def test_m2m_http_pipeline_blocks_cross_tenant_header_spoofing() -> None:
    app, raw_bearer, _, _ = _build_full_stack_m2m_app(
        scopes=(Capability.EDI_TRANSACTIONS_WRITE.value,)
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        res = await client.post(
            "/api/v1/edi_json",
            headers={
                "Authorization": f"Bearer {raw_bearer}",
                "X-Tenant-Id": OTHER_TENANT_ID,
            },
        )

    assert res.status_code == 403


@pytest.mark.asyncio
async def test_token_endpoints_reject_unknown_fields_and_enforce_scope_ceiling_http() -> None:
    fake_uow = FakeUcpUnitOfWork()
    fake_uow.tenant_entitlement_repo.enabled_apps_by_tenant[TENANT_ID] = frozenset({"edi"})
    caller_identity = IdentityContext(
        subject="iam_usr_dev_1",
        tenant_id=TENANT_ID,
        organization_id=None,
        authorized_tenants={TENANT_ID},
        roles=("Developer",),
        permissions=(),
        capabilities={
            Capability.API_KEYS_READ.value,
            Capability.API_KEYS_WRITE.value,
            Capability.EDI_TRANSACTIONS_READ.value,
        },
        claims={"iat": int(datetime.now(UTC).timestamp())},
    )

    app = FastAPI()

    async def _fake_session() -> AsyncIterator[object]:
        yield object()

    app.dependency_overrides[get_db_session] = _fake_session
    app.dependency_overrides[require_tenant_member] = lambda: caller_identity

    def _create_uc_factory(**_kwargs: object) -> CreateApiTokenUseCase:
        return CreateApiTokenUseCase(uow=fake_uow)

    def _scopes_uc_factory(**_kwargs: object) -> ListGrantableTokenScopesUseCase:
        return ListGrantableTokenScopesUseCase(uow=fake_uow)

    @app.get(
        "/api/v1/tenants/{tenant_id}/tokens/scopes",
        response_model=list[ApiTokenScopeOptionResponse],
    )
    async def _list_scopes(
        tenant_id: str,
        context: IdentityContext = Depends(require_tenant_member),
        factory: Callable[..., ListGrantableTokenScopesUseCase] = Depends(
            lambda: _scopes_uc_factory
        ),
    ) -> list[ApiTokenScopeOptionResponse]:
        caps, is_admin, uid = _extract_caller_authority_inputs(tenant_id, context)
        opts = await factory().execute(
            ListGrantableTokenScopesQuery(
                tenant_id=tenant_id,
                caller_capabilities=caps,
                is_admin_caller=is_admin,
                caller_user_id=uid,
            )
        )
        return [_to_scope_option_response(o) for o in opts]

    @app.post(
        "/api/v1/tenants/{tenant_id}/tokens",
        response_model=ApiTokenCreatedResponse,
        status_code=201,
    )
    async def _create_token(
        tenant_id: str,
        request: CreateApiTokenRequest,
        context: IdentityContext = Depends(require_tenant_member),
        factory: Callable[..., CreateApiTokenUseCase] = Depends(lambda: _create_uc_factory),
    ) -> ApiTokenCreatedResponse:
        caps, is_admin, uid = _extract_caller_authority_inputs(tenant_id, context)
        res = await factory().execute(
            tenant_id,
            CreateApiTokenCommand(
                name=request.name,
                scopes=tuple(request.scopes) if request.scopes is not None else None,
                expires_at=request.expires_at,
                caller_capabilities=caps,
                is_admin_caller=is_admin,
                caller_user_id=uid,
            ),
        )
        if res.is_err:
            raise_http_for_ucp_error(res.unwrap_err())
        created = res.unwrap()
        return ApiTokenCreatedResponse(
            id=created.id,
            name=created.name,
            client_id=created.client_id,
            scopes=list(created.scopes),
            active=created.active,
            last_used_at=created.last_used_at,
            expires_at=created.expires_at,
            created_at=created.created_at,
            token=created.token,
        )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        # 1. Unknown field `scope` typo rejected with HTTP 422 (extra="forbid")
        typo_res = await client.post(
            f"/api/v1/tenants/{TENANT_ID}/tokens",
            json={"name": "Typo Token", "scope": [Capability.EDI_TRANSACTIONS_READ.value]},
        )
        assert typo_res.status_code == 422

        # 2. Scope catalog returns only caller's grantable scopes for subscribed apps
        scopes_res = await client.get(f"/api/v1/tenants/{TENANT_ID}/tokens/scopes")
        assert scopes_res.status_code == 200
        assert [item["code"] for item in scopes_res.json()] == [
            Capability.EDI_TRANSACTIONS_READ.value
        ]

        # 3. Escalation attempt returns HTTP 403 Forbidden
        esc_res = await client.post(
            f"/api/v1/tenants/{TENANT_ID}/tokens",
            json={"name": "Escalated Token", "scopes": [Capability.EDI_AS2_WRITE.value]},
        )
        assert esc_res.status_code == 403

        # 4. In-ceiling scope succeeds with HTTP 201
        ok_res = await client.post(
            f"/api/v1/tenants/{TENANT_ID}/tokens",
            json={"name": "Valid Dev Token", "scopes": [Capability.EDI_TRANSACTIONS_READ.value]},
        )
        assert ok_res.status_code == 201
        assert ok_res.json()["scopes"] == [Capability.EDI_TRANSACTIONS_READ.value]
