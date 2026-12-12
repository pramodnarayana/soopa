"""Unit tests for Clean V1 Blueprint & Stitch CRUD use cases."""

from __future__ import annotations

from collections.abc import Sequence
from types import TracebackType
from typing import cast

import pytest
from ip.engine.application.use_cases.stitch.delete_stitch_use_case import (
    DeleteStitchCommand,
    DeleteStitchUseCase,
)
from ip.engine.application.use_cases.stitch.get_blueprint_use_case import (
    GetBlueprintQuery,
    GetBlueprintUseCase,
)
from ip.engine.application.use_cases.stitch.get_stitch_use_case import (
    GetStitchQuery,
    GetStitchUseCase,
)
from ip.engine.application.use_cases.stitch.list_blueprints_use_case import (
    ListBlueprintsQuery,
    ListBlueprintsUseCase,
)
from ip.engine.application.use_cases.stitch.list_stitches_use_case import (
    ListStitchesQuery,
    ListStitchesUseCase,
)
from ip.engine.application.use_cases.stitch.register_stitch_use_case import (
    RegisterStitchCommand,
    RegisterStitchUseCase,
)
from ip.engine.application.use_cases.stitch.update_stitch_use_case import (
    UpdateStitchCommand,
    UpdateStitchUseCase,
)
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.constants import BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID
from ip.engine.domain.exceptions import (
    DuplicateConnectionFingerprintError,
    IpErrorCode,
    Result,
)
from ip.engine.domain.mapping.mapping_spec import MappingSpec
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import EntitySyncSchedule, SyncMode
from ip.engine.domain.stitch.blueprint import (
    BlueprintEventRoute,
    BlueprintManifest,
    BlueprintTriggerMode,
    BlueprintVisibility,
    ConnectionSlotSpec,
    SlotCardinality,
    SlotRole,
)
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.connection_entity_repository_port import (
    ConnectionEntityRepositoryPort,
)
from ip.engine.ports.outbound.connection_policy_repository_port import (
    ConnectionPolicyRepositoryPort,
)
from ip.engine.ports.outbound.connection_repository_port import ConnectionRepositoryPort
from ip.engine.ports.outbound.mapping_spec_repository_port import MappingSpecRepositoryPort
from ip.engine.ports.outbound.stitch_repository_port import StitchRepositoryPort
from ip.engine.ports.outbound.sync_run_repository_port import SyncRunRepositoryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort
from ip.engine.ports.outbound.webhook_endpoint_repository_port import (
    WebhookEndpointRepositoryPort,
)


class _StubBlueprintRegistry(BlueprintRegistryPort):
    def __init__(self, manifests: Sequence[BlueprintManifest]) -> None:
        self._manifests = {m.id: m for m in manifests}

    def list_public(self) -> tuple[BlueprintManifest, ...]:
        return tuple(
            m for m in self._manifests.values() if m.visibility is BlueprintVisibility.PUBLIC
        )

    def get_public(self, blueprint_id: str) -> BlueprintManifest | None:
        m = self._manifests.get(blueprint_id)
        if m is not None and m.visibility is BlueprintVisibility.PUBLIC:
            return m
        return None

    def get_any(self, blueprint_id: str) -> BlueprintManifest | None:
        return self._manifests.get(blueprint_id)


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

    async def get_by_fingerprint(self, tenant_id: str, fingerprint: str) -> Connection | None:
        _ = (tenant_id, fingerprint)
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
        return [c.status for c in await self.list_by_tenant(tenant_id)]


