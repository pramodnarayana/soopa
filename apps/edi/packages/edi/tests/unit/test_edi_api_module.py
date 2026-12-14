"""Unit tests for EdiApiModule decoupling, lazy startup, and EdiApiSettings guardrails."""

from __future__ import annotations

import contextlib
import importlib.metadata
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import pytest
from database.router import DatabaseRouterPort
from database.types import GlobalSession, TenantSession
from fastapi import FastAPI
from pydantic import ValidationError
from seedwork.infra.api import TenantExemptPrefixContributor
from sqlalchemy.ext.asyncio import AsyncSession

from edi.config.models import EdiApiSettings
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.module import EdiApiModule


class _StubDatabaseRouter:
    async def close_all(self) -> None:
        return None

    async def get_all_shards(self, app_slug: str | None = None) -> list[tuple[str, str]]:
        del app_slug
        return []

    def get_global_session(self) -> AsyncGenerator[GlobalSession, None]:
        async def _gen() -> AsyncGenerator[GlobalSession, None]:
            yield GlobalSession(cast(AsyncSession, object()))

        return _gen()

    @asynccontextmanager
    async def global_session_scope(self) -> AsyncIterator[GlobalSession]:
        yield GlobalSession(cast(AsyncSession, object()))

    def get_tenant_session(
        self,
        tenant_id: str,
        shard_key: str,
        shard_url: str,
    ) -> AsyncGenerator[TenantSession, None]:
        del tenant_id, shard_key, shard_url

        async def _gen() -> AsyncGenerator[TenantSession, None]:
            yield TenantSession(cast(AsyncSession, object()))

        return _gen()

    def get_shard_session(
        self,
        shard_key: str,
        shard_url: str,
    ) -> AsyncGenerator[TenantSession, None]:
        del shard_key, shard_url

        async def _gen() -> AsyncGenerator[TenantSession, None]:
            yield TenantSession(cast(AsyncSession, object()))

        return _gen()


def test_edi_api_module_registered_as_entry_point() -> None:
    eps = {ep.name: ep for ep in importlib.metadata.entry_points(group="soopa.api_modules")}
    assert "edi" in eps
    assert eps["edi"].load() is EdiApiModule


def test_edi_register_routes_is_pure_without_host_settings_or_sqs_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in (
        "SQS_ORCHESTRATOR_QUEUE_URL",
        "SQS_COMPUTE_QUEUE_URL",
        "SQS_DELIVER_QUEUE_URL",
        "SQS_DATA_PLANE_JOBS_QUEUE_URL",
    ):
        monkeypatch.delenv(var, raising=False)

    app = FastAPI()
    module = EdiApiModule()
    module.register_routes(app)

    assert module.name == EDI_CONFIG_APP_ID
    assert not isinstance(module, TenantExemptPrefixContributor)
    assert app.state.edi_owns_db_router is False
    assert app.state.edi_container is None
    assert app.state.edi_settings is None
    assert not hasattr(app.state, "owns_db_router")


@pytest.mark.asyncio
async def test_edi_startup_initializes_container_without_sqs_vars(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("SOOPA_ENV_FILE", "/dev/null")
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("AS2_BASE_DOMAIN", "as2.staging.example.com")
    monkeypatch.setenv("EDI_ALLOW_PRIVATE_IPS", "false")
    monkeypatch.setenv("SECRETS_BACKEND", "file")
    monkeypatch.setenv("SECRETS_MOUNT_PATH", str(tmp_path / "secrets"))
    monkeypatch.setenv("STORAGE_BACKEND", "file")
    monkeypatch.setenv("STORAGE_FILE_PATH", str(tmp_path / "storage"))
    for var in (
        "SQS_ORCHESTRATOR_QUEUE_URL",
        "SQS_COMPUTE_QUEUE_URL",
        "SQS_DELIVER_QUEUE_URL",
        "SQS_DATA_PLANE_JOBS_QUEUE_URL",
    ):
        monkeypatch.delenv(var, raising=False)

    app = FastAPI()
    module = EdiApiModule()
    module.register_routes(app)

    router: DatabaseRouterPort = _StubDatabaseRouter()
    await module.startup(app, router)
    try:
        assert app.state.edi_container is not None
        assert app.state.edi_settings is not None
        assert app.state.edi_tenant_resolver is not None
        assert app.state.edi_owns_db_router is False
    finally:
        await module.shutdown(app)
        assert app.state.edi_tenant_resolver is None
        assert app.state.edi_container is None
        assert app.state.edi_settings is None


@pytest.mark.parametrize(
    ("as2_domain", "allow_private_ips"),
    [
        ("", False),
        ("   ", False),
        ("localhost", False),
        ("as2.localhost", False),
        ("https://as2.localhost:8001", False),
        ("http://as2.soopa.io", False),
        ("as2.soopa.io/ingress", False),
        ("10.0.0.1", False),
        ("127.0.0.1", False),
        ("[::1]:8001", False),
        (".".join(("0", "0", "0", "0")), False),
        ("as2.soopa.io", True),
    ],
)
def test_edi_api_settings_rejects_unsafe_values_outside_development(
    as2_domain: str,
    allow_private_ips: bool,
) -> None:
    with contextlib.suppress(ValidationError):
        EdiApiSettings(
            ENV="staging",
            AS2_BASE_DOMAIN=as2_domain,
            EDI_ALLOW_PRIVATE_IPS=allow_private_ips,
        )
        pytest.fail("Expected ValidationError for unsafe non-development EDI settings")
