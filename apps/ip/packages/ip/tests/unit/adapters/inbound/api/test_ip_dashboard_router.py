"""Zero-mock HTTP router & AuthZ tests for `/api/v1/tenants/{tenant_id}/ip/dashboard`."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from types import TracebackType

import pytest
from fastapi import FastAPI, Request, Response
from helpers.pdp_fakes import wire_test_pdp_runtime
from httpx import ASGITransport, AsyncClient
from identity.domain.constants import ActorType, AuthzEffect, AuthzReasonCode
from identity.domain.dtos import AuthzDecision, AuthzRequest, PrincipalContext
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_ip_control_plane_uow,
    get_ip_data_plane_uow_provider,
    get_tenant_repository,
    require_traces_read,
)
from ip.engine.adapters.inbound.api.routers.dashboard_router import router
from ip.engine.domain.authorization import IpPermission, TenantSummary
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.exceptions import (
    DuplicateConnectionFingerprintError,
    Result,
    TenantShardNotFoundError,
)
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.domain.trace.dashboard import (
    IpDashboardCriteria,
    IpTraceDashboardAggregation,
    IpTraceStageCandidate,
    aggregate_ip_trace_stage_candidates,
)
from ip.engine.domain.trace.enums import IpTraceStatus
from ip.engine.ports.outbound.connection_repository_port import ConnectionRepositoryPort
from ip.engine.ports.outbound.stitch_repository_port import StitchRepositoryPort
from ip.engine.ports.outbound.tenant_repository_port import TenantRepositoryPort
from ip.engine.ports.outbound.trace_dashboard_query_port import TraceDashboardQueryPort
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)


class _StubTenantRepo(TenantRepositoryPort):
    async def get_by_idp_realm(self, idp_realm_name: str) -> TenantSummary | None:
        return None

    async def get_by_slug(self, tenant_slug: str) -> TenantSummary | None:
        return TenantSummary(
            id="ten_01",
            slug=tenant_slug,
            idp_realm_name=None,
            name="Acme",
        )


class _StubConnRepo(ConnectionRepositoryPort):
    async def save(
        self, connection: Connection
    ) -> Result[Connection, DuplicateConnectionFingerprintError]:
        raise NotImplementedError

    async def get_by_id(self, connection_id: str) -> Connection | None:
        return None

    async def get_by_fingerprint(self, tenant_id: str, fingerprint: str) -> Connection | None:
        return None

    async def list_by_tenant(
        self, tenant_id: str, status: ConnectionStatus | None = None
    ) -> Sequence[Connection]:
        return []

    async def list_statuses_by_tenant(self, tenant_id: str) -> Sequence[ConnectionStatus]:
        return [ConnectionStatus.ACTIVE, ConnectionStatus.PENDING_AUTH]


class _StubStitchRepo(StitchRepositoryPort):
    async def save(self, stitch: Stitch) -> None:
        return None

    async def get_by_id(self, *, tenant_id: str, stitch_id: str) -> Stitch | None:
        return None

    async def get_by_id_global(self, *, stitch_id: str) -> Stitch | None:
        return None

    async def list_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return []

    async def list_for_event(self, *, tenant_id: str, canonical_event_type: str) -> list[Stitch]:
        return []

    async def list_by_mapping_spec_id(
        self, *, tenant_id: str, mapping_spec_id: str
    ) -> list[Stitch]:
        return []

    async def delete(self, *, tenant_id: str, stitch_id: str) -> None:
        return None

    async def count_active_by_tenant(self, *, tenant_id: str) -> int:
        return 2


class _StubCpUoW(IpControlPlaneUnitOfWorkPort):
    connections = _StubConnRepo()
    stitches = _StubStitchRepo()

    async def __aenter__(self) -> _StubCpUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class _StubTraceDashboardQuery(TraceDashboardQueryPort):
    def __init__(self, candidates: Sequence[IpTraceStageCandidate]) -> None:
        self._candidates = list(candidates)

    async def get_dashboard_summary(
        self, criteria: IpDashboardCriteria
    ) -> IpTraceDashboardAggregation:
        return aggregate_ip_trace_stage_candidates(self._candidates, criteria)


class _StubDpUoW(IpDataPlaneUnitOfWorkPort):
    def __init__(self, query_repo: TraceDashboardQueryPort) -> None:
        self.trace_dashboard = query_repo

    async def __aenter__(self) -> _StubDpUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None


class _StubDpProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(self, shard_found: bool = True) -> None:
        self._shard_found = shard_found

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        if not self._shard_found:
            return Result.err(
                TenantShardNotFoundError(
                    tenant_id=tenant_id,
                    message=f"No shard found for tenant {tenant_id}",
                )
            )
        return Result.ok(("ip_shard_1", "postgresql+asyncpg://localhost/ip_shard_1"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self, tenant_id: str, shard_id: str, shard_dsn: str
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (tenant_id, shard_id, shard_dsn)
        ts = datetime.now(UTC) - timedelta(minutes=5)
        yield _StubDpUoW(
            _StubTraceDashboardQuery(
                [
                    IpTraceStageCandidate(
                        trace_id="ip_trc_http_01",
                        stage_rank=5,
                        primary_layer=PipelineStage.DELIVER,
                        status=IpTraceStatus.DELIVERED,
                        timestamp=ts,
                        entity_type="Order",
                    )
                ]
            )
        )


def _identity_with(*capabilities: str) -> IdentityContext:
    return IdentityContext(
        subject="usr_test",
        claims={"email": "ops@acme.io"},
        tenant_id="ten_01",
        authorized_tenants={"ten_01"},
        capabilities=set(capabilities),
        permissions=tuple(capabilities),
    )


def _principal_context() -> PrincipalContext:
    return PrincipalContext(
        user_id="usr_test",
        idp_issuer="https://sso.soopa.test",
        idp_subject="usr_test",
        actor_type=ActorType.HUMAN,
        token_issued_at=datetime.now(UTC),
        bound_tenant_id="ten_01",
    )


def _build_authorized_app(*, shard_found: bool = True) -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    identity = _identity_with(IpPermission.IP_TRACES_READ.value)
    app.dependency_overrides[require_traces_read] = lambda: identity
    app.dependency_overrides[get_effective_ucp_tenant_id] = lambda: "ten_01"
    app.dependency_overrides[get_ip_control_plane_uow] = lambda: _StubCpUoW()
    app.dependency_overrides[get_ip_data_plane_uow_provider] = lambda: _StubDpProvider(
        shard_found=shard_found
    )
    return app


@pytest.mark.asyncio
async def test_dashboard_router_returns_401_when_unauthenticated() -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_tenant_repository] = lambda: _StubTenantRepo()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/dashboard")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_dashboard_router_returns_403_when_capability_missing() -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_tenant_repository] = lambda: _StubTenantRepo()
    principal = wire_test_pdp_runtime(
        app,
        user_id="usr_dash",
        tenant_id="ten_01",
        capabilities=(IpPermission.IP_FLOWS_READ.value,),
        attach_principal_middleware=False,
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = _identity_with(IpPermission.IP_FLOWS_READ.value)
        request.state.principal = principal
        return await call_next(request)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/dashboard")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_dashboard_router_returns_503_when_pdp_runtime_incomplete() -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_tenant_repository] = lambda: _StubTenantRepo()
    app.state.identity_authz = object()
    app.state.db_provider = None

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = _identity_with(IpPermission.IP_TRACES_READ.value)
        request.state.principal = _principal_context()
        return await call_next(request)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/dashboard")
    assert response.status_code == 503


class _StubDenyPdpEngine:
    async def evaluate(self, request: AuthzRequest) -> AuthzDecision:
        _ = request
        return AuthzDecision(
            effect=AuthzEffect.DENY,
            reason_code=AuthzReasonCode.DENIED_MISSING_CAPABILITY,
        )


class _StubDenyAuthzRuntime:
    def build_engine(self, session: object) -> _StubDenyPdpEngine:
        _ = session
        return _StubDenyPdpEngine()


class _StubDbProvider:
    @contextlib.asynccontextmanager
    async def session(self) -> AsyncIterator[object]:
        yield object()


@pytest.mark.asyncio
async def test_dashboard_router_returns_403_when_active_pdp_denies() -> None:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_tenant_repository] = lambda: _StubTenantRepo()
    app.state.identity_authz = _StubDenyAuthzRuntime()
    app.state.db_provider = _StubDbProvider()

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = _identity_with(IpPermission.IP_TRACES_READ.value)
        request.state.principal = _principal_context()
        return await call_next(request)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/dashboard")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == AuthzReasonCode.DENIED_MISSING_CAPABILITY.value


@pytest.mark.asyncio
async def test_dashboard_router_returns_200_summary_for_valid_window() -> None:
    app = _build_authorized_app(shard_found=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/dashboard?window=6h")

    assert response.status_code == 200
    body = response.json()
    assert body["window"] == "6h"
    assert body["granularity"] == "15m"
    assert body["kpis"]["total_traces"] == 1
    assert body["kpis"]["succeeded_traces"] == 1
    assert body["kpis"]["active_connections"] == 1
    assert body["kpis"]["attention_connections"] == 1
    assert body["kpis"]["active_stitches"] == 2
    assert len(body["recent_traces"]) == 1


@pytest.mark.asyncio
async def test_dashboard_router_returns_404_when_tenant_shard_missing() -> None:
    app = _build_authorized_app(shard_found=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/dashboard")

    assert response.status_code == 404
    assert response.json()["code"] == "TENANT_SHARD_NOT_FOUND"


@pytest.mark.asyncio
async def test_dashboard_router_rejects_invalid_window_query_param() -> None:
    app = _build_authorized_app(shard_found=True)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/tenants/ten_01/ip/dashboard?window=invalid")

    assert response.status_code == 422
