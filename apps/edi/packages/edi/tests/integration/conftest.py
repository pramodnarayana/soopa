import asyncio
import uuid

from dotenv import load_dotenv
from secret_store.ports.secret_store_port import (
    Category,
    normalize_prefixed_category_ref,
)

from edi.bootstrap.container import Container, create_edi_data_plane_uow
from tests.test_settings import get_test_settings

load_dotenv()

from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio
from database.provider import get_async_engine
from database.testing import get_test_shard_url_async
from dependency_injector import providers
from fastapi import Depends, FastAPI, Request, Response
from httpx import ASGITransport, AsyncClient
from identity.domain.authorization import Capability
from identity.domain.identity_context import PLATFORM_TENANT_ID, IdentityContext
from identity.testing.authz_fakes import StandaloneIdentityAuthzFallback
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from edi.adapters.inbound.http.dependencies.auth import (
    get_current_tenant_id,
    get_current_user_profile,
    get_platform_user_profile,
    require_platform_admin,
)
from edi.adapters.inbound.http.dependencies.database import (
    get_data_plane_uow,
    get_global_session,
    get_tenant_session,
)
from edi.adapters.inbound.http.dependencies.services import get_secret_store
from edi.module import EdiApiModule
from edi.testing.fakes.pipeline_fakes import InMemoryStorageAdapter


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="function")
async def db_engine():
    """Create an async SQLAlchemy engine pointing to the test database."""
    db_url = get_test_settings().database.global_url
    engine = get_async_engine(db_url)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def db_connection(db_engine):
    """Provide a connection with an active transaction that rolls back after each test."""
    connection = await db_engine.connect()
    transaction = await connection.begin()
    yield connection
    await transaction.rollback()
    await connection.close()


@pytest_asyncio.fixture(scope="function")
async def tenant_db_engine():
    """Create an async SQLAlchemy engine pointing to the tenant shard test database."""

    global_url = get_test_settings().database.global_url
    db_url = await get_test_shard_url_async(global_url, app_slug="edi")
    engine = get_async_engine(db_url)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def tenant_db_connection(tenant_db_engine):
    """Provide a connection with an active transaction that rolls back after each test."""
    connection = await tenant_db_engine.connect()
    transaction = await connection.begin()
    yield connection
    await transaction.rollback()
    await connection.close()


@pytest_asyncio.fixture(scope="function")
async def db_session(db_connection):
    """
    Provide an AsyncSession that rolls back after each test.
    This guarantees test isolation.
    """
    SessionLocal = async_sessionmaker(
        bind=db_connection,
        expire_on_commit=False,
        class_=AsyncSession,
        join_transaction_mode="create_savepoint",
        info={"session_type": "global"},
    )

    session = SessionLocal()
    yield session
    await session.close()


@pytest_asyncio.fixture(scope="function")
async def tenant_db_session(tenant_db_connection):
    """
    Provide an AsyncSession that rolls back after each test, for the tenant shard.
    """
    SessionLocal = async_sessionmaker(
        bind=tenant_db_connection,
        expire_on_commit=False,
        class_=AsyncSession,
        info={"session_type": "tenant"},
        join_transaction_mode="create_savepoint",
    )

    session = SessionLocal()
    yield session
    await session.close()


@pytest_asyncio.fixture(scope="function")
async def override_get_global_session(db_connection):

    SessionLocal = async_sessionmaker(
        bind=db_connection,
        expire_on_commit=False,
        class_=AsyncSession,
        info={"session_type": "global"},
        join_transaction_mode="create_savepoint",
    )

    async def _override():
        async with SessionLocal() as session:
            yield session

    return _override


@pytest_asyncio.fixture(scope="function")
async def override_get_tenant_session(tenant_db_connection):

    SessionLocal = async_sessionmaker(
        bind=tenant_db_connection,
        expire_on_commit=False,
        class_=AsyncSession,
        info={"session_type": "tenant"},
        join_transaction_mode="create_savepoint",
    )

    async def _override(tenant_id: str = Depends(get_current_tenant_id)):
        async with SessionLocal() as session:
            await session.execute(
                text("SELECT set_config('platform.current_tenant_id', :tenant_id, true)"),
                {"tenant_id": tenant_id},
            )
            yield session

    return _override


class FakeVault:
    def __init__(self):
        self.secrets: dict[str, str] = {}

    def normalize_category_ref(self, vault_ref: str, category: Category) -> str | None:
        return normalize_prefixed_category_ref(vault_ref, category=category)

    async def get_secret(self, vault_ref: str) -> str:
        return self.secrets.get(
            vault_ref, "-----BEGIN CERTIFICATE-----\nfake\n-----END CERTIFICATE-----"
        )

    async def retrieve_secret(self, vault_ref: str) -> bytes:
        val = await self.get_secret(vault_ref)
        return val.encode("utf-8")

    async def retrieve_private_key(self, vault_ref: str) -> bytes:
        return await self.retrieve_secret(vault_ref)

    async def store_private_key(
        self, private_key_pem: bytes, category: Category | None = None
    ) -> str:
        ref = f"vault_ref_{uuid.uuid4().hex[:8]}"
        self.secrets[ref] = (
            private_key_pem.decode("utf-8")
            if isinstance(private_key_pem, bytes)
            else private_key_pem
        )
        return ref

    async def delete_secret(self, vault_ref: str) -> None:
        if vault_ref in self.secrets:
            del self.secrets[vault_ref]


