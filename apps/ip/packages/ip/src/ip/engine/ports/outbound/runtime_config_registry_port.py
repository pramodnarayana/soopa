"""Outbound port and immutable DTOs for locally synced IP Connection & ConnectionPolicy metadata."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from seedwork.domain.types import JsonDict

from ip.engine.domain.connection.enums import AuthType, ConnectionStatus


@dataclass(frozen=True, kw_only=True)
class SyncedConnectionMetadataDTO:
    """Non-secret Connection metadata replicated to Data Plane workers over Dynamic Watch."""

    id: str
    tenant_id: str
    app_id: str
    name: str
    auth_type: AuthType
    public_config: JsonDict = field(default_factory=dict)
    status: ConnectionStatus = ConnectionStatus.ACTIVE
    updated_at: str = ""


@dataclass(frozen=True, kw_only=True)
class SyncedConnectionPolicyDTO:
    """Operational ConnectionPolicy replicated to Data Plane workers over Dynamic Watch."""

    id: str
    tenant_id: str
    connection_id: str
    max_query_window_days: int = 1
    max_query_window_hours: int | None = None
    min_query_window_minutes: int = 15
    max_entities_per_call: int = 100
    max_records_per_batch: int = 10000
    supports_wildcard_queries: bool = False
    max_concurrency: int = 2
    rate_limit_rpm: int = 60
    cooldown_seconds_between_calls: float = 0.0
    blackout_cron_schedule: str | None = None
    blackout_duration_minutes: int = 0
    vendor_quirks: JsonDict = field(default_factory=dict)
    is_enabled: bool = True


class IpRuntimeConfigRegistryPort(Protocol):
    """Tenant-scoped in-memory registry of locally synced IP Connection & ConnectionPolicy config."""

    def get_connection(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionMetadataDTO | None: ...

    def get_connection_policy(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionPolicyDTO | None: ...

    def upsert_connection(self, metadata: SyncedConnectionMetadataDTO) -> None: ...

    def remove_connection(self, *, tenant_id: str, connection_id: str) -> None: ...

    def replace_tenant_connections(
        self,
        *,
        tenant_id: str,
        connections: Sequence[SyncedConnectionMetadataDTO],
    ) -> None: ...

    def upsert_connection_policy(self, policy: SyncedConnectionPolicyDTO) -> None: ...

    def remove_connection_policy(self, *, tenant_id: str, policy_id: str) -> None: ...

    def replace_tenant_policies(
        self,
        *,
        tenant_id: str,
        policies: Sequence[SyncedConnectionPolicyDTO],
    ) -> None: ...


__all__ = [
    "IpRuntimeConfigRegistryPort",
    "SyncedConnectionMetadataDTO",
    "SyncedConnectionPolicyDTO",
]
