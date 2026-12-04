"""Co-located CQRS use cases for Global Entity Map (GEM) Crosswalk listing, reconciliation, and confirmation."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass

import structlog
from seedwork.utils import generate_id

from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.exceptions import (
    GemCrosswalkConflictError,
    GemEntryNotFoundError,
    InvalidConnectionConfigError,
    IpError,
    Result,
)
from ip.engine.domain.normalization.enums import GemMatchStatus
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap, NormalizedRecord
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)

_DEFAULT_RECONCILE_CHUNK_SIZE = 200
_MAX_RECONCILE_CHUNK_SIZE = 500
_DEFAULT_MAX_RECONCILE_RECORDS = 5000
_HARD_MAX_RECONCILE_RECORDS = 10000
_MAX_LIST_GEM_LIMIT = 500
_CHUNK_YIELD_SECONDS = 0.1


@dataclass(frozen=True)
class GemEntryDTO:
    """Pure boundary DTO representing a GlobalEntityMap crosswalk entry."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None
    entity_domain: str
    canonical_id: str
    source_connection_id: str
    source_entity_id: str
    dest_connection_id: str | None
    dest_entity_id: str | None
    natural_key: str | None
    match_status: str
    created_at: str
    updated_at: str
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0


@dataclass(frozen=True)
class ListGemEntriesQuery:
    """Query to list GlobalEntityMap crosswalk entries with optional filters."""

    tenant_id: str
    entity_domain: str | None = None
    source_connection_id: str | None = None
    dest_connection_id: str | None = None
    match_status: str | None = None
    limit: int = 50
    offset: int = 0


@dataclass(frozen=True)
class ConfirmGemMatchCommand:
    """Command explicitly confirming a destination external ID for a GEM crosswalk entry."""

    tenant_id: str
    gem_id: str
    dest_connection_id: str
    dest_entity_id: str
    actor: str = "SYSTEM"


@dataclass(frozen=True)
class ReconcileEntityCrosswalkCommand:
    """Command to reconcile normalized records from two connections into GEM by natural key."""

    tenant_id: str
    entity_domain: str
    source_connection_id: str
    dest_connection_id: str
    natural_key_field: str
    chunk_size: int = _DEFAULT_RECONCILE_CHUNK_SIZE
    max_records: int = _DEFAULT_MAX_RECONCILE_RECORDS
    trace_id: str | None = None


@dataclass(frozen=True)
class ReconcileEntityCrosswalkResultDTO:
    """Summary counters produced by a GEM crosswalk reconciliation pass."""

    entity_domain: str
    source_connection_id: str
    dest_connection_id: str
    natural_key_field: str
    scanned_source_count: int
    indexed_dest_count: int
    auto_matched_count: int
    unmatched_count: int
    already_confirmed_count: int


def _to_gem_dto(entry: GlobalEntityMap) -> GemEntryDTO:
    return GemEntryDTO(
        id=entry.id,
        tenant_id=entry.tenant_id,
        trace_id=entry.trace_id,
        correlation_id=entry.correlation_id,
        parent_trace_id=entry.parent_trace_id,
        original_trace_id=entry.original_trace_id,
        replay_count=entry.replay_count,
        entity_domain=str(entry.entity_domain),
        canonical_id=entry.canonical_id,
        source_connection_id=entry.source_connection_id,
        source_entity_id=entry.source_entity_id,
        dest_connection_id=entry.dest_connection_id,
        dest_entity_id=entry.dest_entity_id,
        natural_key=entry.natural_key,
        match_status=entry.match_status.value,
        created_at=entry.created_at.isoformat(),
        updated_at=entry.updated_at.isoformat(),
    )


def _extract_natural_key(canonical_data: Mapping[str, object], field_name: str) -> str | None:
    current: object = canonical_data
    for segment in field_name.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(segment)
        if current is None:
            return None
    if isinstance(current, (bool, dict, list)):
        return None
    cleaned = str(current).strip()
    return cleaned if cleaned else None


