"""SQLAlchemy repository adapter for NormalizationLedger aggregates on tenant shards."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.data_plane import NormalizationLedgerModel
from ip.engine.domain.normalization.enums import NormalizationOutcome
from ip.engine.domain.normalization.ledger import (
    NormalizationLedgerEntry,
    ProducedCanonicalRef,
)
from ip.engine.ports.outbound.normalization_ledger_repository_port import (
    NormalizationLedgerRepositoryPort,
)
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession


def _deserialize_produced_refs(raw_refs: object) -> tuple[ProducedCanonicalRef, ...]:
    refs: list[ProducedCanonicalRef] = []
    if not isinstance(raw_refs, list):
        return ()
    for item in raw_refs:
        if isinstance(item, dict):
            raw_type = item.get("canonical_type")
            raw_record_id = item.get("record_id")
            raw_source_id = item.get("source_id")
            canonical_type = raw_type.strip() if isinstance(raw_type, str) else ""
            record_id = raw_record_id.strip() if isinstance(raw_record_id, str) else ""
            source_id = raw_source_id.strip() if isinstance(raw_source_id, str) else ""
            if canonical_type and record_id:
                refs.append(
                    ProducedCanonicalRef(
                        canonical_type=canonical_type,
                        record_id=record_id,
                        source_id=source_id or record_id,
                    )
                )
    return tuple(refs)


def _serialize_produced_refs(refs: Sequence[ProducedCanonicalRef]) -> list[dict[str, str]]:
    return [
        {
            "canonical_type": ref.canonical_type,
            "record_id": ref.record_id,
            "source_id": ref.source_id,
        }
        for ref in refs
    ]


class SqlAlchemyNormalizationLedgerRepository(
    TenantSqlAlchemyRepository, NormalizationLedgerRepositoryPort
):
    """PostgreSQL SQLAlchemy implementation of append-only NormalizationLedgerRepositoryPort."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_domain_model(record: NormalizationLedgerModel) -> NormalizationLedgerEntry:
        return NormalizationLedgerEntry(
            id=record.id,
            tenant_id=record.tenant_id,
            replica_record_id=record.replica_record_id,
            replica_version=record.replica_version,
            normalizer_id=record.normalizer_id,
            produced_canonical_refs=_deserialize_produced_refs(record.produced_canonical_refs),
            outcome=NormalizationOutcome(record.outcome),
            trace_id=record.trace_id,
            correlation_id=record.correlation_id,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_orm_model(entry: NormalizationLedgerEntry) -> NormalizationLedgerModel:
        return NormalizationLedgerModel(
            id=entry.id,
            tenant_id=entry.tenant_id,
            replica_record_id=entry.replica_record_id,
            replica_version=entry.replica_version,
            normalizer_id=entry.normalizer_id,
            produced_canonical_refs=_serialize_produced_refs(entry.produced_canonical_refs),
            outcome=entry.outcome.value,
            trace_id=entry.trace_id,
            correlation_id=entry.correlation_id,
            created_at=entry.created_at,
        )

    @staticmethod
    def _update_record_from_domain(
        record: NormalizationLedgerModel, entry: NormalizationLedgerEntry
    ) -> None:
        record.produced_canonical_refs = _serialize_produced_refs(entry.produced_canonical_refs)
        record.outcome = entry.outcome.value
        record.correlation_id = entry.correlation_id
        record.created_at = entry.created_at

    async def get_latest_version(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> int | None:
        """Retrieve highest processed replica version for this replica and normalizer."""
        stmt = (
            select(NormalizationLedgerModel.replica_version)
            .where(
                NormalizationLedgerModel.tenant_id == tenant_id,
                NormalizationLedgerModel.replica_record_id == replica_record_id,
                NormalizationLedgerModel.normalizer_id == normalizer_id,
            )
            .order_by(NormalizationLedgerModel.replica_version.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_produced_refs(
        self,
        *,
        tenant_id: str,
        replica_record_id: str,
        normalizer_id: str,
    ) -> tuple[ProducedCanonicalRef, ...]:
        """Retrieve canonical references produced by the most recent normalization run."""
        stmt = (
            select(NormalizationLedgerModel)
            .where(
                NormalizationLedgerModel.tenant_id == tenant_id,
                NormalizationLedgerModel.replica_record_id == replica_record_id,
                NormalizationLedgerModel.normalizer_id == normalizer_id,
                NormalizationLedgerModel.outcome.in_(
                    [NormalizationOutcome.NORMALIZED.value, NormalizationOutcome.TOMBSTONED.value]
                ),
            )
            .order_by(
                NormalizationLedgerModel.replica_version.desc(),
                NormalizationLedgerModel.created_at.desc(),
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        record = result.scalars().first()
        if record is None:
            return ()
        domain = self._to_domain_model(record)
        return domain.produced_canonical_refs

    async def record_entry(self, entry: NormalizationLedgerEntry) -> None:
        """Atomically upserts a normalization ledger execution entry and drains events."""
        serialized_refs = _serialize_produced_refs(entry.produced_canonical_refs)
        stmt = (
            pg_insert(NormalizationLedgerModel)
            .values(
                id=entry.id,
                tenant_id=entry.tenant_id,
                replica_record_id=entry.replica_record_id,
                replica_version=entry.replica_version,
                normalizer_id=entry.normalizer_id,
                produced_canonical_refs=serialized_refs,
                outcome=entry.outcome.value,
                trace_id=entry.trace_id,
                correlation_id=entry.correlation_id,
                created_at=entry.created_at,
            )
            .on_conflict_do_update(
                constraint="uq_ip_norm_ledger_execution",
                set_={
                    "produced_canonical_refs": serialized_refs,
                    "outcome": entry.outcome.value,
                    "correlation_id": entry.correlation_id,
                    "created_at": entry.created_at,
                },
            )
        )
        await self.session.execute(stmt)
        self._drain_events(entry, default_tenant_id=entry.tenant_id)
        self._drain_trace_events(entry)
        await self.session.flush()

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizationLedgerEntry]:
        """Returns normalization ledger entries for a trace via idx_norm_ledger_trace."""
        stmt = (
            select(NormalizationLedgerModel)
            .where(
                NormalizationLedgerModel.tenant_id == tenant_id,
                NormalizationLedgerModel.trace_id == trace_id,
            )
            .order_by(NormalizationLedgerModel.created_at.asc(), NormalizationLedgerModel.id.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        records = (await self.session.execute(stmt)).scalars().all()
        return [self._to_domain_model(record) for record in records]

    async def list_canonical_refs_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
    ) -> tuple[ProducedCanonicalRef, ...]:
        """Returns deduplicated canonical references produced for a trace via idx_norm_ledger_trace."""
        stmt = (
            select(NormalizationLedgerModel.produced_canonical_refs)
            .where(
                NormalizationLedgerModel.tenant_id == tenant_id,
                NormalizationLedgerModel.trace_id == trace_id,
            )
            .order_by(NormalizationLedgerModel.created_at.asc(), NormalizationLedgerModel.id.asc())
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        seen: dict[tuple[str, str], ProducedCanonicalRef] = {}
        for raw_refs in rows:
            for ref in _deserialize_produced_refs(raw_refs):
                seen.setdefault((ref.canonical_type, ref.record_id), ref)
        return tuple(seen.values())

    async def list_canonical_types_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
    ) -> tuple[str, ...]:
        """Returns deduplicated canonical entity types produced for a trace via idx_norm_ledger_trace."""
        refs = await self.list_canonical_refs_by_trace_id(
            tenant_id=tenant_id,
            trace_id=trace_id,
        )
        return tuple(dict.fromkeys(ref.canonical_type for ref in refs))