@pytest.fixture(scope="function")
def override_get_secret_store():
    return FakeVault()


_ALL_EDI_CAPABILITIES: frozenset[str] = frozenset(
    {
        Capability.EDI_AS2_READ.value,
        Capability.EDI_AS2_WRITE.value,
        Capability.EDI_PARTNERS_READ.value,
        Capability.EDI_PARTNERS_WRITE.value,
        Capability.EDI_ROUTES_READ.value,
        Capability.EDI_ROUTES_WRITE.value,
        Capability.EDI_TRANSACTIONS_READ.value,
        Capability.EDI_TRANSACTIONS_WRITE.value,
    }
)


def _build_edi_test_app() -> tuple[FastAPI, Container]:
    app = FastAPI()
    EdiApiModule().register_routes(app)
    test_settings = get_test_settings()
    container = Container()
    container.config.from_pydantic(test_settings)
    app.state.edi_container = container
    app.state.authz_fallback_strategy = StandaloneIdentityAuthzFallback()
    return app, container


@pytest_asyncio.fixture(scope="function")
async def client(
    override_get_global_session, override_get_tenant_session, override_get_secret_store
):
    app, container = _build_edi_test_app()

    tenant_identity = IdentityContext(
        subject="test-user",
        tenant_id="1",
        organization_id=None,
        authorized_tenants={"1"},
        roles=("TenantAdmin",),
        permissions=(),
        claims={"email": "test-user@example.com"},
        capabilities=set(_ALL_EDI_CAPABILITIES),
    )

    @app.middleware("http")
    async def _attach_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = tenant_identity
        return await call_next(request)

    app.state.db_router = None
    app.state.edi_tenant_resolver = None
    container.vault_port.override(providers.Object(override_get_secret_store))

    old_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_global_session] = override_get_global_session
    app.dependency_overrides[get_tenant_session] = override_get_tenant_session
    app.dependency_overrides[get_secret_store] = lambda: override_get_secret_store
    app.dependency_overrides[get_current_tenant_id] = lambda: "1"
    app.dependency_overrides[require_platform_admin] = lambda: PLATFORM_TENANT_ID
    app.dependency_overrides[get_current_user_profile] = lambda: {
        "sub": "test-user",
        "tenant_id": "1",
        "permissions": ["*", "certificates:rotate", "certificates:export_private"],
    }
    app.dependency_overrides[get_platform_user_profile] = lambda: {
        "sub": "test-user",
        "tenant_id": PLATFORM_TENANT_ID,
        "permissions": ["platform:admin"],
    }

    async def _uow():
        gs_gen = override_get_global_session()
        ts_gen = override_get_tenant_session("1")
        await gs_gen.__anext__()
        ts = await ts_gen.__anext__()
        try:
            yield create_edi_data_plane_uow(tenant_session=ts, storage=InMemoryStorageAdapter())
        finally:
            await gs_gen.aclose()
            await ts_gen.aclose()

    app.dependency_overrides[get_data_plane_uow] = _uow

    class FakeDpFactory:
        def __init__(self, **kwargs):
            pass

        @asynccontextmanager
        async def get_data_plane_uow(self, tenant_id: str, app_slug: str):
            ts_gen = override_get_tenant_session(tenant_id)
            ts = await ts_gen.__anext__()

            try:
                yield create_edi_data_plane_uow(tenant_session=ts, storage=InMemoryStorageAdapter())
            finally:
                await ts_gen.aclose()

    container.dp_factory.override(providers.Factory(FakeDpFactory))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    app.dependency_overrides = old_overrides


@pytest_asyncio.fixture(scope="function")
async def platform_client(
    override_get_global_session, override_get_tenant_session, override_get_secret_store
):
    app, container = _build_edi_test_app()

    platform_identity = IdentityContext(
        subject="admin-user",
        tenant_id=PLATFORM_TENANT_ID,
        organization_id=None,
        authorized_tenants={PLATFORM_TENANT_ID},
        roles=("PlatformAdmin",),
        permissions=(),
        claims={"email": "admin@example.com"},
        capabilities=set(_ALL_EDI_CAPABILITIES) | {Capability.PLATFORM_ADMIN.value},
    )

    @app.middleware("http")
    async def _attach_platform_identity(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request.state.identity = platform_identity
        return await call_next(request)

    app.state.db_router = None
    app.state.edi_tenant_resolver = None
    container.vault_port.override(providers.Object(override_get_secret_store))

    old_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_global_session] = override_get_global_session
    app.dependency_overrides[get_tenant_session] = override_get_tenant_session
    app.dependency_overrides[get_secret_store] = lambda: override_get_secret_store
    app.dependency_overrides[get_current_tenant_id] = lambda: PLATFORM_TENANT_ID
    app.dependency_overrides[require_platform_admin] = lambda: PLATFORM_TENANT_ID

    app.dependency_overrides[get_platform_user_profile] = lambda: {
        "sub": "admin-user",
        "tenant_id": PLATFORM_TENANT_ID,
        "permissions": ["platform:admin", "certificates:rotate", "certificates:export_private"],
    }
    app.dependency_overrides[get_current_user_profile] = lambda: {
        "sub": "admin-user",
        "tenant_id": PLATFORM_TENANT_ID,
        "permissions": ["*", "certificates:rotate", "certificates:export_private"],
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    app.dependency_overrides = old_overrides