class ListGemEntriesUseCase:
    """Lists GlobalEntityMap crosswalk entries from the tenant's Data Plane shard."""

    def __init__(self, *, uow_provider: IpDataPlaneUnitOfWorkProviderPort) -> None:
        self._uow_provider = uow_provider

    async def execute(self, query: ListGemEntriesQuery) -> Result[tuple[GemEntryDTO, ...], IpError]:
        if query.match_status is not None:
            try:
                GemMatchStatus(query.match_status.strip().upper())
            except ValueError:
                return Result.err(
                    InvalidConnectionConfigError(
                        field_name="match_status",
                        message=f"Unsupported GEM match_status '{query.match_status}'.",
                    )
                )

        shard_res = await self._uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        shard_id, shard_dsn = shard_res.unwrap()

        normalized_status = (
            query.match_status.strip().upper() if query.match_status is not None else None
        )
        clamped_limit = max(1, min(query.limit, _MAX_LIST_GEM_LIMIT))
        clamped_offset = max(0, query.offset)
        async with self._uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as uow:
            entries = await uow.entity_maps.list_entries(
                query.tenant_id,
                entity_domain=query.entity_domain,
                source_connection_id=query.source_connection_id,
                dest_connection_id=query.dest_connection_id,
                match_status=normalized_status,
                limit=clamped_limit,
                offset=clamped_offset,
            )
            return Result.ok(tuple(_to_gem_dto(entry) for entry in entries))


class ConfirmGemMatchUseCase:
    """Confirms a destination connection & external ID binding on an existing GEM entry."""

    def __init__(self, *, uow_provider: IpDataPlaneUnitOfWorkProviderPort) -> None:
        self._uow_provider = uow_provider

    async def execute(self, cmd: ConfirmGemMatchCommand) -> Result[GemEntryDTO, IpError]:
        bound = logger.bind(
            tenant_id=cmd.tenant_id,
            gem_id=cmd.gem_id,
            dest_connection_id=cmd.dest_connection_id,
            actor=cmd.actor,
        )
        bound.info("confirm_gem_match.received")

        dest_conn_id = cmd.dest_connection_id.strip()
        dest_entity_id = cmd.dest_entity_id.strip()
        if not dest_conn_id:
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="dest_connection_id",
                    message="dest_connection_id must not be empty.",
                )
            )
        if not dest_entity_id:
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="dest_entity_id",
                    message="dest_entity_id must not be empty.",
                )
            )

        shard_res = await self._uow_provider.resolve_shard_info(cmd.tenant_id)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        shard_id, shard_dsn = shard_res.unwrap()

        async with self._uow_provider.get_data_plane_uow(cmd.tenant_id, shard_id, shard_dsn) as uow:
            entry = await uow.entity_maps.get_by_id(cmd.tenant_id, cmd.gem_id)
            if entry is None:
                bound.error("confirm_gem_match.not_found")
                return Result.err(
                    GemEntryNotFoundError(
                        gem_id=cmd.gem_id,
                        message=f"GlobalEntityMap entry '{cmd.gem_id}' not found for tenant '{cmd.tenant_id}'.",
                    )
                )
            if dest_conn_id == entry.source_connection_id:
                bound.error(
                    "confirm_gem_match.self_binding_rejected",
                    source_connection_id=entry.source_connection_id,
                )
                return Result.err(
                    InvalidConnectionConfigError(
                        field_name="dest_connection_id",
                        message="dest_connection_id must be distinct from source_connection_id.",
                    )
                )
            await uow.acquire_advisory_xact_lock(
                f"gem:{cmd.tenant_id}:{entry.entity_domain}:{entry.source_connection_id}:{entry.source_entity_id}:{dest_conn_id}"
            )
            conflict = await uow.entity_maps.get_by_source_and_dest(
                tenant_id=cmd.tenant_id,
                entity_domain=str(entry.entity_domain),
                source_connection_id=entry.source_connection_id,
                source_entity_id=entry.source_entity_id,
                dest_connection_id=dest_conn_id,
            )
            if conflict is not None and conflict.id != entry.id:
                bound.error(
                    "confirm_gem_match.conflict",
                    conflicting_gem_id=conflict.id,
                )
                return Result.err(
                    GemCrosswalkConflictError(
                        entity_domain=str(entry.entity_domain),
                        message=(
                            f"Source entity '{entry.source_entity_id}' already has a GEM entry "
                            f"('{conflict.id}') bound to destination connection '{dest_conn_id}'."
                        ),
                        details={
                            "gem_id": entry.id,
                            "conflicting_gem_id": conflict.id,
                            "dest_connection_id": dest_conn_id,
                        },
                    )
                )
            entry.confirm_destination(
                dest_connection_id=dest_conn_id,
                dest_entity_id=dest_entity_id,
                actor=cmd.actor,
            )
            await uow.entity_maps.save(entry)
            await uow.commit()

        bound.info(
            "confirm_gem_match.completed",
            dest_entity_id=dest_entity_id,
            match_status=entry.match_status.value,
        )
        return Result.ok(_to_gem_dto(entry))


