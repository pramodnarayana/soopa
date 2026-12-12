"""Pure unit tests for SqlAlchemyNormalizedRecordRepository delegating to CanonicalReaderRegistryPort."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from database.provider import DatabaseProvider, get_async_engine
from ip.engine.adapters.outbound.database.data_plane.normalization_ledger_repository import (
    SqlAlchemyNormalizationLedgerRepository,
)
from ip.engine.adapters.outbound.database.data_plane.normalized_record_repository import (
    SqlAlchemyNormalizedRecordRepository,
)
from ip.engine.adapters.outbound.database.models.base import IpTenantBase
from ip.engine.adapters.outbound.database.models.data_plane import (
    IpDataPlaneOutboxRecord,
    IpTraceEventModel,
    NormalizationLedgerModel,
)
from ip.engine.domain.normalization.enums import NormalizationOutcome
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    ProducedCanonicalRef,
)
from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.domain.normalization.registries import CanonicalReaderRegistry
from ip.engine.ports.outbound.canonical_reader_port import (
    CanonicalReaderPort,
    CanonicalReaderRegistryPort,
)
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.ext.compiler import compiles


@compiles(JSONB, "sqlite")
def _compile_jsonb_for_sqlite(_type: JSONB, _compiler: object, **_kw: object) -> str:
    return "JSON"


class _StubCanonicalReader(CanonicalReaderPort):
    def __init__(
        self,
        records: Sequence[NormalizedRecord],
        *,
        canonical_type: str = "canonical.record_alpha.v1",
        id_prefix: str | None = None,
    ) -> None:
        self._records = list(records)
        self._canonical_type = canonical_type
        self._id_prefix = id_prefix
        self.get_by_id_calls = 0
        self.get_by_trace_id_calls = 0

    @property
    def canonical_type(self) -> str:
        return self._canonical_type

    @property
    def id_prefix(self) -> str | None:
        return self._id_prefix

    async def get_by_id(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        record_id: str,
    ) -> NormalizedRecord | None:
        _ = session
        self.get_by_id_calls += 1
        return next(
            (r for r in self._records if r.id == record_id and r.tenant_id == tenant_id),
            None,
        )

    async def get_by_ids(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        record_ids: Sequence[str],
        connection_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        target_ids = set(record_ids)
        items = [
            r
            for r in self._records
            if r.id in target_ids
            and r.tenant_id == tenant_id
            and (connection_id is None or r.connection_id == connection_id)
        ]
        sliced = items[offset:]
        return sliced[:limit] if limit is not None else sliced

    async def list_by_source(
        self,
        session: AsyncSession,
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
        session: AsyncSession,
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
        session: AsyncSession,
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
        session: AsyncSession,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        matched = [
            r
            for r in self._records
            if r.tenant_id == tenant_id
            and (connection_id is None or r.connection_id == connection_id)
        ]
        return matched[offset : offset + limit]

    async def get_by_trace_id(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        _ = session
        self.get_by_trace_id_calls += 1
        items = [r for r in self._records if r.tenant_id == tenant_id and r.trace_id == trace_id]
        return items[:limit] if limit is not None else items


class _StubCanonicalReaderRegistry(CanonicalReaderRegistryPort):
    def __init__(self, readers: Sequence[CanonicalReaderPort]) -> None:
        self._by_type = {r.canonical_type: r for r in readers}

    def register(self, reader: CanonicalReaderPort) -> None:
        self._by_type[reader.canonical_type] = reader

    def get(self, canonical_type: str) -> CanonicalReaderPort | None:
        return self._by_type.get(canonical_type)

    def all_readers(self) -> tuple[CanonicalReaderPort, ...]:
        return tuple(self._by_type.values())


@pytest.mark.asyncio
async def test_normalized_record_repository_delegates_reads_to_canonical_reader() -> None:
    norm = NormalizedRecord.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        canonical_type="canonical.record_alpha.v1",
        source_id="REC-100",
        canonical_data={"external_id": "REC-100"},
        trace_id="trc_01",
        replay_count=1,
    )
    registry = _StubCanonicalReaderRegistry([_StubCanonicalReader([norm])])

    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: IpTenantBase.metadata.create_all(
                    sync_conn,
                    tables=[
                        IpTraceEventModel.__table__,
                        IpDataPlaneOutboxRecord.__table__,
                    ],
                )
            )

        async with provider.session() as session:
            repo = SqlAlchemyNormalizedRecordRepository(session, reader_registry=registry)
            fetched = await repo.get_by_id(norm.id, "ten_01")
            assert fetched is not None
            assert fetched.canonical_type == "canonical.record_alpha.v1"

            by_trace = await repo.get_by_trace_id("trc_01", "ten_01")
            assert len(by_trace) == 1
            assert by_trace[0].id == norm.id

            # save() drains replay outbox events without requiring any generic normalized_records table
            await repo.save(norm)
            outbox_rows = (await session.execute(select(IpDataPlaneOutboxRecord))).scalars().all()
            assert len(outbox_rows) == 1
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_get_by_trace_id_queries_only_targeted_canonical_readers() -> None:
    alpha_rec = NormalizedRecord.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        canonical_type="canonical.record_alpha.v1",
        source_id="ALPHA-1",
        canonical_data={"code": "A1"},
        trace_id="trc_targeted_01",
    )
    alpha_reader = _StubCanonicalReader(
        [alpha_rec],
        canonical_type="canonical.record_alpha.v1",
        id_prefix="ip_alpha",
    )
    beta_reader = _StubCanonicalReader(
        [],
        canonical_type="canonical.record_beta.v1",
        id_prefix="ip_beta",
    )
    registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    registry.register(alpha_reader)
    registry.register(beta_reader)

    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.session() as session:
            repo = SqlAlchemyNormalizedRecordRepository(session, reader_registry=registry)
            rows = await repo.get_by_trace_id(
                "trc_targeted_01",
                "ten_01",
                canonical_types=("canonical.record_alpha.v1",),
            )
            assert [r.id for r in rows] == [alpha_rec.id]
            assert alpha_reader.get_by_trace_id_calls == 1
            assert beta_reader.get_by_trace_id_calls == 0
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_get_by_id_routes_by_unique_prefix_without_cross_vertical_scan() -> None:
    alpha_rec = NormalizedRecord.create(
        tenant_id="ten_01",
        connection_id="conn_01",
        canonical_type="canonical.record_alpha.v1",
        source_id="ALPHA-2",
        canonical_data={"code": "A2"},
        trace_id="trc_prefix_01",
    )
    alpha_rec.id = "ip_alpha_001"
    alpha_reader = _StubCanonicalReader(
        [alpha_rec],
        canonical_type="canonical.record_alpha.v1",
        id_prefix="ip_alpha",
    )
    beta_reader = _StubCanonicalReader(
        [],
        canonical_type="canonical.record_beta.v1",
        id_prefix="ip_beta",
    )
    registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    registry.register(alpha_reader)
    registry.register(beta_reader)

    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.session() as session:
            repo = SqlAlchemyNormalizedRecordRepository(session, reader_registry=registry)
            found = await repo.get_by_id("ip_alpha_001", "ten_01")
            assert found is not None
            assert found.id == "ip_alpha_001"
            assert alpha_reader.get_by_id_calls == 1
            assert beta_reader.get_by_id_calls == 0
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_get_by_id_with_explicit_canonical_type_skips_unrelated_readers() -> None:
    alpha_reader = _StubCanonicalReader(
        [],
        canonical_type="canonical.record_alpha.v1",
        id_prefix="ip_alpha",
    )
    beta_reader = _StubCanonicalReader(
        [],
        canonical_type="canonical.record_beta.v1",
        id_prefix="ip_beta",
    )
    registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    registry.register(alpha_reader)
    registry.register(beta_reader)

    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.session() as session:
            repo = SqlAlchemyNormalizedRecordRepository(session, reader_registry=registry)
            found = await repo.get_by_id(
                "ip_missing_99",
                "ten_01",
                canonical_type="canonical.record_alpha.v1",
            )
            assert found is None
            assert alpha_reader.get_by_id_calls == 1
            assert beta_reader.get_by_id_calls == 0
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_normalization_ledger_lists_canonical_types_by_trace_id() -> None:
    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: IpTenantBase.metadata.create_all(
                    sync_conn,
                    tables=[
                        NormalizationLedgerModel.__table__,
                        IpTraceEventModel.__table__,
                        IpDataPlaneOutboxRecord.__table__,
                    ],
                )
            )
        async with provider.session() as session:
            ledger_repo = SqlAlchemyNormalizationLedgerRepository(session)
            entry = NormalizationLedgerEntry.create(
                tenant_id="ten_01",
                replica_record_id="rep_01",
                replica_version=1,
                normalizer_id="norm.alpha",
                produced_canonical_refs=(
                    ProducedCanonicalRef(
                        canonical_type="canonical.record_alpha.v1",
                        record_id="ip_alpha_001",
                        source_id="SRC-1",
                    ),
                    ProducedCanonicalRef(
                        canonical_type="canonical.record_alpha.v1",
                        record_id="ip_alpha_002",
                        source_id="SRC-2",
                    ),
                ),
                outcome=NormalizationOutcome.NORMALIZED,
                trace_id="trc_ledger_01",
                correlation_id="corr_01",
            )
            await ledger_repo.record_entry(entry)
            await session.flush()

            types = await ledger_repo.list_canonical_types_by_trace_id(
                tenant_id="ten_01",
                trace_id="trc_ledger_01",
            )
            assert types == ("canonical.record_alpha.v1",)

            refs = await ledger_repo.list_canonical_refs_by_trace_id(
                tenant_id="ten_01",
                trace_id="trc_ledger_01",
            )
            assert [r.record_id for r in refs] == ["ip_alpha_001", "ip_alpha_002"]

            # Append-only: recording v2 on trc_ledger_02 preserves trc_ledger_01 history
            entry_v2 = NormalizationLedgerEntry.create(
                tenant_id="ten_01",
                replica_record_id="rep_01",
                replica_version=2,
                normalizer_id="norm.alpha",
                produced_canonical_refs=(
                    ProducedCanonicalRef(
                        canonical_type="canonical.record_alpha.v1",
                        record_id="ip_alpha_001",
                        source_id="SRC-1",
                    ),
                ),
                outcome=NormalizationOutcome.NORMALIZED,
                trace_id="trc_ledger_02",
                correlation_id="corr_02",
            )
            await ledger_repo.record_entry(entry_v2)
            await session.flush()

            v1_refs = await ledger_repo.list_canonical_refs_by_trace_id(
                tenant_id="ten_01",
                trace_id="trc_ledger_01",
            )
            assert len(v1_refs) == 2
            latest_ver = await ledger_repo.get_latest_version(
                tenant_id="ten_01",
                replica_record_id="rep_01",
                normalizer_id="norm.alpha",
            )
            assert latest_ver == 2
    finally:
        await provider.close()


def test_canonical_reader_registry_rejects_duplicate_id_prefix() -> None:
    registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    registry.register(
        _StubCanonicalReader(
            [],
            canonical_type="canonical.record_alpha.v1",
            id_prefix="ip_shared",
        )
    )
    with pytest.raises(ValueError, match="Duplicate canonical reader id_prefix"):
        registry.register(
            _StubCanonicalReader(
                [],
                canonical_type="canonical.record_beta.v1",
                id_prefix="ip_shared",
            )
        )


@pytest.mark.asyncio
async def test_get_by_id_returns_none_for_unknown_explicit_canonical_type() -> None:
    alpha_reader = _StubCanonicalReader(
        [],
        canonical_type="canonical.record_alpha.v1",
        id_prefix="ip_alpha",
    )
    registry: CanonicalReaderRegistry[CanonicalReaderPort] = CanonicalReaderRegistry()
    registry.register(alpha_reader)

    provider = DatabaseProvider(get_async_engine("sqlite+aiosqlite:///:memory:"))
    try:
        async with provider.session() as session:
            repo = SqlAlchemyNormalizedRecordRepository(session, reader_registry=registry)
            found = await repo.get_by_id(
                "ip_alpha_001",
                "ten_01",
                canonical_type="canonical.unknown.v1",
            )
            assert found is None
            assert alpha_reader.get_by_id_calls == 0
    finally:
        await provider.close()
