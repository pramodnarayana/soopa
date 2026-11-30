"""Data Plane read-only SQLAlchemy Repository for replicated SftpConnection aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.data_plane.mappers import sftp_connection_to_domain
from edi.adapters.outbound.database.models.data_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    SftpConnection as OrmSftpConnection,
)
from edi.domain.partner.sftp.connection import SftpConnection
from edi.ports.outbound.sftp_connection_repository import SftpConnectionRepositoryPort


class SqlAlchemyDataPlaneSftpConnectionRepository(
    SftpConnectionRepositoryPort, TenantSqlAlchemyRepository
):
    def __init__(self, session: TenantSession) -> None:
        TenantSqlAlchemyRepository.__init__(self, session)

    async def save(self, connection: SftpConnection) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, connection: SftpConnection) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_by_id(self, tenant_id: str, connection_id: str) -> SftpConnection | None:
        stmt = select(OrmSftpConnection).where(
            OrmSftpConnection.tenant_id == tenant_id,
            OrmSftpConnection.id == connection_id,
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        return sftp_connection_to_domain(record) if record else None

    async def list_connections(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
    ) -> Sequence[SftpConnection]:
        stmt = select(OrmSftpConnection).where(OrmSftpConnection.tenant_id == tenant_id)
        if trading_partner_id is not None:
            stmt = stmt.where(OrmSftpConnection.trading_partner_id == trading_partner_id)
        stmt = stmt.order_by(OrmSftpConnection.created_at.desc())
        records = (await self.session.execute(stmt)).scalars().all()
        return [sftp_connection_to_domain(r) for r in records]

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool:
        for stmt in (
            select(OrmInboundRoute.id)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.sftp_connection_id == connection_id,
            )
            .limit(1),
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.sftp_connection_id == connection_id,
            )
            .limit(1),
        ):
            if (await self.session.execute(stmt)).scalar_one_or_none() is not None:
                return True
        return False
