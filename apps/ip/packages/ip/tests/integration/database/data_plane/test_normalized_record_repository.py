"""Narrow Integration Tests for SqlAlchemyNormalizedRecordRepository against real PostgreSQL."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from database.types import TenantSession
from ip.engine.adapters.outbound.database.data_plane.normalized_record_repository import (
    SqlAlchemyNormalizedRecordRepository,
)
from ip.engine.adapters.outbound.database.models.data_plane import (
    IpDataPlaneOutboxRecord,
    IpTraceEventModel,
)
from ip.engine.domain.enums import IpEventType
from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.domain.normalization.registries import CanonicalReaderRegistry
from ip.engine.ports.outbound.canonical_reader_port import CanonicalReaderPort
from sqlalchemy import select, text

pytestmark = pytest.mark.integration


class _StubCanonicalReader(CanonicalReaderPort):
    """Domain-neutral in-memory reader verifying SqlAlchemyNormalizedRecordRepository delegation."""

    def __init__(self, canonical_type: str, records: list[NormalizedRecord]) -> None:
        self._canonical_type = canonical_type
        self._records = records

    @property
    def canonical_type(self) -> str:
        return self._canonical_type

    async def get_by_id(
        self, session: object, *, tenant_id: str, record_id: str
    ) -> NormalizedRecord | None:
        _ = session
        return next(
            (r for r in self._records if r.tenant_id == tenant_id and r.id == record_id),
            None,
        )

    async def get_by_ids(
        self,
        session: object,
        *,
        tenant_id: str,
        record_ids: Sequence[str],
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        wanted = set(record_ids)
        return [
            r
            for r in self._records
            if r.tenant_id == tenant_id
            and r.id in wanted
            and (connection_id is None or r.connection_id == connection_id)
        ]

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        return [
            r
            for r in self._records
            if r.tenant_id == tenant_id
            and r.source_id == source_id
            and (connection_id is None or r.connection_id == connection_id)
        ]

    async def list_latest_by_connection_chunk(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        _ = (session, after_source_id)
        return [
            r
            for r in self._records
            if r.tenant_id == tenant_id and r.connection_id == connection_id
        ][:limit]

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        _ = (session, tenant_id, connection_id, natural_key_field, natural_keys)
        return {}

    async def list_records(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        rows = [
            r
            for r in self._records
            if r.tenant_id == tenant_id
            and (connection_id is None or r.connection_id == connection_id)
        ]
        return rows[offset : offset + limit]

    async def get_by_trace_id(
        self,
        session: object,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        items = [r for r in self._records if r.tenant_id == tenant_id and r.trace_id == trace_id]
        return items[:limit] if limit is not None else items


@pytest.mark.asyncio
async def test_l3_normalized_record_repository_reader_delegation(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_l3"
    await tenant_session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": tenant_id},
    )
    norm = NormalizedRecord.create(
        tenant_id=tenant_id,
        connection_id="ip_conn_l3",
        canonical_type="canonical.record_alpha.v1",
        source_id="REC-300",
        canonical_data={"external_id": "REC-300", "amount": 55.2},
        trace_id="ip_trc_l3_001",
    )
    registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    registry.register(_StubCanonicalReader("canonical.record_alpha.v1", [norm]))
    norm_repo = SqlAlchemyNormalizedRecordRepository(tenant_session, reader_registry=registry)

    await norm_repo.save(norm)

    fetched_norm = await norm_repo.get_by_id(norm.id, tenant_id)
    assert fetched_norm is not None
    assert fetched_norm.canonical_type == "canonical.record_alpha.v1"

    by_source = await norm_repo.list_by_source(
        tenant_id=tenant_id,
        canonical_type="canonical.record_alpha.v1",
        source_id="REC-300",
    )
    assert len(by_source) == 1

    # Replay clone drains NormalizedRecordCreatedEvent into public.ip_outbox
    replayed = norm.clone_for_replay(
        new_trace_id="ip_trc_l3_002",
        modified_canonical_data={"external_id": "REC-300", "amount": 99.9},
        actor="ops@soopa.io",
    )
    await norm_repo.save(replayed)

    outbox_rows = (
        (
            await tenant_session.execute(
                select(IpDataPlaneOutboxRecord).where(
                    IpDataPlaneOutboxRecord.tenant_id == tenant_id,
                    IpDataPlaneOutboxRecord.event_type
                    == IpEventType.NORMALIZED_RECORD_CREATED.value,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(outbox_rows) == 1

    trace_rows = (
        (
            await tenant_session.execute(
                select(IpTraceEventModel).where(
                    IpTraceEventModel.tenant_id == tenant_id,
                    IpTraceEventModel.trace_id == "ip_trc_l3_002",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(trace_rows) == 1
