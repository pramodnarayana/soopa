"""In-memory Data Plane registry storing locally synced Connection & ConnectionPolicy metadata."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.ports.outbound.runtime_config_registry_port import (
    IpRuntimeConfigRegistryPort,
    SyncedConnectionMetadataDTO,
    SyncedConnectionPolicyDTO,
)


class InMemoryIpRuntimeConfigRegistry(IpRuntimeConfigRegistryPort):
    """Tenant-isolated in-memory store hydrated exclusively by Dynamic Watch (`include_shared=False`)."""

    def __init__(self) -> None:
        self._connections: dict[tuple[str, str], SyncedConnectionMetadataDTO] = {}
        self._policies_by_id: dict[tuple[str, str], SyncedConnectionPolicyDTO] = {}
        self._policies_by_connection: dict[tuple[str, str], SyncedConnectionPolicyDTO] = {}

    def get_connection(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionMetadataDTO | None:
        return self._connections.get((tenant_id, connection_id))

    def get_connection_policy(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionPolicyDTO | None:
        return self._policies_by_connection.get((tenant_id, connection_id))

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


__all__ = ["InMemoryIpRuntimeConfigRegistry"]
