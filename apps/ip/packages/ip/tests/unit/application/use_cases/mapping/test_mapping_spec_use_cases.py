"""Unit tests for declarative MappingSpec domain aggregate and control plane use cases."""

from __future__ import annotations

from collections.abc import Sequence
from types import TracebackType
from typing import cast

import pytest
from identity.domain.identity_context import PLATFORM_TENANT_ID
from ip.engine.application.use_cases.mapping.mapping_spec_use_cases import (
    GetMappingSpecQuery,
    GetMappingSpecUseCase,
    ListMappingSpecsQuery,
    ListMappingSpecsUseCase,
    MappingRuleDTO,
    SaveMappingSpecCommand,
    SaveMappingSpecUseCase,
)
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.enums import IpEventType
from ip.engine.domain.exceptions import DuplicateConnectionFingerprintError, Result
from ip.engine.domain.mapping import MappingRule, MappingRuleType, MappingSpec
from ip.engine.domain.mapping.events import MappingSpecSavedEvent
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.connection_entity_repository_port import (
    ConnectionEntityRepositoryPort,
)
from ip.engine.ports.outbound.connection_policy_repository_port import (
    ConnectionPolicyRepositoryPort,
)
from ip.engine.ports.outbound.connection_repository_port import ConnectionRepositoryPort
from ip.engine.ports.outbound.mapping_spec_repository_port import (
    MappingSpecRepositoryPort,
)
from ip.engine.ports.outbound.stitch_repository_port import StitchRepositoryPort
from ip.engine.ports.outbound.sync_run_repository_port import SyncRunRepositoryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort
from ip.engine.ports.outbound.webhook_endpoint_repository_port import (
    WebhookEndpointRepositoryPort,
)
from seedwork.domain.types import JsonDict


class _InMemoryConnectionRepo(ConnectionRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, Connection] = {}

    def add_stub(self, connection_id: str, tenant_id: str) -> Connection:
        conn = Connection(
            id=connection_id,
            tenant_id=tenant_id,
            app_id="kafka",
            name=f"Conn {connection_id}",
            auth_type=AuthType.NO_AUTH,
            connection_fingerprint=f"fp_{connection_id}",
            status=ConnectionStatus.ACTIVE,
        )
        self.items[connection_id] = conn
        return conn

    async def save(
        self, connection: Connection
    ) -> Result[Connection, DuplicateConnectionFingerprintError]:
        self.items[connection.id] = connection
        return Result.ok(connection)

    async def get_by_id(self, connection_id: str) -> Connection | None:
        return self.items.get(connection_id)

    async def get_by_id_for_update(self, connection_id: str) -> Connection | None:
        return self.items.get(connection_id)

    async def get_by_fingerprint(self, tenant_id: str, fingerprint: str) -> Connection | None:
        return None

    async def list_by_tenant(
        self, tenant_id: str, status: ConnectionStatus | None = None
    ) -> Sequence[Connection]:
        return [
            c
            for c in self.items.values()
            if c.tenant_id == tenant_id and (status is None or c.status == status)
        ]

    async def list_statuses_by_tenant(self, tenant_id: str) -> list[ConnectionStatus]:
        return [conn.status for conn in await self.list_by_tenant(tenant_id)]

    async def delete(self, connection: Connection) -> None:
        self.items.pop(connection.id, None)

    async def delete_by_id(self, connection_id: str) -> None:
        self.items.pop(connection_id, None)


