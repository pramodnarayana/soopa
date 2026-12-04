"""Unit tests for Global Entity Map (GEM) Crosswalk use cases and HTTP router."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from types import TracebackType
from typing import cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from identity.domain.authorization import StandardRole
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dependencies import (
    get_effective_ucp_tenant_id,
    get_ip_data_plane_uow_provider,
    require_canonical_records_read,
    require_flows_write,
    require_sync_trigger,
)
from ip.engine.adapters.inbound.api.routers.gem_router import router as gem_router
from ip.engine.application.use_cases.gem import (
    ConfirmGemMatchCommand,
    ConfirmGemMatchUseCase,
    ListGemEntriesQuery,
    ListGemEntriesUseCase,
    ReconcileEntityCrosswalkCommand,
    ReconcileEntityCrosswalkUseCase,
)
from ip.engine.domain.exceptions import IpErrorCode, Result, TenantShardNotFoundError
from ip.engine.domain.normalization.enums import GemMatchStatus
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap, NormalizedRecord
from ip.engine.domain.replay.ports import IpReplayLedgerRepositoryPort
from ip.engine.ports.outbound.batch_manifest_repository_port import BatchManifestRepositoryPort
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.inbound_record_repository_port import InboundRecordRepositoryPort
from ip.engine.ports.outbound.normalization_ledger_repository_port import (
    NormalizationLedgerRepositoryPort,
)
from ip.engine.ports.outbound.normalization_rejection_repository_port import (
    NormalizationRejectionRepositoryPort,
)
from ip.engine.ports.outbound.normalized_record_repository_port import (
    NormalizedRecordRepositoryPort,
)
from ip.engine.ports.outbound.outbound_record_repository_port import OutboundRecordRepositoryPort
from ip.engine.ports.outbound.pending_reference_repository_port import (
    PendingReferenceRepositoryPort,
)
from ip.engine.ports.outbound.quarantine_record_repository_port import (
    QuarantineRecordRepositoryPort,
)
from ip.engine.ports.outbound.replica_record_repository_port import ReplicaRecordRepositoryPort
from ip.engine.ports.outbound.replica_rejection_repository_port import (
    ReplicaRejectionRepositoryPort,
)
from ip.engine.ports.outbound.stitch_routing_decision_repository_port import (
    StitchRoutingDecisionRepositoryPort,
)
from ip.engine.ports.outbound.trace_dashboard_query_port import TraceDashboardQueryPort
from ip.engine.ports.outbound.uow import (
    DomainRepositoryKey,
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
    TDomainRepo,
)
from seedwork.events import EventEnvelope
from strace.ports import TraceRepositoryPort


class _InMemoryGemRepo(GlobalEntityMapRepositoryPort):
    def __init__(self) -> None:
        self.entries: dict[str, GlobalEntityMap] = {}

    async def save(self, entity_map: GlobalEntityMap) -> None:
        self.entries[entity_map.id] = entity_map

    async def get_by_id(self, tenant_id: str, gem_id: str) -> GlobalEntityMap | None:
        item = self.entries.get(gem_id)
        if item is not None and item.tenant_id == tenant_id:
            return item
        return None

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        for item in self.entries.values():
            if (
                item.tenant_id == tenant_id
                and item.entity_domain == entity_domain
                and item.source_connection_id == source_connection_id
                and item.source_entity_id == source_entity_id
            ):
                return item
        return None

    async def get_by_source_and_dest(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str,
    ) -> GlobalEntityMap | None:
        for item in self.entries.values():
            if (
                item.tenant_id == tenant_id
                and item.entity_domain == entity_domain
                and item.source_connection_id == source_connection_id
                and item.source_entity_id == source_entity_id
                and item.dest_connection_id == dest_connection_id
            ):
                return item
        return None

    async def get_by_canonical_id(
        self,
        tenant_id: str,
        canonical_id: str,
    ) -> Sequence[GlobalEntityMap]:
        return [
            item
            for item in self.entries.values()
            if item.tenant_id == tenant_id and item.canonical_id == canonical_id
        ]

    async def list_by_natural_key(
        self,
        tenant_id: str,
        entity_domain: str,
        natural_key: str,
    ) -> Sequence[GlobalEntityMap]:
        return [
            item
            for item in self.entries.values()
            if item.tenant_id == tenant_id
            and item.entity_domain == entity_domain
            and item.natural_key == natural_key
        ]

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
        rows = [
            item
            for item in self.entries.values()
            if item.tenant_id == tenant_id
            and (entity_domain is None or item.entity_domain == entity_domain)
            and (source_connection_id is None or item.source_connection_id == source_connection_id)
            and (dest_connection_id is None or item.dest_connection_id == dest_connection_id)
            and (match_status is None or item.match_status.value == match_status)
        ]
        return rows[offset : offset + limit]

    async def list_by_source_ids(
        self,
        tenant_id: str,
        *,
        entity_domain: str,
        source_connection_id: str,
        source_entity_ids: Sequence[str],
    ) -> Sequence[GlobalEntityMap]:
        wanted = set(source_entity_ids)
        return [
            item
            for item in self.entries.values()
            if item.tenant_id == tenant_id
            and item.entity_domain == entity_domain
            and item.source_connection_id == source_connection_id
            and item.source_entity_id in wanted
        ]

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
    ) -> Sequence[GlobalEntityMap]:
        return [
            item
            for item in self.entries.values()
            if item.tenant_id == tenant_id and item.trace_id == trace_id
        ]


class _InMemoryNormalizedRepo(NormalizedRecordRepositoryPort):
    def __init__(self) -> None:
        self.records: list[NormalizedRecord] = []

    async def save(self, record: NormalizedRecord) -> None:
        self.records.append(record)

    async def get_by_id(self, record_id: str, tenant_id: str) -> NormalizedRecord | None:
        for item in self.records:
            if item.id == record_id and item.tenant_id == tenant_id:
                return item
        return None

    async def list_by_source(
        self,
        tenant_id: str,
        canonical_type: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        return [
            item
            for item in self.records
            if item.tenant_id == tenant_id
            and item.canonical_type == canonical_type
            and item.source_id == source_id
            and (connection_id is None or item.connection_id == connection_id)
        ]

    async def list_records(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        canonical_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        rows = [
            item
            for item in self.records
            if item.tenant_id == tenant_id
            and (connection_id is None or item.connection_id == connection_id)
            and (canonical_type is None or item.canonical_type == canonical_type)
        ]
        return rows[offset : offset + limit]

    async def list_latest_by_connection_chunk(
        self,
        tenant_id: str,
        *,
        connection_id: str,
        canonical_type: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        by_source: dict[str, NormalizedRecord] = {}
        for item in self.records:
            if (
                item.tenant_id == tenant_id
                and item.connection_id == connection_id
                and item.canonical_type == canonical_type
                and (after_source_id is None or item.source_id > after_source_id)
            ):
                by_source[item.source_id] = item
        ordered = [by_source[key] for key in sorted(by_source)]
        return ordered[:limit]

    async def find_dest_ids_by_natural_keys(
        self,
        tenant_id: str,
        *,
        connection_id: str,
        canonical_type: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        wanted = set(natural_keys)
        matches: dict[str, str] = {}
        for item in self.records:
            if (
                item.tenant_id == tenant_id
                and item.connection_id == connection_id
                and item.canonical_type == canonical_type
            ):
                raw_val = item.canonical_data.get(natural_key_field)
                if raw_val is not None:
                    cleaned = str(raw_val).strip()
                    if cleaned in wanted and cleaned not in matches:
                        matches[cleaned] = item.source_id
        return matches


class _FakeDataPlaneUoW(IpDataPlaneUnitOfWorkPort):
    def __init__(
        self,
        *,
        gem_repo: _InMemoryGemRepo,
        norm_repo: _InMemoryNormalizedRepo,
    ) -> None:
        self.entity_maps: GlobalEntityMapRepositoryPort = gem_repo
        self.normalized_records: NormalizedRecordRepositoryPort = norm_repo
        self.inbound_records = cast(InboundRecordRepositoryPort, None)
        self.replica_records = cast(ReplicaRecordRepositoryPort, None)
        self.replica_rejections = cast(ReplicaRejectionRepositoryPort, None)
        self.outbound_records = cast(OutboundRecordRepositoryPort, None)
        self.quarantine_records = cast(QuarantineRecordRepositoryPort, None)
        self.normalization_ledger = cast(NormalizationLedgerRepositoryPort, None)
        self.normalization_rejections = cast(NormalizationRejectionRepositoryPort, None)
        self.pending_references = cast(PendingReferenceRepositoryPort, None)
        self.traces = cast(TraceRepositoryPort, None)
        self.trace_dashboard = cast(TraceDashboardQueryPort, None)
        self.batch_manifests = cast(BatchManifestRepositoryPort, None)
        self.replay_ledger = cast(IpReplayLedgerRepositoryPort, None)
        self.routing_decisions = cast(StitchRoutingDecisionRepositoryPort, None)
        self.commit_count = 0

    async def __aenter__(self) -> _FakeDataPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        _ = (exc_type, exc, tb)

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        _ = (tenant_id, idempotency_key)
        return True

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        _ = (tenant_id, idempotency_key)

    async def stage_outbox_envelope(self, envelope: EventEnvelope) -> None:
        _ = envelope

    async def acquire_advisory_xact_lock(self, lock_key: str) -> None:
        _ = lock_key

    def resolve_domain_repository(
        self, key: DomainRepositoryKey[TDomainRepo]
    ) -> TDomainRepo | None:
        _ = key
        return None

    async def commit(self) -> None:
        self.commit_count += 1

    async def rollback(self) -> None:
        return None


class _FakeDataPlaneProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(self, uow: _FakeDataPlaneUoW) -> None:
        self._uow = uow

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        _ = tenant_id
        return Result.ok(("shard_1", "postgresql://fake"))

    @asynccontextmanager
    async def get_data_plane_uow(
        self, tenant_id: str, shard_id: str, shard_dsn: str
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (tenant_id, shard_id, shard_dsn)
        yield self._uow


def _seed_pair() -> tuple[_InMemoryGemRepo, _InMemoryNormalizedRepo, _FakeDataPlaneProvider]:
    gem_repo = _InMemoryGemRepo()
    norm_repo = _InMemoryNormalizedRepo()
    norm_repo.records.extend(
        [
            NormalizedRecord.create(
                tenant_id="ten_gem",
                connection_id="conn_src",
                canonical_type="canonical.asset",
                source_id="SRC-101",
                canonical_data={"serial_no": "SN-001", "name": "Pump A"},
                trace_id="trc_1",
            ),
            NormalizedRecord.create(
                tenant_id="ten_gem",
                connection_id="conn_src",
                canonical_type="canonical.asset",
                source_id="SRC-102",
                canonical_data={"serial_no": "SN-002", "name": "Pump B"},
                trace_id="trc_2",
            ),
            NormalizedRecord.create(
                tenant_id="ten_gem",
                connection_id="conn_dst",
                canonical_type="canonical.asset",
                source_id="ERP-9001",
                canonical_data={"serial_no": "SN-001", "name": "Pump A ERP"},
                trace_id="trc_3",
            ),
        ]
    )
    uow = _FakeDataPlaneUoW(gem_repo=gem_repo, norm_repo=norm_repo)
    return gem_repo, norm_repo, _FakeDataPlaneProvider(uow)


@pytest.mark.asyncio
async def test_reconcile_entity_crosswalk_matches_source_dest_by_natural_key() -> None:
    gem_repo, _, provider = _seed_pair()
    use_case = ReconcileEntityCrosswalkUseCase(uow_provider=provider)

    res = await use_case.execute(
        ReconcileEntityCrosswalkCommand(
            tenant_id="ten_gem",
            entity_domain="canonical.asset",
            source_connection_id="conn_src",
            dest_connection_id="conn_dst",
            natural_key_field="serial_no",
        )
    )

    assert res.is_ok
    summary = res.unwrap()
    assert summary.scanned_source_count == 2
    assert summary.indexed_dest_count == 1
    assert summary.auto_matched_count == 1
    assert summary.unmatched_count == 1

    matched = await gem_repo.get_by_source("ten_gem", "canonical.asset", "conn_src", "SRC-101")
    assert matched is not None
    assert matched.dest_connection_id == "conn_dst"
    assert matched.dest_entity_id == "ERP-9001"
    assert matched.natural_key == "SN-001"
    assert matched.match_status is GemMatchStatus.AUTO_MATCHED

    unmatched = await gem_repo.get_by_source("ten_gem", "canonical.asset", "conn_src", "SRC-102")
    assert unmatched is not None
    assert unmatched.dest_entity_id is None
    assert unmatched.match_status is GemMatchStatus.UNMATCHED


@pytest.mark.asyncio
async def test_reconcile_entity_crosswalk_preserves_confirmed_bindings() -> None:
    gem_repo, _, provider = _seed_pair()
    existing = GlobalEntityMap.create(
        tenant_id="ten_gem",
        trace_id="trc_init",
        entity_domain="canonical.asset",
        canonical_id="canon_101",
        source_connection_id="conn_src",
        source_entity_id="SRC-101",
        dest_connection_id="conn_dst",
        dest_entity_id="ERP-MANUAL-OVERRIDE",
        natural_key="SN-001",
        match_status=GemMatchStatus.CONFIRMED,
    )
    await gem_repo.save(existing)

    use_case = ReconcileEntityCrosswalkUseCase(uow_provider=provider)
    res = await use_case.execute(
        ReconcileEntityCrosswalkCommand(
            tenant_id="ten_gem",
            entity_domain="canonical.asset",
            source_connection_id="conn_src",
            dest_connection_id="conn_dst",
            natural_key_field="serial_no",
        )
    )

    assert res.is_ok
    assert res.unwrap().already_confirmed_count == 1
    preserved = await gem_repo.get_by_id("ten_gem", existing.id)
    assert preserved is not None
    assert preserved.dest_entity_id == "ERP-MANUAL-OVERRIDE"
    assert preserved.match_status is GemMatchStatus.CONFIRMED


@pytest.mark.asyncio
async def test_confirm_gem_match_transitions_entry_to_confirmed() -> None:
    gem_repo, _, provider = _seed_pair()
    entry = GlobalEntityMap.create(
        tenant_id="ten_gem",
        trace_id="trc_unmatched",
        entity_domain="canonical.asset",
        canonical_id="canon_102",
        source_connection_id="conn_src",
        source_entity_id="SRC-102",
        natural_key="SN-002",
    )
    await gem_repo.save(entry)

    confirm_uc = ConfirmGemMatchUseCase(uow_provider=provider)
    res = await confirm_uc.execute(
        ConfirmGemMatchCommand(
            tenant_id="ten_gem",
            gem_id=entry.id,
            dest_connection_id="conn_dst",
            dest_entity_id="ERP-9002",
            actor="usr_support",
        )
    )

    assert res.is_ok
    dto = res.unwrap()
    assert dto.dest_entity_id == "ERP-9002"
    assert dto.match_status == GemMatchStatus.CONFIRMED.value


@pytest.mark.asyncio
async def test_list_gem_entries_filters_by_match_status() -> None:
    gem_repo, _, provider = _seed_pair()
    await ReconcileEntityCrosswalkUseCase(uow_provider=provider).execute(
        ReconcileEntityCrosswalkCommand(
            tenant_id="ten_gem",
            entity_domain="canonical.asset",
            source_connection_id="conn_src",
            dest_connection_id="conn_dst",
            natural_key_field="serial_no",
        )
    )

    list_uc = ListGemEntriesUseCase(uow_provider=provider)
    unmatched_res = await list_uc.execute(
        ListGemEntriesQuery(tenant_id="ten_gem", match_status="UNMATCHED")
    )
    assert unmatched_res.is_ok
    assert len(unmatched_res.unwrap()) == 1
    assert unmatched_res.unwrap()[0].source_entity_id == "SRC-102"
    assert len(gem_repo.entries) == 2


@pytest.mark.asyncio
async def test_gem_router_exposes_list_reconcile_confirm_endpoints() -> None:
    _, _, provider = _seed_pair()
    app = FastAPI()
    app.include_router(gem_router)
    identity = IdentityContext(
        subject="usr_admin",
        claims={},
        tenant_id="ten_gem",
        authorized_tenants={"ten_gem"},
        roles=(StandardRole.TENANT_ADMIN.value,),
    )
    app.dependency_overrides[get_effective_ucp_tenant_id] = lambda: "ten_gem"
    app.dependency_overrides[get_ip_data_plane_uow_provider] = lambda: provider
    app.dependency_overrides[require_canonical_records_read] = lambda: identity
    app.dependency_overrides[require_sync_trigger] = lambda: identity
    app.dependency_overrides[require_flows_write] = lambda: identity

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        rec_resp = await client.post(
            "/api/v1/tenants/ten_gem/ip/gem/reconcile",
            json={
                "entity_domain": "canonical.asset",
                "source_connection_id": "conn_src",
                "dest_connection_id": "conn_dst",
                "natural_key_field": "serial_no",
            },
        )
        assert rec_resp.status_code == 200
        assert rec_resp.json()["auto_matched_count"] == 1
        assert rec_resp.json()["unmatched_count"] == 1

        list_resp = await client.get(
            "/api/v1/tenants/ten_gem/ip/gem",
            params={"match_status": "UNMATCHED"},
        )
        assert list_resp.status_code == 200
        items = list_resp.json()
        assert len(items) == 1
        gem_id = items[0]["id"]

        confirm_resp = await client.put(
            f"/api/v1/tenants/ten_gem/ip/gem/{gem_id}/confirm",
            json={"dest_connection_id": "conn_dst", "dest_entity_id": "ERP-9002"},
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["match_status"] == "CONFIRMED"
        assert confirm_resp.json()["dest_entity_id"] == "ERP-9002"


@pytest.mark.asyncio
async def test_reconcile_entity_crosswalk_rejects_same_source_dest_connection() -> None:
    _, _, provider = _seed_pair()
    uc = ReconcileEntityCrosswalkUseCase(uow_provider=provider)
    res = await uc.execute(
        ReconcileEntityCrosswalkCommand(
            tenant_id="ten_gem",
            entity_domain="canonical.asset",
            source_connection_id="conn_src",
            dest_connection_id="conn_src",
            natural_key_field="serial_no",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.INVALID_CONFIG


@pytest.mark.asyncio
async def test_confirm_gem_match_rejects_duplicate_crosswalk_conflict() -> None:
    gem_repo, _, provider = _seed_pair()
    existing_bound = GlobalEntityMap.create(
        tenant_id="ten_gem",
        entity_domain="canonical.asset",
        source_connection_id="conn_src",
        source_entity_id="SRC-DUP",
        canonical_id="canon_dup_1",
        trace_id="trc_dup_1",
        dest_connection_id="conn_dst",
        dest_entity_id="ERP-BOUND",
        match_status=GemMatchStatus.CONFIRMED,
    )
    pending_row = GlobalEntityMap.create(
        tenant_id="ten_gem",
        entity_domain="canonical.asset",
        source_connection_id="conn_src",
        source_entity_id="SRC-DUP",
        canonical_id="canon_dup_2",
        trace_id="trc_dup_2",
        match_status=GemMatchStatus.UNMATCHED,
    )
    await gem_repo.save(existing_bound)
    await gem_repo.save(pending_row)

    confirm_uc = ConfirmGemMatchUseCase(uow_provider=provider)
    res = await confirm_uc.execute(
        ConfirmGemMatchCommand(
            tenant_id="ten_gem",
            gem_id=pending_row.id,
            dest_connection_id="conn_dst",
            dest_entity_id="ERP-NEW",
            actor="support_user",
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == IpErrorCode.GEM_CROSSWALK_CONFLICT
