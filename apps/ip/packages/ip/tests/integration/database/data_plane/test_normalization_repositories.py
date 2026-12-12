"""Narrow Integration Tests for Layer 3 Data Plane repositories against real PostgreSQL."""

from __future__ import annotations

import pytest
from database.types import TenantSession
from ip.engine.adapters.outbound.database.data_plane.normalization_ledger_repository import (
    SqlAlchemyNormalizationLedgerRepository,
)
from ip.engine.adapters.outbound.database.data_plane.normalization_rejection_repository import (
    SqlAlchemyNormalizationRejectionRepository,
)
from ip.engine.adapters.outbound.database.data_plane.pending_reference_repository import (
    SqlAlchemyPendingReferenceRepository,
)
from ip.engine.adapters.outbound.database.data_plane.replica_record_repository import (
    SqlAlchemyReplicaRecordRepository,
)
from ip.engine.domain.normalization.enums import (
    NormalizationOutcome,
    NormalizationRejectionReason,
    PendingReferenceStatus,
)
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    NormalizationRejectionEntry,
    PendingReferenceEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.replication.replica_record import ReplicaRecord
from sqlalchemy import text

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_normalization_ledger_repository_operations(
    tenant_session: TenantSession,
    seeded_ip_tenant: str,
) -> None:
    await tenant_session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": seeded_ip_tenant},
    )
    repo = SqlAlchemyNormalizationLedgerRepository(tenant_session)

    # 1. Initially no version recorded
    v0 = await repo.get_latest_version(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_test_1",
        normalizer_id="synthetic.record_alpha",
    )
    assert v0 is None

    ref_1 = ProducedCanonicalRef(
        canonical_type="canonical.record_alpha",
        record_id="ip_norm_rec_1",
        source_id="rec_1",
    )
    ref_2 = ProducedCanonicalRef(
        canonical_type="canonical.record_alpha",
        record_id="ip_norm_rec_2",
        source_id="rec_2",
    )

    # 2. Record entry
    entry = NormalizationLedgerEntry.create(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_test_1",
        replica_version=1,
        normalizer_id="synthetic.record_alpha",
        produced_canonical_refs=(ref_1, ref_2),
        outcome=NormalizationOutcome.NORMALIZED,
        trace_id="trc_ledg_1",
        correlation_id="corr_1",
    )
    await repo.record_entry(entry)

    # 3. Query latest version
    v1 = await repo.get_latest_version(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_test_1",
        normalizer_id="synthetic.record_alpha",
    )
    assert v1 == 1

    # 4. Query produced refs
    refs = await repo.get_produced_refs(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_test_1",
        normalizer_id="synthetic.record_alpha",
    )
    assert len(refs) == 2
    assert ref_1 in refs
    assert ref_2 in refs

    # 5. Upsert newer version
    entry_v2 = NormalizationLedgerEntry.create(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_test_1",
        replica_version=2,
        normalizer_id="synthetic.record_alpha",
        produced_canonical_refs=(ref_1,),
        outcome=NormalizationOutcome.NORMALIZED,
        trace_id="trc_ledg_2",
    )
    await repo.record_entry(entry_v2)

    v2 = await repo.get_latest_version(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_test_1",
        normalizer_id="synthetic.record_alpha",
    )
    assert v2 == 2

    refs_v2 = await repo.get_produced_refs(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_test_1",
        normalizer_id="synthetic.record_alpha",
    )
    assert len(refs_v2) == 1
    assert refs_v2[0] == ref_1


@pytest.mark.asyncio
async def test_normalization_rejection_repository_records_rejection(
    tenant_session: TenantSession,
    seeded_ip_tenant: str,
) -> None:
    repo = SqlAlchemyNormalizationRejectionRepository(tenant_session)

    rej = NormalizationRejectionEntry.create(
        tenant_id=seeded_ip_tenant,
        replica_record_id="rep_rej_1",
        stream="records_alpha",
        normalizer_id="synthetic.record_alpha",
        reason_code=NormalizationRejectionReason.SCHEMA_VALIDATION_FAILED.value,
        field_path="quantity",
        detail="Value cannot be negative",
        trace_id="trc_rej_1",
    )
    await repo.record_rejection(rej)


