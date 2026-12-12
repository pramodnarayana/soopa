"""SQLAlchemy repository adapter for GlobalEntityMap (GEM) aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.data_plane.mappers import entity_map_to_domain
from ip.engine.adapters.outbound.database.models.data_plane import GlobalEntityMapModel
from ip.engine.domain.normalization.enums import GemMatchStatus
from ip.engine.domain.normalization.events import GemMappingResolvedEvent
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from sqlalchemy import case, func, literal_column, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement


class SqlAlchemyGlobalEntityMapRepository(
    TenantSqlAlchemyRepository, GlobalEntityMapRepositoryPort
):
    """Repository persisting and querying GlobalEntityMap crosswalk aggregates."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_domain_model(orm: GlobalEntityMapModel) -> GlobalEntityMap:
        return entity_map_to_domain(orm)

    @staticmethod
    def _to_orm_model(entity_map: GlobalEntityMap) -> GlobalEntityMapModel:
        return GlobalEntityMapModel(
            id=entity_map.id,
            tenant_id=entity_map.tenant_id,
            trace_id=entity_map.trace_id,
            correlation_id=entity_map.correlation_id,
            parent_trace_id=entity_map.parent_trace_id,
            original_trace_id=entity_map.original_trace_id,
            replay_count=entity_map.replay_count,
            entity_domain=str(entity_map.entity_domain),
            canonical_id=entity_map.canonical_id,
            source_connection_id=entity_map.source_connection_id,
            source_entity_id=entity_map.source_entity_id,
            dest_connection_id=entity_map.dest_connection_id,
            dest_entity_id=entity_map.dest_entity_id,
            natural_key=entity_map.natural_key,
            match_status=entity_map.match_status.value,
            created_at=entity_map.created_at,
            updated_at=entity_map.updated_at,
        )

    async def save(self, entity_map: GlobalEntityMap) -> None:
        unmatched_val = GemMatchStatus.UNMATCHED.value
        confirmed_val = GemMatchStatus.CONFIRMED.value
        incoming_status = entity_map.match_status.value

        # 1. Try updating an existing row in-place by primary ID (e.g. ConfirmGemMatch or
        #    Reconcile promoting a dest_connection_id=NULL row to a concrete destination).
        update_dest_conn_expr: ColumnElement[str | None]
        update_dest_entity_expr: ColumnElement[str | None]
        if incoming_status == unmatched_val:
            update_dest_conn_expr = case(
                (
                    GlobalEntityMapModel.match_status == confirmed_val,
                    GlobalEntityMapModel.dest_connection_id,
                ),
                else_=None,
            )
            update_dest_entity_expr = case(
                (
                    GlobalEntityMapModel.match_status == confirmed_val,
                    GlobalEntityMapModel.dest_entity_id,
                ),
                else_=None,
            )
        elif incoming_status == confirmed_val:
            update_dest_conn_expr = func.coalesce(
                entity_map.dest_connection_id,
                GlobalEntityMapModel.dest_connection_id,
            )
            update_dest_entity_expr = func.coalesce(
                entity_map.dest_entity_id,
                GlobalEntityMapModel.dest_entity_id,
            )
        else:
            update_dest_conn_expr = case(
                (
                    GlobalEntityMapModel.match_status == confirmed_val,
                    GlobalEntityMapModel.dest_connection_id,
                ),
                else_=func.coalesce(
                    entity_map.dest_connection_id,
                    GlobalEntityMapModel.dest_connection_id,
                ),
            )
            update_dest_entity_expr = case(
                (
                    GlobalEntityMapModel.match_status == confirmed_val,
                    GlobalEntityMapModel.dest_entity_id,
                ),
                else_=func.coalesce(
                    entity_map.dest_entity_id,
                    GlobalEntityMapModel.dest_entity_id,
                ),
            )

        update_stmt = (
            update(GlobalEntityMapModel)
            .where(
                GlobalEntityMapModel.id == entity_map.id,
                GlobalEntityMapModel.tenant_id == entity_map.tenant_id,
            )
            .values(
                canonical_id=entity_map.canonical_id,
                dest_connection_id=update_dest_conn_expr,
                dest_entity_id=update_dest_entity_expr,
                natural_key=func.coalesce(
                    entity_map.natural_key,
                    GlobalEntityMapModel.natural_key,
                ),
                match_status=case(
                    (
                        GlobalEntityMapModel.match_status == confirmed_val,
                        confirmed_val,
                    ),
                    else_=incoming_status,
                ),
                updated_at=entity_map.updated_at,
                trace_id=entity_map.trace_id,
                correlation_id=func.coalesce(
                    entity_map.correlation_id,
                    GlobalEntityMapModel.correlation_id,
                ),
                parent_trace_id=func.coalesce(
                    entity_map.parent_trace_id,
                    GlobalEntityMapModel.parent_trace_id,
                ),
                original_trace_id=func.coalesce(
                    entity_map.original_trace_id,
                    GlobalEntityMapModel.original_trace_id,
                ),
                replay_count=entity_map.replay_count,
            )
            .returning(GlobalEntityMapModel.id, GlobalEntityMapModel.match_status)
        )
        updated_res = await self._session.execute(update_stmt)
        updated_row = updated_res.one_or_none()

        if updated_row is not None:
            persisted_id: str = updated_row[0]
            persisted_status: str = updated_row[1]
        else:
            # 2. Atomic PostgreSQL upsert against uq_ip_entity_map_source_dest so concurrent
            #    workers never raise IntegrityError and never downgrade CONFIRMED or wipe natural_key.
            insert_stmt = pg_insert(GlobalEntityMapModel).values(
                id=entity_map.id,
                tenant_id=entity_map.tenant_id,
                trace_id=entity_map.trace_id,
                correlation_id=entity_map.correlation_id,
                parent_trace_id=entity_map.parent_trace_id,
                original_trace_id=entity_map.original_trace_id,
                replay_count=entity_map.replay_count,
                entity_domain=str(entity_map.entity_domain),
                canonical_id=entity_map.canonical_id,
                source_connection_id=entity_map.source_connection_id,
                source_entity_id=entity_map.source_entity_id,
                dest_connection_id=entity_map.dest_connection_id,
                dest_entity_id=entity_map.dest_entity_id,
                natural_key=entity_map.natural_key,
                match_status=incoming_status,
                created_at=entity_map.created_at,
                updated_at=entity_map.updated_at,
            )
            excluded = insert_stmt.excluded
            upsert_dest_conn_expr: ColumnElement[str | None]
            upsert_dest_entity_expr: ColumnElement[str | None]
            if incoming_status == unmatched_val:
                upsert_dest_conn_expr = case(
                    (
                        GlobalEntityMapModel.match_status == confirmed_val,
                        GlobalEntityMapModel.dest_connection_id,
                    ),
                    else_=None,
                )
                upsert_dest_entity_expr = case(
                    (
                        GlobalEntityMapModel.match_status == confirmed_val,
                        GlobalEntityMapModel.dest_entity_id,
                    ),
                    else_=None,
                )
            elif incoming_status == confirmed_val:
                upsert_dest_conn_expr = func.coalesce(
                    excluded.dest_connection_id,
                    GlobalEntityMapModel.dest_connection_id,
                )
                upsert_dest_entity_expr = func.coalesce(
                    excluded.dest_entity_id,
                    GlobalEntityMapModel.dest_entity_id,
                )
            else:
                upsert_dest_conn_expr = case(
                    (
                        GlobalEntityMapModel.match_status == confirmed_val,
                        GlobalEntityMapModel.dest_connection_id,
                    ),
                    else_=func.coalesce(
                        excluded.dest_connection_id,
                        GlobalEntityMapModel.dest_connection_id,
                    ),
                )
                upsert_dest_entity_expr = case(
                    (
                        GlobalEntityMapModel.match_status == confirmed_val,
                        GlobalEntityMapModel.dest_entity_id,
                    ),
                    else_=func.coalesce(
                        excluded.dest_entity_id,
                        GlobalEntityMapModel.dest_entity_id,
                    ),
                )

            upsert_stmt = insert_stmt.on_conflict_do_update(
                index_elements=[
                    GlobalEntityMapModel.tenant_id,
                    GlobalEntityMapModel.entity_domain,
                    GlobalEntityMapModel.source_connection_id,
                    GlobalEntityMapModel.source_entity_id,
                    literal_column("COALESCE(dest_connection_id, '')"),
                ],
                set_={
                    "canonical_id": excluded.canonical_id,
                    "dest_connection_id": upsert_dest_conn_expr,
                    "dest_entity_id": upsert_dest_entity_expr,
                    "natural_key": func.coalesce(
                        excluded.natural_key,
                        GlobalEntityMapModel.natural_key,
                    ),
                    "match_status": case(
                        (
                            GlobalEntityMapModel.match_status == confirmed_val,
                            confirmed_val,
                        ),
                        else_=excluded.match_status,
                    ),
                    "updated_at": excluded.updated_at,
                    "trace_id": excluded.trace_id,
                    "correlation_id": func.coalesce(
                        excluded.correlation_id,
                        GlobalEntityMapModel.correlation_id,
                    ),
                    "parent_trace_id": func.coalesce(
                        excluded.parent_trace_id,
                        GlobalEntityMapModel.parent_trace_id,
                    ),
                    "original_trace_id": func.coalesce(
                        excluded.original_trace_id,
                        GlobalEntityMapModel.original_trace_id,
                    ),
                    "replay_count": excluded.replay_count,
                },
            ).returning(GlobalEntityMapModel.id, GlobalEntityMapModel.match_status)
            upsert_res = await self._session.execute(upsert_stmt)
            upsert_row = upsert_res.one()
            persisted_id = upsert_row[0]
            persisted_status = upsert_row[1]

        if persisted_status == confirmed_val and incoming_status != confirmed_val:
            entity_map.pull_domain_events()
            entity_map.clear_trace_events()
        else:
            if persisted_id != entity_map.id:
                entity_map.id = persisted_id
                reconciled_events = [
                    replace(ev, gem_id=persisted_id)
                    if isinstance(ev, GemMappingResolvedEvent)
                    else ev
                    for ev in entity_map.pull_domain_events()
                ]
                for ev in reconciled_events:
                    entity_map.add_domain_event(ev)
            self._drain_trace_events(entity_map)
            self._drain_events(entity_map, default_tenant_id=entity_map.tenant_id)
        await self._session.flush()

    async def get_by_id(
        self,
        tenant_id: str,
        gem_id: str,
    ) -> GlobalEntityMap | None:
        stmt = (
            select(GlobalEntityMapModel)
            .where(
                GlobalEntityMapModel.tenant_id == tenant_id,
                GlobalEntityMapModel.id == gem_id,
            )
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        orm = result.scalar_one_or_none()
        if orm is None:
            return None
        return self._to_domain_model(orm)

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        stmt = (
            select(GlobalEntityMapModel)
            .where(
                GlobalEntityMapModel.tenant_id == tenant_id,
                GlobalEntityMapModel.entity_domain == str(entity_domain),
                GlobalEntityMapModel.source_connection_id == source_connection_id,
                GlobalEntityMapModel.source_entity_id == source_entity_id,
            )
            .order_by(GlobalEntityMapModel.created_at.desc())
            .limit(1)
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        orm = result.scalar_one_or_none()
        if orm is None:
            return None
        return self._to_domain_model(orm)

    async def get_by_source_and_dest(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str,
    ) -> GlobalEntityMap | None:
        stmt = (
            select(GlobalEntityMapModel)
            .where(
                GlobalEntityMapModel.tenant_id == tenant_id,
                GlobalEntityMapModel.entity_domain == str(entity_domain),
                GlobalEntityMapModel.source_connection_id == source_connection_id,
                GlobalEntityMapModel.source_entity_id == source_entity_id,
                GlobalEntityMapModel.dest_connection_id == dest_connection_id,
            )
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        orm = result.scalar_one_or_none()
        if orm is None:
            return None
        return self._to_domain_model(orm)

    async def get_by_canonical_id(
        self,
        tenant_id: str,
        canonical_id: str,
    ) -> Sequence[GlobalEntityMap]:
        stmt = select(GlobalEntityMapModel).where(
            GlobalEntityMapModel.tenant_id == tenant_id,
            GlobalEntityMapModel.canonical_id == canonical_id,
        )
        result = await self._session.execute(stmt)
        rows = result.scalars().all()
        return [self._to_domain_model(r) for r in rows]

    async def list_by_natural_key(
        self,
        tenant_id: str,
        entity_domain: str,
        natural_key: str,
    ) -> Sequence[GlobalEntityMap]:
        stmt = (
            select(GlobalEntityMapModel)
            .where(
                GlobalEntityMapModel.tenant_id == tenant_id,
                GlobalEntityMapModel.entity_domain == str(entity_domain),
                GlobalEntityMapModel.natural_key == natural_key,
            )
            .order_by(GlobalEntityMapModel.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def list_entries(
        self,
        tenant_id: str,
        *,
        entity_domain: str | None = None,
        source_connection_id: str | None = None,
        dest_connection_id: str | None = None,
        match_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[GlobalEntityMap]:
        stmt = select(GlobalEntityMapModel).where(GlobalEntityMapModel.tenant_id == tenant_id)
        if entity_domain is not None:
            stmt = stmt.where(GlobalEntityMapModel.entity_domain == str(entity_domain))
        if source_connection_id is not None:
            stmt = stmt.where(GlobalEntityMapModel.source_connection_id == source_connection_id)
        if dest_connection_id is not None:
            stmt = stmt.where(GlobalEntityMapModel.dest_connection_id == dest_connection_id)
        if match_status is not None:
            stmt = stmt.where(GlobalEntityMapModel.match_status == match_status)
        stmt = (
            stmt.order_by(
                GlobalEntityMapModel.created_at.desc(),
                GlobalEntityMapModel.id.asc(),
            )
            .offset(offset)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def list_by_source_ids(
        self,
        tenant_id: str,
        *,
        entity_domain: str,
        source_connection_id: str,
        source_entity_ids: Sequence[str],
    ) -> Sequence[GlobalEntityMap]:
        if not source_entity_ids:
            return ()
        stmt = (
            select(GlobalEntityMapModel)
            .where(
                GlobalEntityMapModel.tenant_id == tenant_id,
                GlobalEntityMapModel.entity_domain == str(entity_domain),
                GlobalEntityMapModel.source_connection_id == source_connection_id,
                GlobalEntityMapModel.source_entity_id.in_(tuple(source_entity_ids)),
            )
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[GlobalEntityMap]:
        stmt = (
            select(GlobalEntityMapModel)
            .where(
                GlobalEntityMapModel.trace_id == trace_id,
                GlobalEntityMapModel.tenant_id == tenant_id,
            )
            .order_by(GlobalEntityMapModel.created_at.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]
