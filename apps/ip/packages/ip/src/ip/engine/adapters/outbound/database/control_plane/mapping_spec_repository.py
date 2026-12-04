"""SQLAlchemy repository adapter for MappingSpec aggregates in the Control Plane (`ip.mapping_specs`)."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog
from config_sync.domain.checksum import compute_payload_checksum
from config_sync.domain.enums import ConfigChangeAction
from ip.engine.adapters.outbound.database.base_repository import GlobalSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.control_plane import MappingSpecRecord
from ip.engine.domain.config_payloads import mapping_spec_to_config_payload
from ip.engine.domain.enums import IP_CONFIG_APP_ID, IpConfigEntityType
from ip.engine.domain.mapping.enums import MappingRuleType
from ip.engine.domain.mapping.mapping_spec import MappingRule, MappingSpec
from ip.engine.ports.outbound.mapping_spec_repository_port import MappingSpecRepositoryPort
from seedwork.domain.types import JsonDict
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.config_changelog import record_config_changelog_entry

logger = structlog.get_logger(__name__)


class SqlAlchemyMappingSpecRepository(GlobalSqlAlchemyRepository, MappingSpecRepositoryPort):
    """PostgreSQL SQLAlchemy implementation of MappingSpecRepositoryPort."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _rules_to_domain(raw_rules: list[JsonDict]) -> tuple[MappingRule, ...]:
        result: list[MappingRule] = []
        for r in raw_rules:
            raw_rule_type = r.get("rule_type")
            rule_type_str = (
                raw_rule_type.strip().upper()
                if isinstance(raw_rule_type, str) and raw_rule_type.strip()
                else ""
            )
            try:
                rule_type = MappingRuleType(rule_type_str)
            except ValueError as exc:
                logger.error(
                    "mapping_spec_invalid_persisted_rule_type",
                    rule_type=raw_rule_type,
                    target_field=r.get("target_field"),
                )
                raise ValueError(
                    f"Unsupported persisted MappingRuleType '{raw_rule_type}'."
                ) from exc

            raw_source = r.get("source_field")
            raw_gem_domain = r.get("gem_entity_domain")
            result.append(
                MappingRule(
                    target_field=str(r.get("target_field") or ""),
                    rule_type=rule_type,
                    source_field=str(raw_source) if raw_source is not None else None,
                    constant_value=r.get("constant_value"),
                    gem_entity_domain=(str(raw_gem_domain) if raw_gem_domain is not None else None),
                )
            )
        return tuple(result)

    @staticmethod
    def _rules_to_orm(rules: tuple[MappingRule, ...]) -> list[JsonDict]:
        return [
            {
                "target_field": r.target_field,
                "rule_type": r.rule_type.value,
                "source_field": r.source_field,
                "constant_value": r.constant_value,
                "gem_entity_domain": r.gem_entity_domain,
            }
            for r in rules
        ]

    @staticmethod
    def _to_domain_model(record: MappingSpecRecord) -> MappingSpec:
        return MappingSpec(
            id=record.id,
            tenant_id=record.tenant_id,
            name=record.name,
            description=record.description,
            source_type=record.source_type,
            target_connection_id=record.target_connection_id,
            target_entity_name=record.target_entity_name,
            rules=SqlAlchemyMappingSpecRepository._rules_to_domain(record.rules),
            is_active=record.is_active,
        )

    @staticmethod
    def _to_orm_model(spec: MappingSpec, now: datetime) -> MappingSpecRecord:
        return MappingSpecRecord(
            id=spec.id,
            tenant_id=spec.tenant_id,
            name=spec.name,
            description=spec.description,
            source_type=spec.source_type,
            target_connection_id=spec.target_connection_id,
            target_entity_name=spec.target_entity_name,
            rules=SqlAlchemyMappingSpecRepository._rules_to_orm(spec.rules),
            is_active=spec.is_active,
            created_at=now,
            updated_at=now,
        )

    @staticmethod
    def _update_record_from_domain(
        record: MappingSpecRecord,
        spec: MappingSpec,
        now: datetime,
    ) -> None:
        record.name = spec.name
        record.description = spec.description
        record.source_type = spec.source_type
        record.target_connection_id = spec.target_connection_id
        record.target_entity_name = spec.target_entity_name
        record.rules = SqlAlchemyMappingSpecRepository._rules_to_orm(spec.rules)
        record.is_active = spec.is_active
        record.updated_at = now

    async def save(self, spec: MappingSpec) -> None:
        now = datetime.now(UTC)
        stmt = select(MappingSpecRecord).where(
            MappingSpecRecord.id == spec.id,
            MappingSpecRecord.tenant_id == spec.tenant_id,
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()

        if record is None:
            self.session.add(self._to_orm_model(spec, now))
        else:
            self._update_record_from_domain(record, spec, now)

        self._drain_events(spec, default_tenant_id=spec.tenant_id)
        payload = mapping_spec_to_config_payload(spec)
        await record_config_changelog_entry(
            self.session,
            event_id=generate_id(SystemIdPrefix.GENERIC),
            app_id=IP_CONFIG_APP_ID,
            tenant_id=spec.tenant_id,
            entity_type=IpConfigEntityType.MAPPING_SPEC.value,
            entity_id=spec.id,
            action=ConfigChangeAction.UPSERT.value,
            checksum=compute_payload_checksum(payload),
            payload=dict(payload),
        )
        await self.session.flush()

    async def get_by_id(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> MappingSpec | None:
        stmt = select(MappingSpecRecord).where(
            MappingSpecRecord.id == mapping_spec_id,
            MappingSpecRecord.tenant_id == tenant_id,
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()
        return self._to_domain_model(record) if record is not None else None

    async def get_by_target(
        self,
        *,
        tenant_id: str,
        source_type: str,
        target_connection_id: str,
        target_entity_name: str,
    ) -> MappingSpec | None:
        stmt = (
            select(MappingSpecRecord)
            .where(
                MappingSpecRecord.tenant_id == tenant_id,
                MappingSpecRecord.source_type == source_type,
                MappingSpecRecord.target_connection_id == target_connection_id,
                MappingSpecRecord.target_entity_name == target_entity_name,
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()
        return self._to_domain_model(record) if record is not None else None

    async def list_by_tenant(
        self,
        *,
        tenant_id: str,
        source_type: str | None = None,
        target_connection_id: str | None = None,
    ) -> list[MappingSpec]:
        stmt = select(MappingSpecRecord).where(MappingSpecRecord.tenant_id == tenant_id)
        if source_type:
            stmt = stmt.where(MappingSpecRecord.source_type == source_type)
        if target_connection_id:
            stmt = stmt.where(MappingSpecRecord.target_connection_id == target_connection_id)

        stmt = stmt.order_by(MappingSpecRecord.name.asc(), MappingSpecRecord.updated_at.desc())
        result = await self.session.execute(stmt)
        records = result.scalars().all()
        return [self._to_domain_model(r) for r in records]

    async def delete(self, spec: MappingSpec) -> None:
        """Deletes a MappingSpec aggregate, draining domain events and changelog deltas."""
        stmt = (
            delete(MappingSpecRecord)
            .where(
                MappingSpecRecord.id == spec.id,
                MappingSpecRecord.tenant_id == spec.tenant_id,
            )
            .returning(MappingSpecRecord.id)
        )
        deleted_res = await self.session.execute(stmt)
        deleted_id = deleted_res.scalar_one_or_none()
        self._drain_events(spec, default_tenant_id=spec.tenant_id)
        if deleted_id is None:
            return
        await record_config_changelog_entry(
            self.session,
            event_id=generate_id(SystemIdPrefix.GENERIC),
            app_id=IP_CONFIG_APP_ID,
            tenant_id=spec.tenant_id,
            entity_type=IpConfigEntityType.MAPPING_SPEC.value,
            entity_id=spec.id,
            action=ConfigChangeAction.DELETE.value,
            checksum=compute_payload_checksum({}),
            payload={},
        )
        await self.session.flush()
