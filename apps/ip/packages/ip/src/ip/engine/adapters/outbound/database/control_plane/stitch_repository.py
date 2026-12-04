"""SQLAlchemy repository adapter for Stitch aggregates in the Control Plane (`ip.stitches`)."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog
from config_sync.domain.checksum import compute_payload_checksum
from config_sync.domain.enums import ConfigChangeAction
from identity.domain.identity_context import PLATFORM_TENANT_ID
from ip.engine.adapters.outbound.database.base_repository import GlobalSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.control_plane import StitchRecord
from ip.engine.domain.config_payloads import stitch_to_config_payload
from ip.engine.domain.enums import IP_CONFIG_APP_ID, IpConfigEntityType
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.stitch_repository_port import StitchRepositoryPort
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from sqlalchemy import case, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.config_changelog import record_config_changelog_entry

logger = structlog.get_logger(__name__)

_FAIL_CLOSED_CONDITION = ConditionGroup(any=())


class SqlAlchemyStitchRepository(GlobalSqlAlchemyRepository, StitchRepositoryPort):
    """PostgreSQL SQLAlchemy implementation of StitchRepositoryPort."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _parse_condition(
        raw: object,
        *,
        stitch_id: str,
        tenant_id: str,
    ) -> StitchCondition | None:
        if raw is None:
            return None
        if not isinstance(raw, dict):
            logger.error(
                "stitch_db_condition_corrupted_fail_closed",
                tenant_id=tenant_id,
                stitch_id=stitch_id,
                raw_type=type(raw).__name__,
            )
            return _FAIL_CLOSED_CONDITION
        res = ConditionGroup.from_dict(raw)
        if res.is_ok:
            return res.unwrap()
        logger.error(
            "stitch_db_condition_parse_failed_fail_closed",
            tenant_id=tenant_id,
            stitch_id=stitch_id,
            error=res.unwrap_err().message,
        )
        return _FAIL_CLOSED_CONDITION

    @staticmethod
    def _to_domain_model(record: StitchRecord) -> Stitch:
        return Stitch(
            id=record.id,
            tenant_id=record.tenant_id,
            name=record.name,
            description=record.description,
            target_connection_id=record.target_connection_id,
            mapping_spec_id=record.mapping_spec_id,
            canonical_event_type=record.canonical_event_type,
            target_workflow_id=record.target_workflow_id,
            condition=SqlAlchemyStitchRepository._parse_condition(
                record.condition,
                stitch_id=record.id,
                tenant_id=record.tenant_id,
            ),
            is_active=record.is_active,
            idempotency_key_field=record.idempotency_key_field,
            concurrency_key_field=record.concurrency_key_field,
            linked_stitch_id=record.linked_stitch_id,
        )

    @staticmethod
    def _to_orm_model(stitch: Stitch, now: datetime) -> StitchRecord:
        return StitchRecord(
            id=stitch.id,
            tenant_id=stitch.tenant_id,
            name=stitch.name,
            description=stitch.description,
            target_connection_id=stitch.target_connection_id,
            mapping_spec_id=stitch.mapping_spec_id,
            canonical_event_type=stitch.canonical_event_type,
            target_workflow_id=stitch.target_workflow_id,
            condition=stitch.condition.to_dict() if stitch.condition is not None else None,
            idempotency_key_field=stitch.idempotency_key_field,
            concurrency_key_field=stitch.concurrency_key_field,
            linked_stitch_id=stitch.linked_stitch_id,
            is_active=stitch.is_active,
            created_at=now,
            updated_at=now,
        )

    @staticmethod
    def _update_record_from_domain(
        record: StitchRecord,
        stitch: Stitch,
        now: datetime,
    ) -> None:
        record.tenant_id = stitch.tenant_id
        record.name = stitch.name
        record.description = stitch.description
        record.target_connection_id = stitch.target_connection_id
        record.mapping_spec_id = stitch.mapping_spec_id
        record.canonical_event_type = stitch.canonical_event_type
        record.target_workflow_id = stitch.target_workflow_id
        record.condition = stitch.condition.to_dict() if stitch.condition is not None else None
        record.idempotency_key_field = stitch.idempotency_key_field
        record.concurrency_key_field = stitch.concurrency_key_field
        record.linked_stitch_id = stitch.linked_stitch_id
        record.is_active = stitch.is_active
        record.updated_at = now

    async def save(self, stitch: Stitch) -> None:
        """Upsert a Stitch configuration in ip.stitches."""
        now = datetime.now(UTC)
        stmt = select(StitchRecord).where(
            StitchRecord.id == stitch.id,
            StitchRecord.tenant_id == stitch.tenant_id,
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()

        if record is None:
            self.session.add(self._to_orm_model(stitch, now))
        else:
            self._update_record_from_domain(record, stitch, now)

        self._drain_events(stitch, default_tenant_id=stitch.tenant_id)
        payload = stitch_to_config_payload(stitch)
        await record_config_changelog_entry(
            self.session,
            event_id=generate_id(SystemIdPrefix.GENERIC),
            app_id=IP_CONFIG_APP_ID,
            tenant_id=stitch.tenant_id,
            entity_type=IpConfigEntityType.STITCH.value,
            entity_id=stitch.id,
            action=ConfigChangeAction.UPSERT.value,
            checksum=compute_payload_checksum(payload),
            payload=dict(payload),
        )

    async def get_by_id(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> Stitch | None:
        """Retrieve a Stitch by ID for a tenant (prioritizing tenant-specific before PLATFORM_TENANT_ID)."""
        stmt = (
            select(StitchRecord)
            .where(
                StitchRecord.id == stitch_id,
                StitchRecord.tenant_id.in_((tenant_id, PLATFORM_TENANT_ID)),
            )
            .order_by(case((StitchRecord.tenant_id == tenant_id, 0), else_=1))
            .limit(1)
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()
        if record is None:
            return None
        return self._to_domain_model(record)

    async def get_by_id_global(
        self,
        *,
        stitch_id: str,
    ) -> Stitch | None:
        """Retrieve a Stitch by ID across all tenants for cross-tenant collision detection.

        Prioritizes concrete tenant records over PLATFORM_TENANT_ID so collisions against
        concrete tenants are always detected.
        """
        stmt = (
            select(StitchRecord)
            .where(StitchRecord.id == stitch_id)
            .order_by(case((StitchRecord.tenant_id != PLATFORM_TENANT_ID, 0), else_=1))
            .limit(1)
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()
        if record is None:
            return None
        return self._to_domain_model(record)

    async def list_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> list[Stitch]:
        """List all Stitches visible to a tenant (tenant-specific and PLATFORM_TENANT_ID)."""
        stmt = (
            select(StitchRecord)
            .where(StitchRecord.tenant_id.in_((tenant_id, PLATFORM_TENANT_ID)))
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        records = result.scalars().all()
        by_id: dict[str, Stitch] = {}
        for r in records:
            if r.id not in by_id or r.tenant_id == tenant_id:
                by_id[r.id] = self._to_domain_model(r)
        return list(by_id.values())

    async def count_active_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> int:
        """Counts active Stitches visible to a tenant with scalar column projection."""
        stmt = (
            select(StitchRecord.id, StitchRecord.tenant_id, StitchRecord.is_active)
            .where(StitchRecord.tenant_id.in_((tenant_id, PLATFORM_TENANT_ID)))
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        active_by_id: dict[str, bool] = {}
        for stitch_id, row_tenant_id, is_active in result.all():
            if stitch_id not in active_by_id or row_tenant_id == tenant_id:
                active_by_id[stitch_id] = bool(is_active)
        return sum(1 for active in active_by_id.values() if active)

    async def list_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> list[Stitch]:
        """List all active Stitches matching a tenant (or PLATFORM_TENANT_ID) and canonical_event_type."""
        stmt = (
            select(StitchRecord)
            .where(StitchRecord.tenant_id.in_((tenant_id, PLATFORM_TENANT_ID)))
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        records = result.scalars().all()
        by_id: dict[str, Stitch] = {}
        for r in records:
            if r.id not in by_id or r.tenant_id == tenant_id:
                by_id[r.id] = self._to_domain_model(r)
        return [
            s
            for s in by_id.values()
            if s.canonical_event_type == canonical_event_type and s.is_active
        ]

    async def list_by_mapping_spec_id(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> list[Stitch]:
        """List all Stitches referencing a specific mapping_spec_id."""
        stmt = (
            select(StitchRecord)
            .where(
                StitchRecord.tenant_id.in_((tenant_id, PLATFORM_TENANT_ID)),
                StitchRecord.mapping_spec_id == mapping_spec_id,
            )
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        records = result.scalars().all()
        return [self._to_domain_model(r) for r in records]

    async def list_owned_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> list[Stitch]:
        """Lists strictly tenant-owned Stitches (excludes platform-shared blueprints)."""
        stmt = (
            select(StitchRecord)
            .where(StitchRecord.tenant_id == tenant_id)
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def delete(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> None:
        """Deletes a Stitch record for a tenant and appends a DELETE changelog delta if deleted."""
        stmt = (
            delete(StitchRecord)
            .where(
                StitchRecord.id == stitch_id,
                StitchRecord.tenant_id == tenant_id,
            )
            .returning(StitchRecord.id)
        )
        deleted_id = (await self.session.execute(stmt)).scalar_one_or_none()
        if deleted_id is None:
            return
        await record_config_changelog_entry(
            self.session,
            event_id=generate_id(SystemIdPrefix.GENERIC),
            app_id=IP_CONFIG_APP_ID,
            tenant_id=tenant_id,
            entity_type=IpConfigEntityType.STITCH.value,
            entity_id=stitch_id,
            action=ConfigChangeAction.DELETE.value,
            checksum=compute_payload_checksum({}),
            payload={},
        )


__all__ = ["SqlAlchemyStitchRepository"]
