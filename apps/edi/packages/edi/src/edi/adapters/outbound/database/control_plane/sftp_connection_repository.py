"""Control Plane SQLAlchemy Repository for SftpConnection aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select, update

from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.models.control_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    SftpConnection as OrmSftpConnection,
)
from edi.domain.partner.enums import PartnerEnvironment
from edi.domain.partner.sftp.connection import SftpConnection
from edi.ports.outbound.sftp_connection_repository import SftpConnectionRepositoryPort


class SqlAlchemySftpConnectionRepository(SftpConnectionRepositoryPort, GlobalSqlAlchemyRepository):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

    @staticmethod
    def _to_domain_model(record: OrmSftpConnection) -> SftpConnection:
        return SftpConnection(
            id=record.id,
            tenant_id=record.tenant_id,
            trading_partner_id=record.trading_partner_id,
            name=record.name,
            environment=PartnerEnvironment(record.environment),
            host=record.host,
            port=record.port,
            username=record.username,
            host_key=record.host_key,
            inbound_remote_path=record.inbound_remote_path,
            outbound_remote_path=record.outbound_remote_path,
            password_encrypted=record.password_encrypted,
            credentials_vault_ref=record.credentials_vault_ref,
            active=record.active,
            created_at=record.created_at,
            updated_at=record.updated_at,
            deleted_at=record.deleted_at,
        )

    @staticmethod
    def _update_record_from_domain(record: OrmSftpConnection, connection: SftpConnection) -> None:
        record.tenant_id = connection.tenant_id
        record.trading_partner_id = connection.trading_partner_id
        record.name = connection.name
        record.environment = connection.environment.value
        record.host = connection.host
        record.port = connection.port
        record.username = connection.username
        record.host_key = connection.host_key
        record.inbound_remote_path = connection.inbound_remote_path
        record.outbound_remote_path = connection.outbound_remote_path
        record.password_encrypted = connection.password_encrypted
        record.credentials_vault_ref = connection.credentials_vault_ref
        record.active = connection.active
        record.deleted_at = connection.deleted_at

    async def save(self, connection: SftpConnection) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmSftpConnection).where(
                    OrmSftpConnection.id == connection.id,
                    OrmSftpConnection.tenant_id == connection.tenant_id,
                    OrmSftpConnection.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmSftpConnection(id=connection.id)
                self.session.add(record)

            self._update_record_from_domain(record, connection)
            await self._drain_events(connection)
            await self.flush()

    async def get_by_id(self, tenant_id: str, connection_id: str) -> SftpConnection | None:
        result = await self.session.execute(
            select(OrmSftpConnection).where(
                OrmSftpConnection.tenant_id == tenant_id,
                OrmSftpConnection.id == connection_id,
                OrmSftpConnection.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def list_connections(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
    ) -> Sequence[SftpConnection]:
        stmt = select(OrmSftpConnection).where(
            OrmSftpConnection.tenant_id == tenant_id,
            OrmSftpConnection.deleted_at.is_(None),
        )
        if trading_partner_id is not None:
            stmt = stmt.where(OrmSftpConnection.trading_partner_id == trading_partner_id)
        stmt = stmt.order_by(OrmSftpConnection.created_at.desc())
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def delete(self, connection: SftpConnection) -> None:
        await self._drain_events(connection)
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmSftpConnection)
            .where(
                OrmSftpConnection.tenant_id == connection.tenant_id,
                OrmSftpConnection.id == connection.id,
                OrmSftpConnection.deleted_at.is_(None),
            )
            .values(deleted_at=now, active=False, updated_at=now)
        )
        await self.flush()

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool:
        for stmt in (
            select(OrmInboundRoute.id)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.sftp_connection_id == connection_id,
                OrmInboundRoute.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.sftp_connection_id == connection_id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
            .limit(1),
        ):
            res = await self.session.execute(stmt)
            if res.scalar_one_or_none() is not None:
                return True
        return False
