"""SQLAlchemy repository adapter for strictly tenant-owned Stitch aggregates (`ip.stitches`)."""

from __future__ import annotations

from datetime import UTC, datetime

import structlog
from config_sync.domain.checksum import compute_payload_checksum
from config_sync.domain.enums import ConfigChangeAction
from ip.engine.adapters.outbound.database.base_repository import GlobalSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.control_plane import (
    ConnectionEntityRecord,
    StitchConnectionBindingRecord,
    StitchRecord,
)
from ip.engine.domain.config_payloads import stitch_to_config_payload
from ip.engine.domain.enums import IP_CONFIG_APP_ID, IpConfigEntityType
from ip.engine.domain.stitch.blueprint import BlueprintEventRoute
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
from ip.engine.ports.outbound.stitch_repository_port import StitchRepositoryPort
from seedwork.domain.types import JsonDict
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database.config_changelog import record_config_changelog_entry

logger = structlog.get_logger(__name__)

_FAIL_CLOSED_CONDITION = ConditionGroup(any=())


class SqlAlchemyStitchRepository(GlobalSqlAlchemyRepository, StitchRepositoryPort):
    """PostgreSQL SQLAlchemy implementation of StitchRepositoryPort (`include_shared=False`)."""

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
    def _parse_event_routes(
        raw: object,
        *,
        stitch_id: str,
        tenant_id: str,
    ) -> tuple[BlueprintEventRoute, ...]:
        if not isinstance(raw, list):
            return ()
        routes: list[BlueprintEventRoute] = []
        for item in raw:
            if not isinstance(item, dict):
                logger.error(
                    "stitch_db_event_route_corrupted",
                    tenant_id=tenant_id,
                    stitch_id=stitch_id,
                )
                continue
            ev = item.get("canonical_event_type")
            handler = item.get("target_handler_id")
            if isinstance(ev, str) and ev.strip() and isinstance(handler, str) and handler.strip():
                idem = item.get("idempotency_key_field")
                conc = item.get("concurrency_key_field")
                routes.append(
                    BlueprintEventRoute(
                        canonical_event_type=ev.strip(),
                        target_handler_id=handler.strip(),
                        idempotency_key_field=idem.strip() if isinstance(idem, str) else "",
                        concurrency_key_field=conc.strip() if isinstance(conc, str) else "",
                    )
                )
        return tuple(routes)

    @staticmethod
    def _serialize_event_routes(stitch: Stitch) -> list[JsonDict]:
        return [
            {
                "canonical_event_type": route.canonical_event_type,
                "target_handler_id": route.target_handler_id,
                "idempotency_key_field": route.idempotency_key_field,
                "concurrency_key_field": route.concurrency_key_field,
            }
            for route in stitch.event_routes
        ]

    @staticmethod
    def _to_domain_model(record: StitchRecord) -> Stitch:
        grouped_bindings: dict[str, list[str]] = {}
        ordered_rows = sorted(record.bindings, key=lambda b: (b.slot_key, b.position))
        for binding in ordered_rows:
            grouped_bindings.setdefault(binding.slot_key, []).append(binding.connection_id)

        try:
            parsed_status = StitchStatus(record.status)
        except ValueError:
            logger.error(
                "stitch_db_status_corrupted_fail_closed",
                tenant_id=record.tenant_id,
                stitch_id=record.id,
                raw_status=record.status,
            )
            parsed_status = StitchStatus.PAUSED

        return Stitch(
            id=record.id,
            tenant_id=record.tenant_id,
            blueprint_id=record.blueprint_id,
            blueprint_version=record.blueprint_version,
            canonical_event_type=record.canonical_event_type,
            status=parsed_status,
            name=record.name,
            description=record.description,
            bindings={k: tuple(v) for k, v in grouped_bindings.items()},
            source_connection_entity_id=record.source_connection_entity_id,
            source_canonical_type=record.source_canonical_type,
            mapping_spec_id=record.mapping_spec_id,
            condition=SqlAlchemyStitchRepository._parse_condition(
                record.condition,
                stitch_id=record.id,
                tenant_id=record.tenant_id,
            ),
            config=dict(record.config) if isinstance(record.config, dict) else {},
            idempotency_key_field=record.idempotency_key_field,
            concurrency_key_field=record.concurrency_key_field,
            event_routes=SqlAlchemyStitchRepository._parse_event_routes(
                record.event_routes,
                stitch_id=record.id,
                tenant_id=record.tenant_id,
            ),
        )

    @staticmethod
    def _build_binding_rows(stitch: Stitch, now: datetime) -> list[StitchConnectionBindingRecord]:
        rows: list[StitchConnectionBindingRecord] = []
        for slot_key, conn_ids in sorted(stitch.bindings.items()):
            for position, conn_id in enumerate(conn_ids):
                rows.append(
                    StitchConnectionBindingRecord(
                        stitch_id=stitch.id,
                        tenant_id=stitch.tenant_id,
                        slot_key=slot_key,
                        connection_id=conn_id,
                        position=position,
                        created_at=now,
                    )
                )
        return rows

    @staticmethod
    def _to_orm_model(stitch: Stitch, now: datetime) -> StitchRecord:
        return StitchRecord(
            id=stitch.id,
            tenant_id=stitch.tenant_id,
            blueprint_id=stitch.blueprint_id,
            blueprint_version=stitch.blueprint_version,
            canonical_event_type=stitch.canonical_event_type,
            status=stitch.status.value,
            name=stitch.name,
            description=stitch.description,
            source_connection_entity_id=stitch.source_connection_entity_id,
            source_canonical_type=stitch.source_canonical_type,
            mapping_spec_id=stitch.mapping_spec_id,
            condition=stitch.condition.to_dict() if stitch.condition is not None else None,
            config=dict(stitch.config),
            event_routes=SqlAlchemyStitchRepository._serialize_event_routes(stitch),
            idempotency_key_field=stitch.idempotency_key_field,
            concurrency_key_field=stitch.concurrency_key_field,
            created_at=now,
            updated_at=now,
        )

    @staticmethod
    def _update_record_from_domain(
        record: StitchRecord,
        stitch: Stitch,
        now: datetime,
    ) -> None:
        record.blueprint_id = stitch.blueprint_id
        record.blueprint_version = stitch.blueprint_version
        record.canonical_event_type = stitch.canonical_event_type
        record.status = stitch.status.value
        record.name = stitch.name
        record.description = stitch.description
        record.source_connection_entity_id = stitch.source_connection_entity_id
        record.source_canonical_type = stitch.source_canonical_type
        record.mapping_spec_id = stitch.mapping_spec_id
        record.condition = stitch.condition.to_dict() if stitch.condition is not None else None
        record.config = dict(stitch.config)
        record.event_routes = SqlAlchemyStitchRepository._serialize_event_routes(stitch)
        record.idempotency_key_field = stitch.idempotency_key_field
        record.concurrency_key_field = stitch.concurrency_key_field
        record.updated_at = now

    async def save(self, stitch: Stitch) -> None:
        """Atomically upserts Stitch + slot bindings, flushes before changelog, and drains events."""
        now = datetime.now(UTC)
        stmt = (
            select(StitchRecord)
            .options(selectinload(StitchRecord.bindings))
            .where(
                StitchRecord.id == stitch.id,
                StitchRecord.tenant_id == stitch.tenant_id,
            )
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()

        if record is None:
            record = self._to_orm_model(stitch, now)
            self.session.add(record)
            await self.session.flush()
        else:
            self._update_record_from_domain(record, stitch, now)
            await self.session.execute(
                delete(StitchConnectionBindingRecord).where(
                    StitchConnectionBindingRecord.stitch_id == stitch.id,
                    StitchConnectionBindingRecord.tenant_id == stitch.tenant_id,
                )
            )
            await self.session.flush()

        for binding_row in self._build_binding_rows(stitch, now):
            self.session.add(binding_row)
        # Flush parent + child bindings BEFORE emitting changelog so FK/RESTRICT failures abort cleanly.
        await self.session.flush()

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
        """Retrieves a strictly tenant-owned Stitch by ID (`include_shared=False`)."""
        stmt = (
            select(StitchRecord)
            .options(selectinload(StitchRecord.bindings))
            .where(
                StitchRecord.id == stitch_id,
                StitchRecord.tenant_id == tenant_id,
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
        connection_id: str | None = None,
        blueprint_id: str | None = None,
        status: StitchStatus | None = None,
    ) -> list[Stitch]:
        """Lists strictly tenant-owned Stitches with optional filter predicates."""
        stmt = (
            select(StitchRecord)
            .options(selectinload(StitchRecord.bindings))
            .where(StitchRecord.tenant_id == tenant_id)
        )
        if blueprint_id is not None:
            stmt = stmt.where(StitchRecord.blueprint_id == blueprint_id)
        if status is not None:
            stmt = stmt.where(StitchRecord.status == status.value)
        if connection_id is not None:
            bound_ids = select(StitchConnectionBindingRecord.stitch_id).where(
                StitchConnectionBindingRecord.tenant_id == tenant_id,
                StitchConnectionBindingRecord.connection_id == connection_id,
            )
            sourced_entity_ids = select(ConnectionEntityRecord.id).where(
                ConnectionEntityRecord.tenant_id == tenant_id,
                ConnectionEntityRecord.connection_id == connection_id,
            )
            stmt = stmt.where(
                or_(
                    StitchRecord.id.in_(bound_ids),
                    StitchRecord.source_connection_entity_id.in_(sourced_entity_ids),
                )
            )
        stmt = stmt.order_by(StitchRecord.id.asc())
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def count_active_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> int:
        """Counts strictly tenant-owned ACTIVE Stitches."""
        stmt = select(func.count(StitchRecord.id)).where(
            StitchRecord.tenant_id == tenant_id,
            StitchRecord.status == StitchStatus.ACTIVE.value,
        )
        count = (await self.session.execute(stmt)).scalar_one()
        return int(count)

    async def list_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> list[Stitch]:
        """Lists all ACTIVE tenant-owned Stitches matching an event type (primary or route)."""
        stmt = (
            select(StitchRecord)
            .options(selectinload(StitchRecord.bindings))
            .where(
                StitchRecord.tenant_id == tenant_id,
                StitchRecord.status == StitchStatus.ACTIVE.value,
            )
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        stitches = [self._to_domain_model(r) for r in result.scalars().all()]
        return [s for s in stitches if s.route_for_event(canonical_event_type) is not None]

    async def list_by_mapping_spec_id(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> list[Stitch]:
        """Lists strictly tenant-owned Stitches referencing a specific mapping_spec_id."""
        stmt = (
            select(StitchRecord)
            .options(selectinload(StitchRecord.bindings))
            .where(
                StitchRecord.tenant_id == tenant_id,
                StitchRecord.mapping_spec_id == mapping_spec_id,
            )
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def list_by_connection_id(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> list[Stitch]:
        """Lists all tenant-owned Stitches binding or sourcing a given connection ID."""
        return await self.list_by_tenant(tenant_id=tenant_id, connection_id=connection_id)

    async def list_by_source_connection_entity_id(
        self,
        *,
        tenant_id: str,
        connection_entity_id: str,
    ) -> list[Stitch]:
        """Lists all tenant-owned Stitches sourcing a specific ConnectionEntity."""
        stmt = (
            select(StitchRecord)
            .options(selectinload(StitchRecord.bindings))
            .where(
                StitchRecord.tenant_id == tenant_id,
                StitchRecord.source_connection_entity_id == connection_entity_id,
            )
            .order_by(StitchRecord.id.asc())
        )
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def delete(self, stitch: Stitch) -> None:
        """Deletes a tenant-owned Stitch, draining domain events and appending DELETE changelog."""
        stmt = (
            delete(StitchRecord)
            .where(
                StitchRecord.id == stitch.id,
                StitchRecord.tenant_id == stitch.tenant_id,
            )
            .returning(StitchRecord.id)
        )
        deleted_id = (await self.session.execute(stmt)).scalar_one_or_none()
        if deleted_id is None:
            return
        self._drain_events(stitch, default_tenant_id=stitch.tenant_id)
        await record_config_changelog_entry(
            self.session,
            event_id=generate_id(SystemIdPrefix.GENERIC),
            app_id=IP_CONFIG_APP_ID,
            tenant_id=stitch.tenant_id,
            entity_type=IpConfigEntityType.STITCH.value,
            entity_id=stitch.id,
            action=ConfigChangeAction.DELETE.value,
            checksum=compute_payload_checksum({}),
            payload={},
        )


__all__ = ["SqlAlchemyStitchRepository"]
