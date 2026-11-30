"""Unit tests for TradingPartner & As2Connection SQLAlchemy query contracts."""

from __future__ import annotations

from typing import Protocol, cast

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine.interfaces import Dialect

from edi.adapters.outbound.database.base_repository import GlobalSession, TenantSession
from edi.adapters.outbound.database.control_plane.as2_connection_repository import (
    SqlAlchemyAs2ConnectionRepository,
)
from edi.adapters.outbound.database.data_plane.as2_connection_repository import (
    SqlAlchemyDataPlaneAs2ConnectionRepository,
)
from edi.adapters.outbound.database.data_plane.trading_partner_repository import (
    SqlAlchemyDataPlaneTradingPartnerRepository,
)


class _CompilableStatement(Protocol):
    def compile(
        self,
        *,
        dialect: Dialect,
        compile_kwargs: dict[str, bool],
    ) -> object: ...


class _EmptyResult:
    def first(self) -> None:
        return None

    def scalar_one_or_none(self) -> None:
        return None


class _RecordingSession:
    """Captures compiled PostgreSQL SQL statements emitted by SQLAlchemy repositories."""

    def __init__(self, session_type: str) -> None:
        self.info: dict[str, object] = {"session_type": session_type}
        self.compiled_sql: list[str] = []

    async def execute(self, stmt: _CompilableStatement) -> _EmptyResult:
        sql = str(
            stmt.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        )
        self.compiled_sql.append(sql)
        return _EmptyResult()


@pytest.mark.asyncio
async def test_data_plane_as2_header_lookup_enforces_active_trading_partner() -> None:
    session = _RecordingSession("tenant")
    repo = SqlAlchemyDataPlaneAs2ConnectionRepository(cast(TenantSession, session))

    result = await repo.get_by_as2_headers(
        tenant_id="ten_1",
        local_as2_id="LOCAL_AS2",
        remote_as2_id="REMOTE_AS2",
    )

    assert result is None
    assert len(session.compiled_sql) == 1
    sql = session.compiled_sql[0]
    assert (
        "JOIN trading_partners ON as2_connections.trading_partner_id = trading_partners.id" in sql
    )
    assert "trading_partners.tenant_id = 'ten_1'" in sql
    assert "trading_partners.status = 'ACTIVE'" in sql


@pytest.mark.asyncio
async def test_control_plane_as2_header_lookup_enforces_active_non_deleted_trading_partner() -> (
    None
):
    session = _RecordingSession("global")
    repo = SqlAlchemyAs2ConnectionRepository(cast(GlobalSession, session))

    result = await repo.get_by_as2_headers(
        tenant_id="ten_1",
        local_as2_id="LOCAL_AS2",
        remote_as2_id="REMOTE_AS2",
    )

    assert result is None
    assert len(session.compiled_sql) == 1
    sql = session.compiled_sql[0]
    assert (
        "JOIN edi.trading_partners ON edi.as2_connections.trading_partner_id = edi.trading_partners.id"
        in sql
    )
    assert "edi.trading_partners.tenant_id = 'ten_1'" in sql
    assert "edi.trading_partners.deleted_at IS NULL" in sql
    assert "edi.trading_partners.status = 'ACTIVE'" in sql


@pytest.mark.asyncio
async def test_data_plane_trading_partner_dependencies_checks_all_six_child_tables() -> None:
    session = _RecordingSession("tenant")
    repo = SqlAlchemyDataPlaneTradingPartnerRepository(cast(TenantSession, session))

    has_deps = await repo.has_active_dependencies("ten_1", "tp_1")

    assert has_deps is False
    assert len(session.compiled_sql) == 6
    joined_sql = "\n".join(session.compiled_sql)
    for table in (
        "FROM as2_connections",
        "FROM sftp_connections",
        "FROM inbound_routes",
        "FROM outbound_routes",
        "FROM edi_envelopes",
        "FROM partner_accounts",
    ):
        assert table in joined_sql
