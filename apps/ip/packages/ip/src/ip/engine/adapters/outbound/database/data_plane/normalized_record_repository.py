"""SQLAlchemy canonical record projection repository delegating strictly to entity-specific CanonicalReaderPorts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.domain.normalization.normalized_record import NormalizedRecord
from ip.engine.ports.outbound.canonical_reader_port import (
    CanonicalReaderPort,
    CanonicalReaderRegistryPort,
)
from ip.engine.ports.outbound.normalized_record_repository_port import (
    NormalizedRecordRepositoryPort,
)
from sqlalchemy.ext.asyncio import AsyncSession

MAX_CROSS_VERTICAL_FETCH_WINDOW = 2000


class SqlAlchemyNormalizedRecordRepository(
    TenantSqlAlchemyRepository, NormalizedRecordRepositoryPort
):
    """Unified L3 canonical read facade querying entity-specific domain tables via `CanonicalReaderRegistryPort`.

    Clean V1: There is no generic `public.normalized_records` JSONB table. All Tier A canonical
    entities live in predefined typed domain tables accessed through registered
    `CanonicalReaderPort` adapters.
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        reader_registry: CanonicalReaderRegistryPort | None = None,
    ) -> None:
        super().__init__(session)
        self._reader_registry = reader_registry

    async def save(self, record: NormalizedRecord) -> None:
        """Drains trace & replay outbox events for L4 Stitch replay without writing a generic JSONB row."""
        self._drain_trace_events(record)
        if record.replay_count > 0:
            self._drain_events(record, default_tenant_id=record.tenant_id)
        else:
            record.clear_domain_events()
        await self._session.flush()

    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
        *,
        canonical_type: str | None = None,
    ) -> NormalizedRecord | None:
        if self._reader_registry is None:
            return None
        if canonical_type is not None:
            targeted_reader = self._reader_registry.get(canonical_type)
            if targeted_reader is None:
                return None
            return await targeted_reader.get_by_id(
                self._session,
                tenant_id=tenant_id,
                record_id=record_id,
            )
        prefix_reader = self._reader_registry.get_by_record_id(record_id)
        if prefix_reader is not None:
            return await prefix_reader.get_by_id(
                self._session,
                tenant_id=tenant_id,
                record_id=record_id,
            )
        for reader in self._reader_registry.all_readers():
            found = await reader.get_by_id(
                self._session,
                tenant_id=tenant_id,
                record_id=record_id,
            )
            if found is not None:
                return found
        return None

    async def list_by_source(
        self,
        tenant_id: str,
        canonical_type: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        if self._reader_registry is None:
            return ()
        reader = self._reader_registry.get(canonical_type)
        if reader is None:
            return ()
        domain_recs = list(
            await reader.list_by_source(
                self._session,
                tenant_id=tenant_id,
                source_id=source_id,
                connection_id=connection_id,
            )
        )
        epoch_min = datetime.min.replace(tzinfo=UTC)
        domain_recs.sort(key=lambda r: (r.normalized_at or epoch_min, r.id), reverse=True)
        return domain_recs

    async def list_latest_by_connection_chunk(
        self,
        tenant_id: str,
        *,
        connection_id: str,
        canonical_type: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        if self._reader_registry is None:
            return ()
        reader = self._reader_registry.get(canonical_type)
        if reader is None:
            return ()
        return await reader.list_latest_by_connection_chunk(
            self._session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            after_source_id=after_source_id,
            limit=limit,
        )

    async def find_dest_ids_by_natural_keys(
        self,
        tenant_id: str,
        *,
        connection_id: str,
        canonical_type: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        cleaned_keys = tuple({k.strip() for k in natural_keys if k and k.strip()})
        if not cleaned_keys or self._reader_registry is None:
            return {}
        reader = self._reader_registry.get(canonical_type)
        if reader is None:
            return {}
        return await reader.find_dest_ids_by_natural_keys(
            self._session,
            tenant_id=tenant_id,
            connection_id=connection_id,
            natural_key_field=natural_key_field,
            natural_keys=cleaned_keys,
        )

    async def list_records(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        canonical_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        if self._reader_registry is None:
            return ()
        if canonical_type is not None:
            single_reader = self._reader_registry.get(canonical_type)
            if single_reader is None:
                return ()
            return await single_reader.list_records(
                self._session,
                tenant_id=tenant_id,
                connection_id=connection_id,
                limit=limit,
                offset=offset,
            )
        fetch_window = min(offset + limit, MAX_CROSS_VERTICAL_FETCH_WINDOW)
        if offset >= MAX_CROSS_VERTICAL_FETCH_WINDOW:
            return ()
        seen_ids: set[str] = set()
        domain_records: list[NormalizedRecord] = []
        for reader in self._reader_registry.all_readers():
            recs = await reader.list_records(
                self._session,
                tenant_id=tenant_id,
                connection_id=connection_id,
                limit=fetch_window,
                offset=0,
            )
            for rec in recs:
                if rec.id not in seen_ids:
                    seen_ids.add(rec.id)
                    domain_records.append(rec)

        if not domain_records:
            return ()
        epoch_min = datetime.min.replace(tzinfo=UTC)
        domain_records.sort(
            key=lambda r: (r.normalized_at or epoch_min, r.id),
            reverse=True,
        )
        return domain_records[offset : min(offset + limit, MAX_CROSS_VERTICAL_FETCH_WINDOW)]

    def _resolve_readers_for_trace(
        self,
        canonical_types: Sequence[str] | None,
    ) -> tuple[CanonicalReaderPort, ...]:
        if self._reader_registry is None:
            return ()
        if canonical_types is None:
            return tuple(self._reader_registry.all_readers())
        targeted: list[CanonicalReaderPort] = []
        seen_types: set[str] = set()
        for raw_type in canonical_types:
            ctype = raw_type.strip()
            if not ctype or ctype in seen_types:
                continue
            seen_types.add(ctype)
            reader = self._reader_registry.get(ctype)
            if reader is not None:
                targeted.append(reader)
        return tuple(targeted)

    async def get_by_ids(
        self,
        tenant_id: str,
        *,
        refs_by_type: Mapping[str, Sequence[str]],
        connection_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        if self._reader_registry is None or not refs_by_type:
            return ()
        seen_ids: set[str] = set()
        domain_records: list[NormalizedRecord] = []
        for canonical_type, record_ids in refs_by_type.items():
            cleaned_ids = tuple(dict.fromkeys(rid.strip() for rid in record_ids if rid.strip()))
            if not cleaned_ids:
                continue
            reader = self._reader_registry.get(canonical_type)
            if reader is None:
                continue
            fetched = await reader.get_by_ids(
                self._session,
                tenant_id=tenant_id,
                record_ids=cleaned_ids,
                connection_id=connection_id,
            )
            for rec in fetched:
                if rec.id not in seen_ids:
                    seen_ids.add(rec.id)
                    domain_records.append(rec)
        if not domain_records:
            return ()
        epoch_min = datetime.min.replace(tzinfo=UTC)
        domain_records.sort(
            key=lambda r: (r.normalized_at or epoch_min, r.id),
            reverse=True,
        )
        sliced = domain_records[offset:]
        if limit is not None:
            return sliced[:limit]
        return sliced

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        canonical_types: Sequence[str] | None = None,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        if self._reader_registry is None:
            return ()
        readers = self._resolve_readers_for_trace(canonical_types)
        if not readers:
            return ()
        seen_ids: set[str] = set()
        domain_records: list[NormalizedRecord] = []
        for reader in readers:
            domain_recs = await reader.get_by_trace_id(
                self._session,
                tenant_id=tenant_id,
                trace_id=trace_id,
                limit=limit,
            )
            for rec in domain_recs:
                if rec.id not in seen_ids:
                    seen_ids.add(rec.id)
                    domain_records.append(rec)
        if not domain_records:
            return ()
        epoch_min = datetime.min.replace(tzinfo=UTC)
        domain_records.sort(key=lambda r: (r.normalized_at or epoch_min, r.id), reverse=True)
        if limit is not None:
            return domain_records[:limit]
        return domain_records