class _InMemoryMappingSpecRepository(MappingSpecRepositoryPort):
    def __init__(self) -> None:
        self.specs: dict[str, MappingSpec] = {}

    async def save(self, spec: MappingSpec) -> None:
        self.specs[spec.id] = spec

    async def get_by_id(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> MappingSpec | None:
        spec = self.specs.get(mapping_spec_id)
        if spec is not None and spec.tenant_id == tenant_id:
            return spec
        return None

    async def get_by_target(
        self,
        *,
        tenant_id: str,
        source_type: str,
        target_connection_id: str,
        target_entity_name: str,
    ) -> MappingSpec | None:
        for s in self.specs.values():
            if (
                s.tenant_id == tenant_id
                and s.source_type == source_type
                and s.target_connection_id == target_connection_id
                and s.target_entity_name == target_entity_name
            ):
                return s
        return None

    async def delete(self, spec: MappingSpec) -> None:
        existing = self.specs.get(spec.id)
        if existing is not None and existing.tenant_id == spec.tenant_id:
            del self.specs[spec.id]

    async def list_by_tenant(
        self,
        *,
        tenant_id: str,
        source_type: str | None = None,
        target_connection_id: str | None = None,
    ) -> list[MappingSpec]:
        return [
            spec
            for spec in self.specs.values()
            if spec.tenant_id == tenant_id
            and (source_type is None or spec.source_type == source_type)
            and (target_connection_id is None or spec.target_connection_id == target_connection_id)
        ]


class _InMemoryStitchRepo(StitchRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, Stitch] = {}

    async def save(self, stitch: Stitch) -> None:
        self.items[stitch.id] = stitch

    async def get_by_id(self, *, tenant_id: str, stitch_id: str) -> Stitch | None:
        s = self.items.get(stitch_id)
        if s and s.tenant_id in (tenant_id, PLATFORM_TENANT_ID):
            return s
        return None

    async def get_by_id_global(self, *, stitch_id: str) -> Stitch | None:
        return self.items.get(stitch_id)

    async def list_owned_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return [s for s in self.items.values() if s.tenant_id == tenant_id]

    async def list_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return [s for s in self.items.values() if s.tenant_id in (tenant_id, PLATFORM_TENANT_ID)]

    async def count_active_by_tenant(self, *, tenant_id: str) -> int:
        return sum(1 for s in await self.list_by_tenant(tenant_id=tenant_id) if s.is_active)

    async def list_for_event(self, *, tenant_id: str, canonical_event_type: str) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.canonical_event_type == canonical_event_type and s.is_active
        ]

    async def list_by_mapping_spec_id(
        self, *, tenant_id: str, mapping_spec_id: str
    ) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id in (tenant_id, PLATFORM_TENANT_ID)
            and s.mapping_spec_id == mapping_spec_id
        ]

    async def delete(self, *, tenant_id: str, stitch_id: str) -> None:
        _ = tenant_id
        self.items.pop(stitch_id, None)


class _StubControlPlaneUoW(IpControlPlaneUnitOfWorkPort):
    connections: _InMemoryConnectionRepo
    mapping_specs: _InMemoryMappingSpecRepository
    stitches: _InMemoryStitchRepo

    def __init__(self) -> None:
        self.connections = _InMemoryConnectionRepo()
        self.mapping_specs = _InMemoryMappingSpecRepository()
        self.stitches = _InMemoryStitchRepo()
        self.connection_policies = cast(ConnectionPolicyRepositoryPort, None)
        self.entities = cast(ConnectionEntityRepositoryPort, None)
        self.sync_runs = cast(SyncRunRepositoryPort, None)
        self.webhook_endpoints = cast(WebhookEndpointRepositoryPort, None)
        self.committed = False
        self.rolled_back = False

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True

    async def __aenter__(self) -> _StubControlPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()
        else:
            await self.commit()


def test_mapping_spec_domain_creation_emits_saved_event() -> None:
    rules = (
        MappingRule(
            target_field="device_identifier",
            rule_type=MappingRuleType.DIRECT,
            source_field="device_id",
        ),
        MappingRule(
            target_field="protocol_version",
            rule_type=MappingRuleType.CONSTANT,
            constant_value="2.0",
        ),
        MappingRule(
            target_field="destination_account_id",
            rule_type=MappingRuleType.GEM_LOOKUP,
            source_field="account_id",
            gem_entity_domain="canonical.account",
        ),
        MappingRule(
            target_field="internal_notes",
            rule_type=MappingRuleType.IGNORE,
        ),
    )

    spec = MappingSpec(
        id="ip_fmap_12345678",
        tenant_id="tenant_gamma",
        name="Device Telemetry Translation",
        description="Maps canonical device reading to destination schema",
        source_type="canonical.device_reading",
        target_connection_id="conn_dest_kafka",
        target_entity_name="devices.telemetry.inbound",
        rules=rules,
    )
    spec.record_saved()

    assert spec.id.startswith("ip_fmap_")
    assert spec.tenant_id == "tenant_gamma"
    assert spec.name == "Device Telemetry Translation"
    assert len(spec.rules) == 4

    events = spec.pull_domain_events()
    assert len(events) == 1
    event = events[0]
    assert event.event_name == IpEventType.MAPPING_SPEC_SAVED
    assert isinstance(event, MappingSpecSavedEvent)
    assert event.mapping_spec_id == spec.id