class _StubConnectionEntityRepo(ConnectionEntityRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, ConnectionEntity] = {}

    async def save(self, entity: ConnectionEntity) -> None:
        self.items[entity.id] = entity

    async def get_by_stream(
        self, tenant_id: str, connection_id: str, stream_name: str
    ) -> ConnectionEntity | None:
        for e in self.items.values():
            if (
                e.tenant_id == tenant_id
                and e.connection_id == connection_id
                and e.stream_name == stream_name
            ):
                return e
        return None

    async def list_by_connection(
        self, tenant_id: str, connection_id: str
    ) -> Sequence[ConnectionEntity]:
        return [
            e
            for e in self.items.values()
            if e.tenant_id == tenant_id and e.connection_id == connection_id
        ]

    async def list_by_tenant(self, tenant_id: str) -> Sequence[ConnectionEntity]:
        return [e for e in self.items.values() if e.tenant_id == tenant_id]

    async def list_scheduled_enabled(self) -> Sequence[ConnectionEntity]:
        return [
            e
            for e in self.items.values()
            if e.is_enabled and e.schedule != EntitySyncSchedule.MANUAL
        ]

    async def delete(self, entity: ConnectionEntity) -> None:
        self.items.pop(entity.id, None)


class _StubStitchRepo(StitchRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, Stitch] = {}

    async def save(self, stitch: Stitch) -> None:
        self.items[stitch.id] = stitch

    async def get_by_id(self, *, tenant_id: str, stitch_id: str) -> Stitch | None:
        s = self.items.get(stitch_id)
        if s is not None and s.tenant_id == tenant_id:
            return s
        return None

    async def list_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return [s for s in self.items.values() if s.tenant_id == tenant_id]

    async def list_for_event(self, *, tenant_id: str, canonical_event_type: str) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id
            and s.is_active
            and s.route_for_event(canonical_event_type) is not None
        ]

    async def list_by_mapping_spec_id(
        self, *, tenant_id: str, mapping_spec_id: str
    ) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id and s.mapping_spec_id == mapping_spec_id
        ]

    async def list_by_connection_id(self, *, tenant_id: str, connection_id: str) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id and connection_id in s.all_bound_connection_ids()
        ]

    async def list_by_source_connection_entity_id(
        self, *, tenant_id: str, connection_entity_id: str
    ) -> list[Stitch]:
        return [
            s
            for s in self.items.values()
            if s.tenant_id == tenant_id and s.source_connection_entity_id == connection_entity_id
        ]

    async def delete(self, stitch: Stitch) -> None:
        self.items.pop(stitch.id, None)

    async def count_active_by_tenant(self, *, tenant_id: str) -> int:
        return sum(1 for s in await self.list_by_tenant(tenant_id=tenant_id) if s.is_active)


class _StubMappingSpecRepo(MappingSpecRepositoryPort):
    def __init__(self) -> None:
        self._specs: dict[tuple[str, str], MappingSpec] = {}

    async def save(self, spec: MappingSpec) -> None:
        self._specs[(spec.tenant_id, spec.id)] = spec

    async def get_by_id(self, *, tenant_id: str, mapping_spec_id: str) -> MappingSpec | None:
        return self._specs.get((tenant_id, mapping_spec_id))

    async def get_by_target(
        self,
        *,
        tenant_id: str,
        source_type: str,
        target_connection_id: str,
        target_entity_name: str,
    ) -> MappingSpec | None:
        _ = (tenant_id, source_type, target_connection_id, target_entity_name)
        return None

    async def list_by_tenant(
        self,
        *,
        tenant_id: str,
        source_type: str | None = None,
        target_connection_id: str | None = None,
    ) -> list[MappingSpec]:
        _ = (source_type, target_connection_id)
        return [s for (tid, _), s in self._specs.items() if tid == tenant_id]

    async def delete(self, spec: MappingSpec) -> None:
        self._specs.pop((spec.tenant_id, spec.id), None)


class _StubControlPlaneUoW(IpControlPlaneUnitOfWorkPort):
    stitches: _StubStitchRepo
    mapping_specs: _StubMappingSpecRepo
    connections: _StubConnectionRepo
    entities: _StubConnectionEntityRepo

    def __init__(self) -> None:
        self.stitches = _StubStitchRepo()
        self.mapping_specs = _StubMappingSpecRepo()
        self.connections = _StubConnectionRepo()
        self.entities = _StubConnectionEntityRepo()
        self.connection_policies = cast(ConnectionPolicyRepositoryPort, None)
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


