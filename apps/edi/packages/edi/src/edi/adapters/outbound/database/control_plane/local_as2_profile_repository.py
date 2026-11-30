"""Control Plane SQLAlchemy Repository for LocalAs2Profile aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select, update

from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.control_plane.mappers import local_as2_profile_to_domain
from edi.adapters.outbound.database.models.control_plane import As2Connection as OrmAs2Connection
from edi.adapters.outbound.database.models.control_plane import (
    LocalAs2Profile as OrmLocalAs2Profile,
)
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.local_as2_profile_repository import LocalAs2ProfileRepositoryPort


class SqlAlchemyLocalAs2ProfileRepository(
    LocalAs2ProfileRepositoryPort, GlobalSqlAlchemyRepository
):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

    @staticmethod
    def _to_domain_model(record: OrmLocalAs2Profile) -> LocalAs2Profile:
        return local_as2_profile_to_domain(record)

    @staticmethod
    def _update_record_from_domain(record: OrmLocalAs2Profile, profile: LocalAs2Profile) -> None:
        record.tenant_id = profile.tenant_id
        record.name = profile.name
        record.as2_id = profile.as2_id
        record.environment = profile.environment.value
        record.is_default = profile.is_default
        record.public_cert_pem = profile.public_cert_pem
        record.private_key_vault_ref = profile.private_key_vault_ref
        record.cert_fingerprint_sha256 = profile.cert_fingerprint_sha256
        record.cert_serial_number = profile.cert_serial_number
        record.cert_subject_cn = profile.cert_subject_cn
        record.cert_not_before = profile.cert_not_before
        record.cert_not_after = profile.cert_not_after
        record.prev_public_cert_pem = profile.prev_public_cert_pem
        record.prev_private_key_vault_ref = profile.prev_private_key_vault_ref
        record.prev_cert_not_after = profile.prev_cert_not_after
        record.active = profile.active
        record.deleted_at = profile.deleted_at

    async def save(self, profile: LocalAs2Profile) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmLocalAs2Profile).where(
                    OrmLocalAs2Profile.id == profile.id,
                    OrmLocalAs2Profile.tenant_id == profile.tenant_id,
                    OrmLocalAs2Profile.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmLocalAs2Profile(id=profile.id)
                self.session.add(record)

            self._update_record_from_domain(record, profile)
            await self._drain_events(profile)
            await self.flush()

    async def get_by_id(self, tenant_id: str, profile_id: str) -> LocalAs2Profile | None:
        result = await self.session.execute(
            select(OrmLocalAs2Profile).where(
                OrmLocalAs2Profile.tenant_id == tenant_id,
                OrmLocalAs2Profile.id == profile_id,
                OrmLocalAs2Profile.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def get_by_as2_id(self, tenant_id: str, as2_id: str) -> LocalAs2Profile | None:
        result = await self.session.execute(
            select(OrmLocalAs2Profile).where(
                OrmLocalAs2Profile.tenant_id == tenant_id,
                OrmLocalAs2Profile.as2_id == as2_id,
                OrmLocalAs2Profile.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def get_default(
        self,
        tenant_id: str,
        environment: PartnerEnvironment = PartnerEnvironment.PROD,
    ) -> LocalAs2Profile | None:
        result = await self.session.execute(
            select(OrmLocalAs2Profile).where(
                OrmLocalAs2Profile.tenant_id == tenant_id,
                OrmLocalAs2Profile.environment == environment.value,
                OrmLocalAs2Profile.is_default.is_(True),
                OrmLocalAs2Profile.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def list_profiles(self, tenant_id: str) -> Sequence[LocalAs2Profile]:
        result = await self.session.execute(
            select(OrmLocalAs2Profile)
            .where(
                OrmLocalAs2Profile.tenant_id == tenant_id,
                OrmLocalAs2Profile.deleted_at.is_(None),
            )
            .order_by(OrmLocalAs2Profile.is_default.desc(), OrmLocalAs2Profile.created_at.asc())
        )
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def delete(self, profile: LocalAs2Profile) -> None:
        await self._drain_events(profile)
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmLocalAs2Profile)
            .where(
                OrmLocalAs2Profile.tenant_id == profile.tenant_id,
                OrmLocalAs2Profile.id == profile.id,
                OrmLocalAs2Profile.deleted_at.is_(None),
            )
            .values(deleted_at=now, active=False, is_default=False, updated_at=now)
        )
        await self.flush()

    async def is_referenced_by_connections(self, tenant_id: str, profile_id: str) -> bool:
        result = await self.session.execute(
            select(OrmAs2Connection.id)
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.local_profile_id == profile_id,
                OrmAs2Connection.deleted_at.is_(None),
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None
