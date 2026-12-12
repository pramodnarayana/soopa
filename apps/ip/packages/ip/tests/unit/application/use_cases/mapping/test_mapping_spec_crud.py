"""Unit tests for MappingSpec deletion and referential integrity guards."""

from __future__ import annotations

from collections.abc import Sequence
from types import TracebackType
from typing import cast

import pytest
from identity.domain.identity_context import PLATFORM_TENANT_ID
from ip.engine.application.use_cases.mapping.mapping_spec_use_cases import (
    DeleteMappingSpecCommand,
    DeleteMappingSpecUseCase,
)
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.exceptions import (
    DuplicateConnectionFingerprintError,
    IpErrorCode,
    Result,
)
from ip.engine.domain.mapping import MappingRule, MappingRuleType, MappingSpec
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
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


class _StubConnectionRepo(ConnectionRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, Connection] = {}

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

    async def delete(self, connection: Connection) -> None:
        self.items.pop(connection.id, None)

    async def delete_by_id(self, connection_id: str) -> None:
        self.items.pop(connection_id, None)

    async def list_statuses_by_tenant(self, tenant_id: str) -> list[ConnectionStatus]:
        return [conn.status for conn in await self.list_by_tenant(tenant_id)]


class _StubMappingSpecRepo(MappingSpecRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, MappingSpec] = {}

    async def save(self, spec: MappingSpec) -> None:
        self.items[spec.id] = spec

    async def get_by_id(self, *, tenant_id: str, mapping_spec_id: str) -> MappingSpec | None:
        spec = self.items.get(mapping_spec_id)
        if spec and spec.tenant_id == tenant_id:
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
        for spec in self.items.values():
            if (
                spec.tenant_id == tenant_id
                and spec.source_type == source_type
                and spec.target_connection_id == target_connection_id
                and spec.target_entity_name == target_entity_name
            ):
                return spec
        return None

    async def list_by_tenant(
        self,
        *,
        tenant_id: str,
        source_type: str | None = None,
        target_connection_id: str | None = None,
    ) -> list[MappingSpec]:
        return [s for s in self.items.values() if s.tenant_id == tenant_id]

    async def delete(self, spec: MappingSpec) -> None:
        if spec.id in self.items and self.items[spec.id].tenant_id == spec.tenant_id:
            del self.items[spec.id]


class _StubStitchRepo(StitchRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, Stitch] = {}

    async def save(self, stitch: Stitch) -> None:
        self.items[stitch.id] = stitch

    async def get_by_id(self, *, tenant_id: str, stitch_id: str) -> Stitch | None:
        s = self.items.get(stitch_id)
        if s and (s.tenant_id == tenant_id or s.tenant_id == PLATFORM_TENANT_ID):
            return s
        return None

    async def get_by_id_global(self, *, stitch_id: str) -> Stitch | None:
        return self.items.get(stitch_id)

    async def list_owned_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return [s for s in self.items.values() if s.tenant_id == tenant_id]

    async def list_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return [s for s in self.items.values() if s.tenant_id in (tenant_id, PLATFORM_TENANT_ID)]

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
        if stitch_id in self.items:
            del self.items[stitch_id]

    async def count_active_by_tenant(self, *, tenant_id: str) -> int:
        return sum(
            1 for stitch in await self.list_by_tenant(tenant_id=tenant_id) if stitch.is_active
        )


class _StubControlPlaneUoW(IpControlPlaneUnitOfWorkPort):
    connections: _StubConnectionRepo
    mapping_specs: _StubMappingSpecRepo
    stitches: _StubStitchRepo

    def __init__(self) -> None:
        self.connections = _StubConnectionRepo()
        self.mapping_specs = _StubMappingSpecRepo()
        self.stitches = _StubStitchRepo()
        self.connection_policies = cast(ConnectionPolicyRepositoryPort, None)
        self.entities = cast(ConnectionEntityRepositoryPort, None)
        self.sync_runs = cast(SyncRunRepositoryPort, None)
        self.webhook_endpoints = cast(WebhookEndpointRepositoryPort, None)
        self.committed = False

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass

    async def __aenter__(self) -> _StubControlPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass


@pytest.mark.asyncio
async def test_delete_mapping_spec_success() -> None:
    uow = _StubControlPlaneUoW()
    spec = MappingSpec(
        id="fmap_test_1",
        tenant_id="tenant_alpha",
        name="Telemetry to Kafka",
        source_type="canonical.device.reading",
        target_connection_id="conn_kafka",
        target_entity_name="readings_topic",
        rules=(MappingRule(target_field="id", rule_type=MappingRuleType.DIRECT),),
    )
    await uow.mapping_specs.save(spec)

    use_case = DeleteMappingSpecUseCase(uow=uow)
    res = await use_case.execute(
        DeleteMappingSpecCommand(tenant_id="tenant_alpha", mapping_spec_id="fmap_test_1")
    )

    assert res.is_ok
    assert (
        await uow.mapping_specs.get_by_id(tenant_id="tenant_alpha", mapping_spec_id="fmap_test_1")
        is None
    )
    assert uow.committed


@pytest.mark.asyncio
async def test_delete_mapping_spec_not_found() -> None:
    uow = _StubControlPlaneUoW()
    use_case = DeleteMappingSpecUseCase(uow=uow)
    res = await use_case.execute(
        DeleteMappingSpecCommand(tenant_id="tenant_alpha", mapping_spec_id="non_existent")
    )

    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.MAPPING_SPEC_NOT_FOUND


@pytest.mark.asyncio
async def test_delete_mapping_spec_rejected_when_referenced_by_active_stitch() -> None:
    uow = _StubControlPlaneUoW()
    spec = MappingSpec(
        id="fmap_test_locked",
        tenant_id="tenant_alpha",
        name="In Use Spec",
        source_type="canonical.event",
        target_connection_id="conn_target",
        target_entity_name="target_queue",
    )
    await uow.mapping_specs.save(spec)

    stitch = Stitch(
        id="stch_active_user",
        tenant_id="tenant_alpha",
        blueprint_id="wf_pipe",
        blueprint_version=1,
        canonical_event_type="canonical.event",
        mapping_spec_id="fmap_test_locked",
        status=StitchStatus.ACTIVE,
    )
    await uow.stitches.save(stitch)

    use_case = DeleteMappingSpecUseCase(uow=uow)
    res = await use_case.execute(
        DeleteMappingSpecCommand(tenant_id="tenant_alpha", mapping_spec_id="fmap_test_locked")
    )

    assert res.is_err
    err = res.unwrap_err()
    assert err.code == IpErrorCode.MAPPING_SPEC_IN_USE
    assert "stch_active_user" in err.message
    # Verify not deleted
    assert (
        await uow.mapping_specs.get_by_id(
            tenant_id="tenant_alpha", mapping_spec_id="fmap_test_locked"
        )
        is not None
    )
