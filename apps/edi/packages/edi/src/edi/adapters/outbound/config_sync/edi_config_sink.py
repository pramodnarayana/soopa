"""EDI ConfigApplySinkPort applying Dynamic Watch snapshots & deltas atomically."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import aclosing
from datetime import datetime
from functools import lru_cache
from typing import ClassVar, Protocol, cast

import structlog
from database.router import DatabaseRouterPort
from seedwork.domain.types import JsonDict
from sqlalchemy import DateTime, delete, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import DeclarativeBase, Mapped

from config_sync.domain.dtos import (
    ConfigCursor,
    ConfigDeltaEvent,
    ConfigEntityRecord,
    ConfigSnapshot,
)
from config_sync.domain.enums import ConfigChangeAction
from config_sync.domain.monotonic_guard import MonotonicCatalogState
from config_sync.ports.config_apply_sink_port import ConfigApplySinkPort
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.replication.graph import EntitySpecProtocol, topological_layers
from edi.ports.outbound.tenant_port import TenantPort

logger = structlog.get_logger(__name__)


class _ConfigModel(Protocol):
    __tablename__: ClassVar[str]
    id: Mapped[str]
    tenant_id: Mapped[str | None]


class _ActivableConfigModel(_ConfigModel, Protocol):
    active: Mapped[bool]


@lru_cache(maxsize=32)
def _datetime_columns_for_model(model_cls: type[DeclarativeBase]) -> frozenset[str]:
    return frozenset(
        col.name for col in model_cls.__table__.columns if isinstance(col.type, DateTime)
    )


def _coerce_row_values(
    model_cls: type[DeclarativeBase],
    payload: JsonDict,
) -> dict[str, object]:
    datetime_cols = _datetime_columns_for_model(model_cls)
    row: dict[str, object] = {}
    for key, val in payload.items():
        if key in datetime_cols and isinstance(val, str):
            row[key] = datetime.fromisoformat(val)
        else:
            row[key] = val
    return row


async def _upsert_rows(
    session: AsyncSession,
    model_cls: type[DeclarativeBase],
    rows: list[dict[str, object]],
) -> None:
    if not rows:
        return
    stmt = pg_insert(model_cls).values(rows)
    update_cols = {
        col.name: stmt.excluded[col.name]
        for col in model_cls.__table__.columns
        if not col.primary_key
    }
    await session.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=update_cols))


class EdiConfigSink(ConfigApplySinkPort):
    """Applies verified EDI Dynamic Watch snapshots & deltas to the tenant DB + in-memory mirror."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        tenant_port: TenantPort,
        tenant_id: str,
        replication_graph: Mapping[str, EntitySpecProtocol],
    ) -> None:
        self._db_router = db_router
        self._tenant_port = tenant_port
        self._tenant_id = tenant_id
        self._replication_graph = replication_graph
        self._topological_layers: list[list[str]] = topological_layers(replication_graph)
        self._reverse_topological_layers: list[list[str]] = list(reversed(self._topological_layers))
        self._mirror = MonotonicCatalogState(app_id=EDI_CONFIG_APP_ID, tenant_id=tenant_id)

    @property
    def mirror(self) -> MonotonicCatalogState:
        return self._mirror

    async def get_current_cursor(self, *, app_id: str, tenant_id: str) -> ConfigCursor:
        del app_id, tenant_id
        return self._mirror.current_cursor

    async def apply_snapshot(self, snapshot: ConfigSnapshot) -> None:
        shard_name, shard_dsn = await self._tenant_port.resolve_shard(self._tenant_id)
        by_type: dict[str, list[ConfigEntityRecord]] = {}
        for rec in snapshot.entities:
            by_type.setdefault(rec.entity_type, []).append(rec)

        tenant_gen = self._db_router.get_tenant_session(self._tenant_id, shard_name, shard_dsn)
        async with aclosing(tenant_gen) as tenant_ctx:
            session = await tenant_ctx.__anext__()
            try:
                # Phase 1: Deactivate existing outbound routes inside this transaction so the
                # partial unique index (`ix_outbound_routes_unique_partner_account_txn`) never
                # collides during replacements or swaps, while preserving FK references until
                # Phase 2 re-points them.
                outbound_route_spec = self._replication_graph.get("outbound_route")
                if outbound_route_spec is not None:
                    outbound_model = cast(
                        type[_ActivableConfigModel], outbound_route_spec.data_plane_model
                    )
                    await session.execute(
                        update(outbound_model)
                        .where(
                            outbound_model.tenant_id == self._tenant_id,
                            outbound_model.active.is_(True),
                        )
                        .values(active=False)
                    )
                    await session.flush()

                # Phase 2: Upsert all retained/new rows in forward topological order (parents
                # before children) so FKs point to the latest parents and active flags restore.
                for layer in self._topological_layers:
                    for entity_key in layer:
                        spec = self._replication_graph[entity_key]
                        records = by_type.get(entity_key, [])
                        if records:
                            target_model_cls = cast(type[DeclarativeBase], spec.data_plane_model)
                            rows = [
                                _coerce_row_values(target_model_cls, r.payload) for r in records
                            ]
                            await _upsert_rows(session, target_model_cls, rows)
                        await session.flush()

                # Phase 3: Delete stale rows in reverse topological order (children before parents).
                for layer in self._reverse_topological_layers:
                    for entity_key in layer:
                        spec = self._replication_graph[entity_key]
                        target_model = cast(type[_ConfigModel], spec.data_plane_model)
                        keep_ids = {
                            r.entity_id
                            for r in by_type.get(entity_key, [])
                            if r.tenant_id == self._tenant_id
                        }
                        del_stmt = delete(target_model).where(
                            target_model.tenant_id == self._tenant_id
                        )
                        if keep_ids:
                            del_stmt = del_stmt.where(target_model.id.not_in(list(keep_ids)))
                        await session.execute(del_stmt)

                await session.commit()
            except Exception:
                await session.rollback()
                raise

        self._mirror.apply_snapshot(snapshot)
        logger.info(
            "edi_config_snapshot_applied",
            tenant_id=self._tenant_id,
            version=snapshot.version,
            entity_count=len(snapshot.entities),
        )

    async def apply_delta(self, delta: ConfigDeltaEvent) -> None:
        if delta.cursor <= self._mirror.current_cursor:
            logger.debug(
                "edi_config_delta_dropped_stale",
                tenant_id=self._tenant_id,
                entity_type=delta.entity_type,
                entity_id=delta.entity_id,
                incoming_cursor=delta.cursor.encode(),
                current_cursor=self._mirror.current_cursor.encode(),
            )
            return

        spec = self._replication_graph.get(delta.entity_type)
        if spec is None:
            logger.error(
                "edi_config_delta_unknown_entity_type",
                tenant_id=self._tenant_id,
                entity_type=delta.entity_type,
                entity_id=delta.entity_id,
            )
            return

        shard_name, shard_dsn = await self._tenant_port.resolve_shard(self._tenant_id)
        tenant_gen = self._db_router.get_tenant_session(self._tenant_id, shard_name, shard_dsn)
        async with aclosing(tenant_gen) as tenant_ctx:
            session = await tenant_ctx.__anext__()
            try:
                if delta.action == ConfigChangeAction.DELETE:
                    target_model = cast(type[_ConfigModel], spec.data_plane_model)
                    await session.execute(
                        delete(target_model).where(
                            target_model.id == delta.entity_id,
                            target_model.tenant_id == delta.tenant_id,
                        )
                    )
                else:
                    target_model_cls = cast(type[DeclarativeBase], spec.data_plane_model)
                    row = _coerce_row_values(target_model_cls, delta.payload)
                    if row.get("id") is None:
                        row["id"] = delta.entity_id
                    if row.get("tenant_id") is None:
                        row["tenant_id"] = delta.tenant_id
                    await _upsert_rows(session, target_model_cls, [row])
                await session.commit()
            except Exception:
                await session.rollback()
                raise

        self._mirror.apply_delta(delta)
        logger.info(
            "edi_config_delta_applied",
            tenant_id=self._tenant_id,
            entity_type=delta.entity_type,
            entity_id=delta.entity_id,
            action=delta.action.value,
            version=delta.version,
        )


__all__ = ["EdiConfigSink"]