def _build_test_blueprints() -> _StubBlueprintRegistry:
    return _StubBlueprintRegistry(
        (
            BlueprintManifest(
                id=BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
                name="Sync Hub Entity to Destination",
                description="Generic Gear 1 sync",
                category="Data Sync",
                visibility=BlueprintVisibility.PUBLIC,
                trigger_mode=BlueprintTriggerMode.HUB_ENTITY_PICKER,
                connection_slots=(
                    ConnectionSlotSpec(
                        key="destination",
                        label="Destination Connection",
                        role=SlotRole.DESTINATION,
                        cardinality=SlotCardinality.SINGLE,
                        required=True,
                    ),
                ),
                supports_mapping_spec=True,
                mapping_target_slot_key="destination",
            ),
            BlueprintManifest(
                id="workflow.fixed_telemetry",
                name="Telemetry Sync",
                description="Fixed event sync",
                category="Operations",
                visibility=BlueprintVisibility.PUBLIC,
                trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
                event_routes=(
                    BlueprintEventRoute(
                        canonical_event_type="canonical.telemetry",
                        target_handler_id="workflow.fixed_telemetry",
                        idempotency_key_field="event_id",
                    ),
                ),
                connection_slots=(
                    ConnectionSlotSpec(
                        key="destination",
                        label="Destination",
                        role=SlotRole.DESTINATION,
                        cardinality=SlotCardinality.SINGLE,
                        required=True,
                    ),
                ),
                supports_mapping_spec=False,
            ),
            BlueprintManifest(
                id="internal.child_worker",
                name="Internal Worker",
                description="Never directly selectable",
                category="Internal",
                visibility=BlueprintVisibility.INTERNAL,
            ),
        )
    )


async def _seed_active_connection(uow: _StubControlPlaneUoW, conn_id: str) -> Connection:
    conn = Connection(
        id=conn_id,
        tenant_id="tenant_test",
        app_id="http",
        name=f"Conn {conn_id}",
        auth_type=AuthType.BEARER_TOKEN,
        connection_fingerprint=f"fp_{conn_id}",
        status=ConnectionStatus.ACTIVE,
    )
    await uow.connections.save(conn)
    return conn


@pytest.mark.asyncio
async def test_list_blueprints_excludes_internal_handlers() -> None:
    registry = _build_test_blueprints()
    uc = ListBlueprintsUseCase(blueprint_registry=registry)
    items = uc.execute(ListBlueprintsQuery(tenant_id="tenant_test"))
    ids = {b.id for b in items}
    assert BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID in ids
    assert "workflow.fixed_telemetry" in ids
    assert "internal.child_worker" not in ids


def test_get_blueprint_rejects_internal_handler() -> None:
    registry = _build_test_blueprints()
    uc = GetBlueprintUseCase(blueprint_registry=registry)
    res = uc.execute(
        GetBlueprintQuery(tenant_id="tenant_test", blueprint_id="internal.child_worker")
    )
    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.BLUEPRINT_INTERNAL_NOT_SELECTABLE


