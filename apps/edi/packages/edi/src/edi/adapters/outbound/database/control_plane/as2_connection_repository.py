"""Control Plane SQLAlchemy Repository for As2Connection aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select, update

from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.control_plane.mappers import (
    as2_connection_to_domain,
    local_as2_profile_to_domain,
)
from edi.adapters.outbound.database.models.control_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.control_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    LocalAs2Profile as OrmLocalAs2Profile,
)
from edi.adapters.outbound.database.models.control_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import TradingPartnerStatus
from edi.ports.outbound.as2_connection_repository import As2ConnectionRepositoryPort


class SqlAlchemyAs2ConnectionRepository(As2ConnectionRepositoryPort, GlobalSqlAlchemyRepository):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

    @staticmethod
    def _to_domain_model(record: OrmAs2Connection) -> As2Connection:
        return as2_connection_to_domain(record)

    @staticmethod
    def _update_record_from_domain(record: OrmAs2Connection, connection: As2Connection) -> None:
        record.tenant_id = connection.tenant_id
        record.trading_partner_id = connection.trading_partner_id
        record.local_profile_id = connection.local_profile_id
        record.name = connection.name
        record.environment = connection.environment.value
        record.remote_as2_id = connection.remote_as2_id
        record.remote_url = connection.remote_url
        record.remote_signing_cert_pem = connection.remote_signing_cert_pem
        record.prev_remote_signing_cert_pem = connection.prev_remote_signing_cert_pem
        record.signing_cert_fingerprint_sha256 = connection.signing_cert_fingerprint_sha256
        record.signing_cert_not_after = connection.signing_cert_not_after
        record.remote_encryption_cert_pem = connection.remote_encryption_cert_pem
        record.prev_remote_encryption_cert_pem = connection.prev_remote_encryption_cert_pem
        record.encryption_cert_fingerprint_sha256 = connection.encryption_cert_fingerprint_sha256
        record.encryption_cert_not_after = connection.encryption_cert_not_after
        record.encryption_algorithm = connection.encryption_algorithm
        record.signature_algorithm = connection.signature_algorithm
        record.mdn_mode = connection.mdn_mode
        record.mdn_signing_algorithm = connection.mdn_signing_algorithm
        record.async_mdn_url = connection.async_mdn_url
        record.compression_enabled = connection.compression_enabled
        record.require_signed_inbound = connection.require_signed_inbound
        record.require_encrypted_inbound = connection.require_encrypted_inbound
        record.outbound_auth_vault_ref = connection.outbound_auth_vault_ref
        record.active = connection.active
        record.deleted_at = connection.deleted_at

    async def save(self, connection: As2Connection) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmAs2Connection).where(
                    OrmAs2Connection.id == connection.id,
                    OrmAs2Connection.tenant_id == connection.tenant_id,
                    OrmAs2Connection.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmAs2Connection(id=connection.id)
                self.session.add(record)

            self._update_record_from_domain(record, connection)
            await self._drain_events(connection)
            await self.flush()

    async def get_by_id(self, tenant_id: str, connection_id: str) -> As2Connection | None:
        result = await self.session.execute(
            select(OrmAs2Connection).where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.id == connection_id,
                OrmAs2Connection.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def get_by_as2_headers(
        self,
        *,
        tenant_id: str,
        local_as2_id: str,
        remote_as2_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        stmt = (
            select(OrmAs2Connection, OrmLocalAs2Profile)
            .join(
                OrmLocalAs2Profile,
                OrmAs2Connection.local_profile_id == OrmLocalAs2Profile.id,
            )
            .join(
                OrmTradingPartner,
                OrmAs2Connection.trading_partner_id == OrmTradingPartner.id,
            )
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.deleted_at.is_(None),
                OrmLocalAs2Profile.tenant_id == tenant_id,
                OrmLocalAs2Profile.deleted_at.is_(None),
                OrmTradingPartner.tenant_id == tenant_id,
                OrmTradingPartner.deleted_at.is_(None),
                OrmTradingPartner.status == TradingPartnerStatus.ACTIVE.value,
                OrmLocalAs2Profile.as2_id == local_as2_id,
                OrmLocalAs2Profile.active.is_(True),
                OrmAs2Connection.remote_as2_id == remote_as2_id,
                OrmAs2Connection.active.is_(True),
            )
        )
        result = await self.session.execute(stmt)
        row = result.first()
        if row is None:
            return None
        conn_orm, profile_orm = row
        return (
            self._to_domain_model(conn_orm),
            local_as2_profile_to_domain(profile_orm),
        )

    async def get_with_local_profile(
        self,
        tenant_id: str,
        connection_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        stmt = (
            select(OrmAs2Connection, OrmLocalAs2Profile)
            .join(
                OrmLocalAs2Profile,
                OrmAs2Connection.local_profile_id == OrmLocalAs2Profile.id,
            )
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.id == connection_id,
                OrmAs2Connection.deleted_at.is_(None),
                OrmLocalAs2Profile.tenant_id == tenant_id,
                OrmLocalAs2Profile.deleted_at.is_(None),
            )
        )
        result = await self.session.execute(stmt)
        row = result.first()
        if row is None:
            return None
        conn_orm, profile_orm = row
        return (
            self._to_domain_model(conn_orm),
            local_as2_profile_to_domain(profile_orm),
        )

    async def list_connections(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
    ) -> Sequence[As2Connection]:
        stmt = select(OrmAs2Connection).where(
            OrmAs2Connection.tenant_id == tenant_id,
            OrmAs2Connection.deleted_at.is_(None),
        )
        if trading_partner_id is not None:
            stmt = stmt.where(OrmAs2Connection.trading_partner_id == trading_partner_id)
        stmt = stmt.order_by(OrmAs2Connection.created_at.desc())
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def delete(self, connection: As2Connection) -> None:
        await self._drain_events(connection)
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmAs2Connection)
            .where(
                OrmAs2Connection.tenant_id == connection.tenant_id,
                OrmAs2Connection.id == connection.id,
                OrmAs2Connection.deleted_at.is_(None),
            )
            .values(deleted_at=now, active=False, updated_at=now)
        )
        await self.flush()

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool:
        for stmt in (
            select(OrmInboundRoute.id)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.as2_connection_id == connection_id,
                OrmInboundRoute.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.as2_connection_id == connection_id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
            .limit(1),
        ):
            res = await self.session.execute(stmt)
            if res.scalar_one_or_none() is not None:
                return True
        return False
