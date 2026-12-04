"""Outbound port and immutable DTOs for locally synced IP Connection, Policy & MappingSpec config."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.connection.stream_schema import StreamField
from ip.engine.domain.mapping.enums import MappingRuleType
from ip.engine.domain.mapping.mapping_spec import MappingRule, MappingSpec
from ip.engine.domain.replication.enums import CursorKind, SyncMode
from ip.engine.domain.replication.stream_definition import StreamDefinition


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


@dataclass(frozen=True, kw_only=True)
class SyncedMappingRuleDTO:
    """Immutable field mapping rule replicated to Data Plane workers over Dynamic Watch."""

    target_field: str
    rule_type: MappingRuleType = MappingRuleType.DIRECT
    source_field: str | None = None
    constant_value: JsonValue = None
    gem_entity_domain: str | None = None

    def to_domain(self) -> MappingRule:
        return MappingRule(
            target_field=self.target_field,
            rule_type=self.rule_type,
            source_field=self.source_field,
            constant_value=self.constant_value,
            gem_entity_domain=self.gem_entity_domain,
        )


@dataclass(frozen=True, kw_only=True)
class SyncedMappingSpecDTO:
    """Immutable declarative MappingSpec replicated to Data Plane workers over Dynamic Watch."""

    id: str
    tenant_id: str
    name: str
    description: str = ""
    source_type: str
    target_connection_id: str
    target_entity_name: str
    rules: tuple[SyncedMappingRuleDTO, ...] = ()
    is_active: bool = True

    def to_domain(self) -> MappingSpec:
        return MappingSpec(
            id=self.id,
            tenant_id=self.tenant_id,
            name=self.name,
            description=self.description,
            source_type=self.source_type,
            target_connection_id=self.target_connection_id,
            target_entity_name=self.target_entity_name,
            rules=tuple(r.to_domain() for r in self.rules),
            is_active=self.is_active,
        )


@dataclass(frozen=True, kw_only=True)
class SyncedConnectionEntityDTO:
    """Subscribed ConnectionEntity metadata replicated to Data Plane workers over Dynamic Watch."""

    id: str
    tenant_id: str
    connection_id: str
    stream_name: str
    canonical_entity_type: str | None = None
    sync_mode: SyncMode = SyncMode.INCREMENTAL
    primary_key: tuple[str, ...] = ()
    fields: tuple[StreamField, ...] = ()
    cursor_field: str | None = None
    is_enabled: bool = True

    def to_stream_definition(self) -> StreamDefinition:
        pk_tuples = tuple(
            tuple(part for part in pk.split(".") if part)
            for pk in self.primary_key
            if pk and pk.strip()
        )
        if not pk_tuples:
            pk_tuples = (("id",),)

        cursor_tuple: tuple[str, ...] | None = None
        cursor_kind = CursorKind.STRING
        if self.cursor_field and self.cursor_field.strip():
            cursor_name = self.cursor_field.strip()
            cursor_tuple = tuple(part for part in cursor_name.split(".") if part)
            field_def = next((f for f in self.fields if f.name == cursor_name), None)
            data_type = field_def.data_type.lower() if field_def else ""
            if data_type in ("datetime", "date-time", "timestamp", "date"):
                cursor_kind = CursorKind.DATETIME
            elif data_type in ("integer", "int", "bigint"):
                cursor_kind = CursorKind.INTEGER
            elif cursor_name.lower() in (
                "updated_at",
                "created_at",
                "timestamp",
                "last_reading_time",
                "reading_timestamp",
                "emitted_at",
                "modified_at",
            ):
                cursor_kind = CursorKind.DATETIME

        return StreamDefinition(
            stream=self.stream_name,
            primary_key=pk_tuples,
            cursor_field=cursor_tuple,
            cursor_kind=cursor_kind,
            sync_mode=self.sync_mode,
        )


class IpRuntimeConfigRegistryPort(Protocol):
    """Tenant-scoped in-memory registry of locally synced IP Connection, Entity, Policy & MappingSpec config."""

    def get_connection(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionMetadataDTO | None: ...

    def get_connection_entity(
        self,
        *,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> SyncedConnectionEntityDTO | None: ...

    def get_connection_policy(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> SyncedConnectionPolicyDTO | None: ...

    def get_mapping_spec(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> SyncedMappingSpecDTO | None: ...

    def upsert_connection(self, metadata: SyncedConnectionMetadataDTO) -> None: ...

    def remove_connection(self, *, tenant_id: str, connection_id: str) -> None: ...

    def replace_tenant_connections(
        self,
        *,
        tenant_id: str,
        connections: Sequence[SyncedConnectionMetadataDTO],
    ) -> None: ...

    def upsert_connection_entity(self, entity: SyncedConnectionEntityDTO) -> None: ...

    def remove_connection_entity(self, *, tenant_id: str, entity_id: str) -> None: ...

    def replace_tenant_connection_entities(
        self,
        *,
        tenant_id: str,
        entities: Sequence[SyncedConnectionEntityDTO],
    ) -> None: ...

    def upsert_connection_policy(self, policy: SyncedConnectionPolicyDTO) -> None: ...

    def remove_connection_policy(self, *, tenant_id: str, policy_id: str) -> None: ...

    def replace_tenant_policies(
        self,
        *,
        tenant_id: str,
        policies: Sequence[SyncedConnectionPolicyDTO],
    ) -> None: ...

    def upsert_mapping_spec(self, spec: SyncedMappingSpecDTO) -> None: ...

    def remove_mapping_spec(self, *, tenant_id: str, mapping_spec_id: str) -> None: ...

    def replace_tenant_mapping_specs(
        self,
        *,
        tenant_id: str,
        specs: Sequence[SyncedMappingSpecDTO],
    ) -> None: ...


__all__ = [
    "IpRuntimeConfigRegistryPort",
    "SyncedConnectionEntityDTO",
    "SyncedConnectionMetadataDTO",
    "SyncedConnectionPolicyDTO",
    "SyncedMappingRuleDTO",
    "SyncedMappingSpecDTO",
]