def test_mapping_spec_projection_transforms_payload() -> None:
    rules = (
        MappingRule(
            target_field="destination_device_id",
            rule_type=MappingRuleType.DIRECT,
            source_field="device_id",
        ),
        MappingRule(
            target_field="system_source",
            rule_type=MappingRuleType.CONSTANT,
            constant_value="IP_PLATFORM",
        ),
        MappingRule(
            target_field="ignored_field",
            rule_type=MappingRuleType.IGNORE,
        ),
    )

    spec = MappingSpec(
        id="ip_fmap_12345678",
        tenant_id="tenant_gamma",
        name="Device Telemetry Translation",
        description="Maps canonical device reading to destination schema",
        source_type="canonical.device_reading",
        target_connection_id="conn_dest_kafka",
        target_entity_name="devices.telemetry.inbound",
        rules=rules,
    )

    source_payload: JsonDict = {
        "device_id": "DEV-9942",
        "raw_reading": 42.5,
        "internal_metadata": "confidential",
    }

    projected = spec.project(source_payload)

    assert projected == {
        "destination_device_id": "DEV-9942",
        "system_source": "IP_PLATFORM",
    }
    assert "ignored_field" not in projected
    assert "internal_metadata" not in projected


@pytest.mark.asyncio
async def test_save_mapping_spec_use_case_persists_new_spec() -> None:
    uow = _StubControlPlaneUoW()
    uow.connections.add_stub("conn_kafka_out", "tenant_alpha")
    use_case = SaveMappingSpecUseCase(uow=uow)

    cmd = SaveMappingSpecCommand(
        tenant_id="tenant_alpha",
        name="Sensor Data Mapper",
        description="Projects sensor data to destination topic",
        source_type="canonical.sensor_reading.v1",
        target_connection_id="conn_kafka_out",
        target_entity_name="sensor.readings.wire",
        rules=(
            MappingRuleDTO(
                target_field="sensor_id",
                rule_type="DIRECT",
                source_field="sensor_identifier",
            ),
            MappingRuleDTO(
                target_field="schema_rev",
                rule_type="CONSTANT",
                constant_value="v1.0",
            ),
        ),
    )

    result = await use_case.execute(cmd)

    assert result.is_ok
    dto = result.unwrap()
    assert dto.id.startswith("ip_fmap_")
    assert dto.tenant_id == "tenant_alpha"
    assert dto.name == "Sensor Data Mapper"
    assert len(dto.rules) == 2
    assert uow.committed

    saved = await uow.mapping_specs.get_by_id(tenant_id="tenant_alpha", mapping_spec_id=dto.id)
    assert saved is not None
    assert saved.target_entity_name == "sensor.readings.wire"


@pytest.mark.asyncio
async def test_save_mapping_spec_updates_existing_spec() -> None:
    uow = _StubControlPlaneUoW()
    uow.connections.add_stub("conn_kafka_1", "tenant_beta")
    use_case = SaveMappingSpecUseCase(uow=uow)

    first_cmd = SaveMappingSpecCommand(
        tenant_id="tenant_beta",
        name="Initial Mapper",
        description="Initial version",
        source_type="canonical.reading.v1",
        target_connection_id="conn_kafka_1",
        target_entity_name="reading.topic",
        rules=(
            MappingRuleDTO(
                target_field="dest_val",
                rule_type="DIRECT",
                source_field="val",
            ),
        ),
    )
    first_res = await use_case.execute(first_cmd)
    assert first_res.is_ok
    spec_id = first_res.unwrap().id

    update_cmd = SaveMappingSpecCommand(
        mapping_spec_id=spec_id,
        tenant_id="tenant_beta",
        name="Updated Mapper",
        description="Updated version with extra constant",
        source_type="canonical.reading.v1",
        target_connection_id="conn_kafka_1",
        target_entity_name="reading.topic",
        rules=(
            MappingRuleDTO(
                target_field="dest_val",
                rule_type="DIRECT",
                source_field="val",
            ),
            MappingRuleDTO(
                target_field="status_flag",
                rule_type="CONSTANT",
                constant_value="READY",
            ),
        ),
    )
    update_res = await use_case.execute(update_cmd)
    assert update_res.is_ok
    updated_dto = update_res.unwrap()
    assert updated_dto.id == spec_id
    assert updated_dto.name == "Updated Mapper"
    assert len(updated_dto.rules) == 2