class ReconcileEntityCrosswalkUseCase:
    """Matches synced source & destination normalized records by natural key into GEM in bounded chunks."""

    def __init__(self, *, uow_provider: IpDataPlaneUnitOfWorkProviderPort) -> None:
        self._uow_provider = uow_provider

    @staticmethod
    def _validate_command(
        cmd: ReconcileEntityCrosswalkCommand,
    ) -> Result[tuple[str, str, str, str, int, int], IpError]:
        entity_domain = cmd.entity_domain.strip()
        source_conn_id = cmd.source_connection_id.strip()
        dest_conn_id = cmd.dest_connection_id.strip()
        natural_key_field = cmd.natural_key_field.strip()
        chunk_size = max(1, min(cmd.chunk_size, _MAX_RECONCILE_CHUNK_SIZE))
        max_records = max(1, min(cmd.max_records, _HARD_MAX_RECONCILE_RECORDS))
        if not entity_domain:
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="entity_domain",
                    message="entity_domain must not be empty.",
                )
            )
        if not source_conn_id or not dest_conn_id:
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="source_connection_id",
                    message="Both source_connection_id and dest_connection_id are required.",
                )
            )
        if source_conn_id == dest_conn_id:
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="dest_connection_id",
                    message="source_connection_id and dest_connection_id must be distinct.",
                )
            )
        if not natural_key_field:
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="natural_key_field",
                    message="natural_key_field must not be empty.",
                )
            )
        return Result.ok(
            (
                entity_domain,
                source_conn_id,
                dest_conn_id,
                natural_key_field,
                chunk_size,
                max_records,
            )
        )

    @staticmethod
    def _select_existing_entry(
        *,
        entries_for_source: list[GlobalEntityMap],
        dest_conn_id: str,
    ) -> GlobalEntityMap | None:
        for candidate in entries_for_source:
            if candidate.dest_connection_id == dest_conn_id:
                return candidate
        for candidate in entries_for_source:
            if candidate.dest_connection_id is None:
                return candidate
        return None

    @staticmethod
    async def _reconcile_single_record(
        uow: IpDataPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        entity_domain: str,
        source_conn_id: str,
        dest_conn_id: str,
        trace_id: str,
        rec: NormalizedRecord,
        nkey: str | None,
        matched_dest_id: str | None,
        existing: GlobalEntityMap | None,
    ) -> GemMatchStatus:
        if existing is not None and existing.match_status is GemMatchStatus.CONFIRMED:
            return GemMatchStatus.CONFIRMED

        if existing is not None:
            existing.update_natural_key(nkey)
            if matched_dest_id is not None:
                existing.bind_destination(
                    dest_connection_id=dest_conn_id,
                    dest_entity_id=matched_dest_id,
                )
            else:
                existing.mark_unmatched(natural_key=nkey)
            await uow.entity_maps.save(existing)
            return existing.match_status

        status = (
            GemMatchStatus.AUTO_MATCHED if matched_dest_id is not None else GemMatchStatus.UNMATCHED
        )
        new_entry = GlobalEntityMap.create(
            tenant_id=tenant_id,
            trace_id=trace_id,
            correlation_id=rec.correlation_id or nkey,
            entity_domain=entity_domain,
            canonical_id=rec.id,
            source_connection_id=source_conn_id,
            source_entity_id=rec.source_id,
            dest_connection_id=dest_conn_id if matched_dest_id is not None else None,
            dest_entity_id=matched_dest_id,
            natural_key=nkey,
            match_status=status,
        )
        await uow.entity_maps.save(new_entry)
        return status

    async def execute(
        self, cmd: ReconcileEntityCrosswalkCommand
    ) -> Result[ReconcileEntityCrosswalkResultDTO, IpError]:
        validated = self._validate_command(cmd)
        if validated.is_err:
            return Result.err(validated.unwrap_err())
        (
            entity_domain,
            source_conn_id,
            dest_conn_id,
            natural_key_field,
            chunk_size,
            max_records,
        ) = validated.unwrap()
        trace_id = cmd.trace_id or generate_id(IpIdPrefix.TRACE.value)

        bound = logger.bind(
            tenant_id=cmd.tenant_id,
            entity_domain=entity_domain,
            source_connection_id=source_conn_id,
            dest_connection_id=dest_conn_id,
            natural_key_field=natural_key_field,
            max_records=max_records,
            trace_id=trace_id,
        )
        bound.info("reconcile_entity_crosswalk.started")

        shard_res = await self._uow_provider.resolve_shard_info(cmd.tenant_id)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        shard_id, shard_dsn = shard_res.unwrap()

        scanned_source_count = 0
        auto_matched_count = 0
        unmatched_count = 0
        already_confirmed_count = 0
        matched_dest_keys: set[str] = set()
        after_source_id: str | None = None

        while scanned_source_count < max_records:
            remaining = max_records - scanned_source_count
            page_limit = min(chunk_size, remaining)
            async with self._uow_provider.get_data_plane_uow(
                cmd.tenant_id, shard_id, shard_dsn
            ) as uow:
                source_batch = await uow.normalized_records.list_latest_by_connection_chunk(
                    cmd.tenant_id,
                    connection_id=source_conn_id,
                    canonical_type=entity_domain,
                    after_source_id=after_source_id,
                    limit=page_limit,
                )
                if not source_batch:
                    break

                extracted_keys: list[tuple[NormalizedRecord, str | None]] = [
                    (rec, _extract_natural_key(dict(rec.canonical_data), natural_key_field))
                    for rec in source_batch
                ]
                chunk_natural_keys = tuple({nkey for _, nkey in extracted_keys if nkey is not None})
                dest_by_natural_key = (
                    await uow.normalized_records.find_dest_ids_by_natural_keys(
                        cmd.tenant_id,
                        connection_id=dest_conn_id,
                        canonical_type=entity_domain,
                        natural_key_field=natural_key_field,
                        natural_keys=chunk_natural_keys,
                    )
                    if chunk_natural_keys
                    else {}
                )
                matched_dest_keys.update(dest_by_natural_key.keys())

                existing_entries = await uow.entity_maps.list_by_source_ids(
                    cmd.tenant_id,
                    entity_domain=entity_domain,
                    source_connection_id=source_conn_id,
                    source_entity_ids=tuple(rec.source_id for rec in source_batch),
                )
                existing_by_source_id: dict[str, list[GlobalEntityMap]] = {}
                for entry in existing_entries:
                    existing_by_source_id.setdefault(entry.source_entity_id, []).append(entry)

                for rec, nkey in extracted_keys:
                    scanned_source_count += 1
                    matched_dest_id = dest_by_natural_key.get(nkey) if nkey is not None else None
                    existing = self._select_existing_entry(
                        entries_for_source=existing_by_source_id.get(rec.source_id, []),
                        dest_conn_id=dest_conn_id,
                    )
                    outcome = await self._reconcile_single_record(
                        uow,
                        tenant_id=cmd.tenant_id,
                        entity_domain=entity_domain,
                        source_conn_id=source_conn_id,
                        dest_conn_id=dest_conn_id,
                        trace_id=trace_id,
                        rec=rec,
                        nkey=nkey,
                        matched_dest_id=matched_dest_id,
                        existing=existing,
                    )
                    if outcome is GemMatchStatus.CONFIRMED:
                        already_confirmed_count += 1
                    elif outcome is GemMatchStatus.AUTO_MATCHED:
                        auto_matched_count += 1
                    else:
                        unmatched_count += 1

                await uow.commit()

            after_source_id = source_batch[-1].source_id
            if len(source_batch) < page_limit:
                break
            await asyncio.sleep(_CHUNK_YIELD_SECONDS)

        bound.info(
            "reconcile_entity_crosswalk.completed",
            scanned_source_count=scanned_source_count,
            indexed_dest_count=len(matched_dest_keys),
            auto_matched_count=auto_matched_count,
            unmatched_count=unmatched_count,
            already_confirmed_count=already_confirmed_count,
        )
        return Result.ok(
            ReconcileEntityCrosswalkResultDTO(
                entity_domain=entity_domain,
                source_connection_id=source_conn_id,
                dest_connection_id=dest_conn_id,
                natural_key_field=natural_key_field,
                scanned_source_count=scanned_source_count,
                indexed_dest_count=len(matched_dest_keys),
                auto_matched_count=auto_matched_count,
                unmatched_count=unmatched_count,
                already_confirmed_count=already_confirmed_count,
            )
        )


__all__ = [
    "ConfirmGemMatchCommand",
    "ConfirmGemMatchUseCase",
    "GemEntryDTO",
    "ListGemEntriesQuery",
    "ListGemEntriesUseCase",
    "ReconcileEntityCrosswalkCommand",
    "ReconcileEntityCrosswalkResultDTO",
    "ReconcileEntityCrosswalkUseCase",
]