@pytest.mark.asyncio
async def test_register_stitch_derives_hub_entity_event_route() -> None:
    uow = _StubControlPlaneUoW()
    registry = _build_test_blueprints()
    await _seed_active_connection(uow, "conn_dest_1")
    entity = ConnectionEntity.try_create(
        tenant_id="tenant_test",
        connection_id="conn_src_1",
        stream_name="custom_invoices",
        canonical_entity_type=None,
        sync_mode=SyncMode.INCREMENTAL,
    ).unwrap()
    await uow.entities.save(entity)

    uc = RegisterStitchUseCase(uow=uow, blueprint_registry=registry)
    res = await uc.execute(
        RegisterStitchCommand(
            tenant_id="tenant_test",
            blueprint_id=BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
            name="Invoices to ERP",
            bindings={"destination": ["conn_dest_1"]},
            source_connection_entity_id=entity.id,
            status=StitchStatus.ACTIVE,
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert dto.id.startswith("ip_stch_")
    assert dto.canonical_event_type == f"entity:{entity.id}"
    assert dto.status == StitchStatus.ACTIVE.value
    assert dto.is_active is True
    assert dto.bindings == {"destination": ("conn_dest_1",)}


@pytest.mark.asyncio
async def test_register_stitch_allows_draft_without_required_slots() -> None:
    uow = _StubControlPlaneUoW()
    registry = _build_test_blueprints()

    uc = RegisterStitchUseCase(uow=uow, blueprint_registry=registry)
    res = await uc.execute(
        RegisterStitchCommand(
            tenant_id="tenant_test",
            blueprint_id=BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
            name="Draft Sync",
            status=StitchStatus.DRAFT,
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert dto.status == StitchStatus.DRAFT.value
    assert dto.is_active is False


@pytest.mark.asyncio
async def test_get_stitch_resolves_from_uow() -> None:
    uow = _StubControlPlaneUoW()
    stitch = Stitch(
        id="ip_stch_uow",
        tenant_id="tenant_test",
        blueprint_id="workflow.fixed_telemetry",
        canonical_event_type="canonical.telemetry",
        name="Telemetry Pipeline",
        status=StitchStatus.ACTIVE,
    )
    await uow.stitches.save(stitch)

    use_case = GetStitchUseCase(uow=uow)
    res = await use_case.execute(GetStitchQuery(tenant_id="tenant_test", stitch_id="ip_stch_uow"))
    assert res.is_ok
    assert res.unwrap().name == "Telemetry Pipeline"

    res_missing = await use_case.execute(
        GetStitchQuery(tenant_id="tenant_test", stitch_id="ip_stch_missing")
    )
    assert res_missing.is_err
    assert res_missing.unwrap_err().code == IpErrorCode.STITCH_NOT_FOUND


@pytest.mark.asyncio
async def test_update_stitch_rejects_blueprint_mutation() -> None:
    uow = _StubControlPlaneUoW()
    registry = _build_test_blueprints()
    await _seed_active_connection(uow, "conn_1")
    stitch = Stitch(
        id="ip_stch_imm",
        tenant_id="tenant_test",
        blueprint_id="workflow.fixed_telemetry",
        canonical_event_type="canonical.telemetry",
        bindings={"destination": ("conn_1",)},
        status=StitchStatus.ACTIVE,
    )
    await uow.stitches.save(stitch)

    uc = UpdateStitchUseCase(uow=uow, blueprint_registry=registry)
    res = await uc.execute(
        UpdateStitchCommand(
            tenant_id="tenant_test",
            stitch_id="ip_stch_imm",
            blueprint_id=BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.BLUEPRINT_IMMUTABLE


@pytest.mark.asyncio
async def test_update_stitch_transitions_status_in_place() -> None:
    uow = _StubControlPlaneUoW()
    registry = _build_test_blueprints()
    await _seed_active_connection(uow, "conn_1")
    stitch = Stitch(
        id="ip_stch_upd",
        tenant_id="tenant_test",
        blueprint_id="workflow.fixed_telemetry",
        canonical_event_type="canonical.telemetry",
        bindings={"destination": ("conn_1",)},
        status=StitchStatus.ACTIVE,
    )
    await uow.stitches.save(stitch)

    uc = UpdateStitchUseCase(uow=uow, blueprint_registry=registry)
    res_pause = await uc.execute(
        UpdateStitchCommand(
            tenant_id="tenant_test",
            stitch_id="ip_stch_upd",
            name="Paused Telemetry",
            status=StitchStatus.PAUSED,
        )
    )
    assert res_pause.is_ok
    assert res_pause.unwrap().status == StitchStatus.PAUSED.value
    assert res_pause.unwrap().is_active is False

    res_activate = await uc.execute(
        UpdateStitchCommand(
            tenant_id="tenant_test",
            stitch_id="ip_stch_upd",
            status=StitchStatus.ACTIVE,
        )
    )
    assert res_activate.is_ok
    assert res_activate.unwrap().status == StitchStatus.ACTIVE.value
    assert res_activate.unwrap().is_active is True


@pytest.mark.asyncio
async def test_update_stitch_rejects_mapping_spec_on_unsupported_blueprint() -> None:
    uow = _StubControlPlaneUoW()
    registry = _build_test_blueprints()
    await _seed_active_connection(uow, "conn_1")
    await uow.mapping_specs.save(
        MappingSpec(
            id="fmap_spec_1",
            tenant_id="tenant_test",
            name="Spec",
            source_type="canonical.telemetry",
            target_connection_id="conn_1",
            target_entity_name="target",
            rules=(),
        )
    )
    stitch = Stitch(
        id="ip_stch_nomap",
        tenant_id="tenant_test",
        blueprint_id="workflow.fixed_telemetry",
        canonical_event_type="canonical.telemetry",
        bindings={"destination": ("conn_1",)},
        status=StitchStatus.ACTIVE,
    )
    await uow.stitches.save(stitch)

    uc = UpdateStitchUseCase(uow=uow, blueprint_registry=registry)
    res = await uc.execute(
        UpdateStitchCommand(
            tenant_id="tenant_test",
            stitch_id="ip_stch_nomap",
            mapping_spec_id="fmap_spec_1",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.MAPPING_SPEC_NOT_SUPPORTED


@pytest.mark.asyncio
async def test_list_stitches_filters_by_connection_id() -> None:
    uow = _StubControlPlaneUoW()
    await uow.stitches.save(
        Stitch(
            id="ip_stch_1",
            tenant_id="tenant_test",
            blueprint_id="workflow.fixed_telemetry",
            canonical_event_type="canonical.telemetry",
            bindings={"destination": ("conn_a",)},
            status=StitchStatus.ACTIVE,
        )
    )
    await uow.stitches.save(
        Stitch(
            id="ip_stch_2",
            tenant_id="tenant_test",
            blueprint_id="workflow.fixed_telemetry",
            canonical_event_type="canonical.telemetry",
            bindings={"destination": ("conn_b",)},
            status=StitchStatus.PAUSED,
        )
    )

    uc = ListStitchesUseCase(uow=uow)
    items = await uc.execute(ListStitchesQuery(tenant_id="tenant_test", connection_id="conn_a"))
    assert [s.id for s in items] == ["ip_stch_1"]


@pytest.mark.asyncio
async def test_delete_stitch_removes_record_from_uow() -> None:
    uow = _StubControlPlaneUoW()
    stitch = Stitch(
        id="ip_stch_del",
        tenant_id="tenant_test",
        blueprint_id="workflow.fixed_telemetry",
        canonical_event_type="canonical.telemetry",
        status=StitchStatus.ACTIVE,
    )
    await uow.stitches.save(stitch)

    use_case = DeleteStitchUseCase(uow=uow)
    res = await use_case.execute(
        DeleteStitchCommand(tenant_id="tenant_test", stitch_id="ip_stch_del")
    )
    assert res.is_ok
    assert await uow.stitches.get_by_id(tenant_id="tenant_test", stitch_id="ip_stch_del") is None
    assert uow.committed

    res_missing = await use_case.execute(
        DeleteStitchCommand(tenant_id="tenant_test", stitch_id="ip_stch_del")
    )
    assert res_missing.is_err
    assert res_missing.unwrap_err().code == IpErrorCode.STITCH_NOT_FOUND
