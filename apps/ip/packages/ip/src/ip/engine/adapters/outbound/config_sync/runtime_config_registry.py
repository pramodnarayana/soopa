"""In-memory Data Plane registry storing locally synced Connection, Policy & MappingSpec config."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.ports.outbound.runtime_config_registry_port import (
    IpRuntimeConfigRegistryPort,
    SyncedConnectionEntityDTO,
    SyncedConnectionMetadataDTO,
    SyncedConnectionPolicyDTO,
    SyncedMappingSpecDTO,
)


class InMemoryIpRuntimeConfigRegistry(IpRuntimeConfigRegistryPort):
    """Tenant-isolated in-memory store hydrated exclusively by Dynamic Watch (`include_shared=False`)."""

    def __init__(self) -> None:
        self._connections: dict[tuple[str, str], SyncedConnectionMetadataDTO] = {}
        self._entities_by_id: dict[tuple[str, str], SyncedConnectionEntityDTO] = {}
        self._entities_by_stream: dict[tuple[str, str, str], SyncedConnectionEntityDTO] = {}
        self._policies_by_id: dict[tuple[str, str], SyncedConnectionPolicyDTO] = {}
        self._policies_by_connection: dict[tuple[str, str], SyncedConnectionPolicyDTO] = {}
        self._mapping_specs: dict[tuple[str, str], SyncedMappingSpecDTO] = {}

    def get_connection(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionMetadataDTO | None:
        return self._connections.get((tenant_id, connection_id))

    def get_connection_entity(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> SyncedConnectionEntityDTO | None:
        return self._entities_by_stream.get((tenant_id, connection_id, stream_name))

    def get_connection_policy(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionPolicyDTO | None:
        return self._policies_by_connection.get((tenant_id, connection_id))

    def get_mapping_spec(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> SyncedMappingSpecDTO | None:
        return self._mapping_specs.get((tenant_id, mapping_spec_id))

    def upsert_connection(self, metadata: SyncedConnectionMetadataDTO) -> None:
        self._connections[(metadata.tenant_id, metadata.id)] = metadata

    def remove_connection(self, *, tenant_id: str, connection_id: str) -> None:
        self._connections.pop((tenant_id, connection_id), None)

    def replace_tenant_connections(
        self,
        *,
        tenant_id: str,
        connections: Sequence[SyncedConnectionMetadataDTO],
    ) -> None:
        for key in [k for k in self._connections if k[0] == tenant_id]:
            del self._connections[key]
        for conn in connections:
            if conn.tenant_id == tenant_id:
                self._connections[(conn.tenant_id, conn.id)] = conn

    def upsert_connection_entity(self, entity: SyncedConnectionEntityDTO) -> None:
        previous = self._entities_by_id.get((entity.tenant_id, entity.id))
        if previous is not None and (
            previous.connection_id != entity.connection_id
            or previous.stream_name != entity.stream_name
        ):
            self._entities_by_stream.pop(
                (previous.tenant_id, previous.connection_id, previous.stream_name), None
            )
        self._entities_by_id[(entity.tenant_id, entity.id)] = entity
        self._entities_by_stream[(entity.tenant_id, entity.connection_id, entity.stream_name)] = (
            entity
        )

    def remove_connection_entity(self, *, tenant_id: str, entity_id: str) -> None:
        removed = self._entities_by_id.pop((tenant_id, entity_id), None)
        if removed is not None:
            key = (tenant_id, removed.connection_id, removed.stream_name)
            current = self._entities_by_stream.get(key)
            if current is not None and current.id == entity_id:
                del self._entities_by_stream[key]

    def replace_tenant_connection_entities(
        self,
        *,
        tenant_id: str,
        entities: Sequence[SyncedConnectionEntityDTO],
    ) -> None:
        for id_key in [k for k in self._entities_by_id if k[0] == tenant_id]:
            del self._entities_by_id[id_key]
        for stream_key in [k for k in self._entities_by_stream if k[0] == tenant_id]:
            del self._entities_by_stream[stream_key]
        for entity in entities:
            if entity.tenant_id == tenant_id:
                self._entities_by_id[(entity.tenant_id, entity.id)] = entity
                self._entities_by_stream[
                    (entity.tenant_id, entity.connection_id, entity.stream_name)
                ] = entity

    def upsert_connection_policy(self, policy: SyncedConnectionPolicyDTO) -> None:
        previous = self._policies_by_id.get((policy.tenant_id, policy.id))
        if previous is not None and previous.connection_id != policy.connection_id:
            self._policies_by_connection.pop((previous.tenant_id, previous.connection_id), None)
        self._policies_by_id[(policy.tenant_id, policy.id)] = policy
        self._policies_by_connection[(policy.tenant_id, policy.connection_id)] = policy

    def remove_connection_policy(self, *, tenant_id: str, policy_id: str) -> None:
        removed = self._policies_by_id.pop((tenant_id, policy_id), None)
        if removed is not None:
            current = self._policies_by_connection.get((tenant_id, removed.connection_id))
            if current is not None and current.id == policy_id:
                del self._policies_by_connection[(tenant_id, removed.connection_id)]

    def replace_tenant_policies(
        self,
        *,
        tenant_id: str,
        policies: Sequence[SyncedConnectionPolicyDTO],
    ) -> None:
        for key in [k for k in self._policies_by_id if k[0] == tenant_id]:
            del self._policies_by_id[key]
        for key in [k for k in self._policies_by_connection if k[0] == tenant_id]:
            del self._policies_by_connection[key]
        for policy in policies:
            if policy.tenant_id == tenant_id:
                self._policies_by_id[(policy.tenant_id, policy.id)] = policy
                self._policies_by_connection[(policy.tenant_id, policy.connection_id)] = policy

    def upsert_mapping_spec(self, spec: SyncedMappingSpecDTO) -> None:
        self._mapping_specs[(spec.tenant_id, spec.id)] = spec

    def remove_mapping_spec(self, *, tenant_id: str, mapping_spec_id: str) -> None:
        self._mapping_specs.pop((tenant_id, mapping_spec_id), None)

    def replace_tenant_mapping_specs(
        self,
        *,
        tenant_id: str,
        specs: Sequence[SyncedMappingSpecDTO],
    ) -> None:
        for key in [k for k in self._mapping_specs if k[0] == tenant_id]:
            del self._mapping_specs[key]
        for spec in specs:
            if spec.tenant_id == tenant_id:
                self._mapping_specs[(spec.tenant_id, spec.id)] = spec


__all__ = ["InMemoryIpRuntimeConfigRegistry"]
