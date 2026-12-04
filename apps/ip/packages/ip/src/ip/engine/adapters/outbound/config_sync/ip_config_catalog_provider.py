"""IP Control Plane ConfigCatalogProviderPort serving topological REPLICATION_GRAPH snapshots & deltas."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import assert_never

from database.config_changelog import (
    ensure_repeatable_read_snapshot,
    get_latest_config_changelog_cursor_in_session,
)
from ip.engine.domain.config_payloads import (
    connection_entity_to_config_payload,
    connection_policy_to_config_payload,
    connection_to_config_payload,
    mapping_spec_to_config_payload,
    stitch_to_config_payload,
)
from ip.engine.domain.config_replication_graph import (
    IP_REPLICATION_GRAPH,
    topological_replication_order,
)
from ip.engine.domain.enums import IP_CONFIG_APP_ID, IpConfigEntityType
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort
from seedwork.domain.types import JsonDict
from sqlalchemy.ext.asyncio import AsyncSession

from config_sync.domain.checksum import compute_payload_checksum, compute_snapshot_checksum
from config_sync.domain.dtos import (
    ConfigCursor,
    ConfigDeltaEvent,
    ConfigEntityRecord,
    ConfigSnapshot,
)
from config_sync.ports.config_catalog_provider_port import ConfigCatalogProviderPort
from config_sync.ports.config_changelog_port import ConfigChangelogRepositoryPort

SessionScopeFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]
ControlPlaneUowFactory = Callable[[AsyncSession], IpControlPlaneUnitOfWorkPort]

_REPLICATED_ENTITY_TYPES: frozenset[str] = frozenset(
    node.entity_type.value for node in IP_REPLICATION_GRAPH
)


class IpConfigCatalogProvider(ConfigCatalogProviderPort):
    """Serves tenant-scoped config snapshots & deltas in REPLICATION_GRAPH order (`include_shared=False`)."""

    def __init__(
        self,
        *,
        session_factory: SessionScopeFactory,
        changelog_repo: ConfigChangelogRepositoryPort,
        cp_uow_factory: ControlPlaneUowFactory,
    ) -> None:
        self._session_scope = session_factory
        self._changelog_repo = changelog_repo
        self._cp_uow_factory = cp_uow_factory

    @property
    def app_id(self) -> str:
        return IP_CONFIG_APP_ID

    @staticmethod
    def _wrap_entity(
        entity_type: IpConfigEntityType,
        *,
        entity_id: str,
        tenant_id: str,
        payload: JsonDict,
    ) -> ConfigEntityRecord:
        return ConfigEntityRecord(
            entity_type=entity_type.value,
            entity_id=entity_id,
            tenant_id=tenant_id,
            payload=payload,
            checksum=compute_payload_checksum(payload),
        )

    async def _collect_entities_for_type(
        self,
        uow: IpControlPlaneUnitOfWorkPort,
        *,
        entity_type: IpConfigEntityType,
        tenant_id: str,
    ) -> list[ConfigEntityRecord]:
        if entity_type == IpConfigEntityType.CONNECTION:
            conns = await uow.connections.list_by_tenant(tenant_id)
            return [
                self._wrap_entity(
                    entity_type,
                    entity_id=c.id,
                    tenant_id=c.tenant_id,
                    payload=connection_to_config_payload(c),
                )
                for c in sorted(conns, key=lambda x: x.id)
            ]

        if entity_type == IpConfigEntityType.CONNECTION_ENTITY:
            entities = await uow.entities.list_by_tenant(tenant_id)
            return [
                self._wrap_entity(
                    entity_type,
                    entity_id=e.id,
                    tenant_id=e.tenant_id,
                    payload=connection_entity_to_config_payload(e),
                )
                for e in sorted(entities, key=lambda x: x.id)
            ]

        if entity_type == IpConfigEntityType.MAPPING_SPEC:
            specs = await uow.mapping_specs.list_by_tenant(tenant_id=tenant_id)
            return [
                self._wrap_entity(
                    entity_type,
                    entity_id=s.id,
                    tenant_id=s.tenant_id,
                    payload=mapping_spec_to_config_payload(s),
                )
                for s in sorted(specs, key=lambda x: x.id)
            ]

        if entity_type == IpConfigEntityType.CONNECTION_POLICY:
            policies = await uow.connection_policies.list_by_tenant(tenant_id)
            return [
                self._wrap_entity(
                    entity_type,
                    entity_id=p.id,
                    tenant_id=p.tenant_id,
                    payload=connection_policy_to_config_payload(p),
                )
                for p in sorted(policies, key=lambda x: x.id)
            ]

        if entity_type == IpConfigEntityType.STITCH:
            # Strict include_shared=False: tenant shards receive ONLY tenant-owned Stitch rows.
            stitches = await uow.stitches.list_owned_by_tenant(tenant_id=tenant_id)
            return [
                self._wrap_entity(
                    entity_type,
                    entity_id=st.id,
                    tenant_id=st.tenant_id,
                    payload=stitch_to_config_payload(st),
                )
                for st in sorted(stitches, key=lambda x: x.id)
            ]

        assert_never(entity_type)

    async def get_tenant_snapshot(self, *, tenant_id: str) -> ConfigSnapshot:
        entities: list[ConfigEntityRecord] = []
        ordered_graph = topological_replication_order(IP_REPLICATION_GRAPH)
        async with self._session_scope() as session:
            # Lock-free REPEATABLE READ snapshot prevents torn reads across topological layers.
            await ensure_repeatable_read_snapshot(session)
            txid, version = await get_latest_config_changelog_cursor_in_session(
                session,
                app_id=IP_CONFIG_APP_ID,
                tenant_id=tenant_id,
                shared_tenant_ids=(),
            )
            uow = self._cp_uow_factory(session)
            for node in ordered_graph:
                entities.extend(
                    await self._collect_entities_for_type(
                        uow,
                        entity_type=node.entity_type,
                        tenant_id=tenant_id,
                    )
                )

        frozen_entities = tuple(entities)
        return ConfigSnapshot(
            app_id=IP_CONFIG_APP_ID,
            tenant_id=tenant_id,
            version=version,
            txid=txid,
            entities=frozen_entities,
            checksum=compute_snapshot_checksum(frozen_entities),
        )

    async def get_deltas_since(
        self, *, tenant_id: str, since_cursor: ConfigCursor
    ) -> list[ConfigDeltaEvent]:
        """Return strictly tenant-owned deltas for entities declared in IP_REPLICATION_GRAPH."""
        raw_deltas = await self._changelog_repo.get_deltas_since(
            app_id=IP_CONFIG_APP_ID,
            tenant_id=tenant_id,
            since_cursor=since_cursor,
        )
        # Enforce strict include_shared=False and graph membership even if the underlying
        # shared changelog_repo is configured with global platform broadcast IDs.
        return [
            delta
            for delta in raw_deltas
            if delta.tenant_id == tenant_id and delta.entity_type in _REPLICATED_ENTITY_TYPES
        ]


__all__ = [
    "IP_CONFIG_APP_ID",
    "ControlPlaneUowFactory",
    "IpConfigCatalogProvider",
    "IpConfigEntityType",
]