@pytest.mark.asyncio
async def test_pending_reference_repository_operations(
    tenant_session: TenantSession,
    seeded_ip_tenant: str,
) -> None:
    repo = SqlAlchemyPendingReferenceRepository(tenant_session)

    pref1 = PendingReferenceEntry.create(
        tenant_id=seeded_ip_tenant,
        source_connection_id="conn_src_1",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_target_100",
        referencing_canonical_type="canonical.record_alpha",
        referencing_source_id="rec_ref_1",
        referencing_field="parent_entity_id",
        trace_id="trc_pref_1",
    )
    await repo.record_pending(pref1)

    pref2 = PendingReferenceEntry.create(
        tenant_id=seeded_ip_tenant,
        source_connection_id="conn_src_1",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_target_100",
        referencing_canonical_type="canonical.record_alpha",
        referencing_source_id="rec_ref_2",
        referencing_field="parent_entity_id",
        trace_id="trc_pref_2",
    )
    await repo.record_pending(pref2)

    # Unrelated pending reference
    pref_other = PendingReferenceEntry.create(
        tenant_id=seeded_ip_tenant,
        source_connection_id="conn_src_1",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_other_999",
        referencing_canonical_type="canonical.record_alpha",
        referencing_source_id="rec_ref_3",
        referencing_field="parent_entity_id",
        trace_id="trc_pref_3",
    )
    await repo.record_pending(pref_other)

    # Resolve pending for target "parent_target_100"
    resolved = await repo.resolve_pending_for_target(
        tenant_id=seeded_ip_tenant,
        source_connection_id="conn_src_1",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_target_100",
    )
    assert len(resolved) == 2
    resolved_ids = {r.id for r in resolved}
    assert pref1.id in resolved_ids
    assert pref2.id in resolved_ids
    for r in resolved:
        assert r.status == PendingReferenceStatus.RESOLVED
        assert r.resolved_at is not None

    # Resolving again returns empty list because status is already RESOLVED
    re_resolved = await repo.resolve_pending_for_target(
        tenant_id=seeded_ip_tenant,
        source_connection_id="conn_src_1",
        target_canonical_type="canonical.parent_entity",
        target_source_id="parent_target_100",
    )
    assert len(re_resolved) == 0


@pytest.mark.asyncio
async def test_replica_record_repository_list_by_stream_chunk(
    tenant_session: TenantSession,
    seeded_ip_tenant: str,
) -> None:
    repo = SqlAlchemyReplicaRecordRepository(tenant_session)

    for idx in range(5):
        rec = ReplicaRecord.create(
            tenant_id=seeded_ip_tenant,
            connection_id="conn_chunk_1",
            stream="records_chunk",
            record_key=f"rk_chunk_{idx}",
            data={"quantity": float(idx)},
            trace_id=f"trc_chunk_{idx}",
        )
        await repo.save(rec)

    chunk_1 = await repo.list_by_stream_chunk(
        tenant_id=seeded_ip_tenant,
        connection_id="conn_chunk_1",
        stream="records_chunk",
        after_id=None,
        limit=2,
    )
    assert len(chunk_1) == 2

    chunk_2 = await repo.list_by_stream_chunk(
        tenant_id=seeded_ip_tenant,
        connection_id="conn_chunk_1",
        stream="records_chunk",
        after_id=chunk_1[-1].id,
        limit=2,
    )
    assert len(chunk_2) == 2

    chunk_3 = await repo.list_by_stream_chunk(
        tenant_id=seeded_ip_tenant,
        connection_id="conn_chunk_1",
        stream="records_chunk",
        after_id=chunk_2[-1].id,
        limit=2,
    )
    assert len(chunk_3) == 1

    chunk_4 = await repo.list_by_stream_chunk(
        tenant_id=seeded_ip_tenant,
        connection_id="conn_chunk_1",
        stream="records_chunk",
        after_id=chunk_3[-1].id,
        limit=2,
    )
    assert len(chunk_4) == 0