@pytest.mark.asyncio
async def test_get_mapping_spec_returns_error_when_missing() -> None:
    uow = _StubControlPlaneUoW()
    use_case = GetMappingSpecUseCase(uow=uow)

    result = await use_case.execute(
        GetMappingSpecQuery(tenant_id="tenant_delta", mapping_spec_id="nonexistent_id")
    )
    assert result.is_err
    assert result.unwrap_err().code.value == "MAPPING_SPEC_NOT_FOUND"


@pytest.mark.asyncio
async def test_list_mapping_specs_filters_by_connection() -> None:
    uow = _StubControlPlaneUoW()
    uow.connections.add_stub("conn_kafka_a", "tenant_omega")
    uow.connections.add_stub("conn_kafka_b", "tenant_omega")
    save_uc = SaveMappingSpecUseCase(uow=uow)
    list_uc = ListMappingSpecsUseCase(uow=uow)

    await save_uc.execute(
        SaveMappingSpecCommand(
            tenant_id="tenant_omega",
            name="Spec A",
            description="",
            source_type="canonical.a.v1",
            target_connection_id="conn_kafka_a",
            target_entity_name="topic_a",
            rules=(),
        )
    )
    await save_uc.execute(
        SaveMappingSpecCommand(
            tenant_id="tenant_omega",
            name="Spec B",
            description="",
            source_type="canonical.b.v1",
            target_connection_id="conn_kafka_b",
            target_entity_name="topic_b",
            rules=(),
        )
    )

    all_specs = await list_uc.execute(ListMappingSpecsQuery(tenant_id="tenant_omega"))
    assert len(all_specs) == 2

    filtered = await list_uc.execute(
        ListMappingSpecsQuery(tenant_id="tenant_omega", target_connection_id="conn_kafka_a")
    )
    assert len(filtered) == 1
    assert filtered[0].target_connection_id == "conn_kafka_a"


@pytest.mark.asyncio
async def test_save_mapping_spec_rejects_duplicate_target_field() -> None:
    uow = _StubControlPlaneUoW()
    uow.connections.add_stub("conn_kafka_dup", "tenant_dup")
    save_uc = SaveMappingSpecUseCase(uow=uow)

    res = await save_uc.execute(
        SaveMappingSpecCommand(
            tenant_id="tenant_dup",
            name="Duplicate Rule Spec",
            description="",
            source_type="CANONICAL_ASSET",
            target_connection_id="conn_kafka_dup",
            target_entity_name="assets",
            rules=(
                MappingRuleDTO(target_field="code", rule_type="DIRECT", source_field="a"),
                MappingRuleDTO(target_field="code", rule_type="CONSTANT", constant_value="X"),
            ),
        )
    )
    assert res.is_err
    assert res.unwrap_err().code.value == "INVALID_CONFIG"


@pytest.mark.asyncio
async def test_save_mapping_spec_rejects_target_collision_with_conflict() -> None:
    uow = _StubControlPlaneUoW()
    uow.connections.add_stub("conn_kafka_col", "tenant_col")
    save_uc = SaveMappingSpecUseCase(uow=uow)

    first = await save_uc.execute(
        SaveMappingSpecCommand(
            tenant_id="tenant_col",
            name="Spec 1",
            description="",
            source_type="CANONICAL_ASSET",
            target_connection_id="conn_kafka_col",
            target_entity_name="assets",
            rules=(),
        )
    )
    assert first.is_ok

    second = await save_uc.execute(
        SaveMappingSpecCommand(
            tenant_id="tenant_col",
            name="Spec 2",
            description="",
            source_type="CANONICAL_ASSET",
            target_connection_id="conn_kafka_col",
            target_entity_name="assets_other",
            rules=(),
        )
    )
    assert second.is_ok

    collision = await save_uc.execute(
        SaveMappingSpecCommand(
            mapping_spec_id=second.unwrap().id,
            tenant_id="tenant_col",
            name="Spec 2 Colliding",
            description="",
            source_type="CANONICAL_ASSET",
            target_connection_id="conn_kafka_col",
            target_entity_name="assets",
            rules=(),
        )
    )
    assert collision.is_err
    assert collision.unwrap_err().code.value == "MAPPING_SPEC_CONFLICT"
