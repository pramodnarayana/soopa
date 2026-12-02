"""Unit guard tests verifying EDI Composition Root UoW wiring and repository MRO."""

from __future__ import annotations

import importlib
import pkgutil
from typing import cast, is_protocol

from sqlalchemy.ext.asyncio import AsyncSession

import edi.adapters.outbound.database as edi_db_package
from edi.adapters.outbound.database.base_repository import (
    GlobalSqlAlchemyRepository,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.control_plane.settings_repository import (
    SqlAlchemySettingsRepository,
)
from edi.adapters.outbound.database.data_plane.outbox_repository import (
    SqlAlchemyDataPlaneOutboxRepository,
)
from edi.adapters.outbound.database.data_plane.webhook_repository import (
    SqlAlchemyDataPlaneWebhookRepository,
)
from edi.bootstrap.container import create_edi_control_plane_uow, create_edi_data_plane_uow
from edi.ports.outbound.storage_port import StoragePort


class _StubAsyncSession:
    """Minimal AsyncSession test double carrying only session_type metadata."""

    def __init__(self, session_type: str) -> None:
        self.info: dict[str, str] = {"session_type": session_type}


class _StubStoragePort:
    """In-memory stub satisfying StoragePort for Data Plane UoW instantiation."""

    async def download(self, uri: str) -> bytes:
        return b""

    async def upload(self, payload: bytes, key_prefix: str, file_name: str) -> str:
        return f"stub://{key_prefix}/{file_name}"


def test_control_plane_uow_wires_all_repository_sessions() -> None:
    stub_session = _StubAsyncSession("global")
    global_session = cast(AsyncSession, stub_session)
    uow = create_edi_control_plane_uow(global_session)

    global_repos = (
        uow.local_as2_profiles,
        uow.trading_partners,
        uow.partner_accounts,
        uow.as2_connections,
        uow.sftp_connections,
        uow.inbound_routes,
        uow.outbound_routes,
        uow.tenants,
        uow.edi_envelopes,
        uow.control_plane_outbox,
        uow.webhooks,
    )
    for repo in global_repos:
        assert isinstance(repo, GlobalSqlAlchemyRepository)
        assert repo.session is global_session

    assert isinstance(uow.settings, SqlAlchemySettingsRepository)
    assert uow.settings.global_session is global_session


def test_data_plane_uow_wires_all_repository_sessions() -> None:
    stub_session = _StubAsyncSession("tenant")
    tenant_session = cast(AsyncSession, stub_session)
    storage: StoragePort = _StubStoragePort()
    uow = create_edi_data_plane_uow(tenant_session, storage)

    tenant_repos = (
        uow.edi_messages,
        uow.edi_jsons,
        uow.api_gateway_receipts,
        uow.ack_receipts,
        uow.transactions,
        uow.local_as2_profiles,
        uow.trading_partners,
        uow.partner_accounts,
        uow.as2_connections,
        uow.sftp_connections,
        uow.inbound_routes,
        uow.outbound_routes,
        uow.edi_envelopes,
    )
    for repo in tenant_repos:
        assert isinstance(repo, TenantSqlAlchemyRepository)
        assert repo.session is tenant_session

    assert isinstance(uow.webhooks, SqlAlchemyDataPlaneWebhookRepository)
    assert uow.webhooks.session is tenant_session
    assert isinstance(uow.outbox, SqlAlchemyDataPlaneOutboxRepository)


def test_edi_repositories_inherit_base_before_protocol_ports() -> None:
    discovered_repos: list[type[object]] = []
    for module_info in pkgutil.walk_packages(
        edi_db_package.__path__, f"{edi_db_package.__name__}."
    ):
        module = importlib.import_module(module_info.name)
        for obj in vars(module).values():
            if not isinstance(obj, type):
                continue
            if obj in (GlobalSqlAlchemyRepository, TenantSqlAlchemyRepository):
                continue
            if not obj.__module__.startswith(edi_db_package.__name__):
                continue
            if issubclass(obj, (GlobalSqlAlchemyRepository, TenantSqlAlchemyRepository)):
                discovered_repos.append(obj)

    assert len(discovered_repos) >= 19

    for repo_cls in discovered_repos:
        concrete_base: type[object] = (
            GlobalSqlAlchemyRepository
            if issubclass(repo_cls, GlobalSqlAlchemyRepository)
            else TenantSqlAlchemyRepository
        )
        base_idx = repo_cls.__mro__.index(concrete_base)
        protocol_ancestors_before_base = [
            ancestor for ancestor in repo_cls.__mro__[:base_idx] if is_protocol(ancestor)
        ]
        assert not protocol_ancestors_before_base, (
            f"{repo_cls.__name__} must list its concrete repository base before Protocol ports "
            f"in MRO, found {protocol_ancestors_before_base}"
        )
