"""Tenant-scoped GlobalEntityMap (GEM) client adapter for Stitch handlers."""

from __future__ import annotations

from ip.engine.adapters.outbound.stitches.sync_port_bridge import AsyncGemClientPort
from ip.engine.application.use_cases.stitch.gem_dependency_coordinator import (
    format_gem_lock_key,
    promote_or_create_gem_link,
)
from ip.engine.domain.normalization.enums import GemMatchStatus
from ip.engine.ports.outbound.handler_ports import (
    HandlerPortErrorCode,
    RetryablePortError,
    StitchBindingsView,
    resolve_gem_source_connection_id,
)
from ip.engine.ports.outbound.uow import IpDataPlaneUnitOfWorkProviderPort
from orchestration.domain.handler import HandlerExecutionScope
from seedwork.domain.types import JsonDict


class EntityMapGemClientAdapter(AsyncGemClientPort):
    """Advisory-locked GEM crosswalk reader and linker scoped to the tenant and target connection."""

    def __init__(
        self,
        *,
        scope: HandlerExecutionScope,
        payload: JsonDict,
        dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._scope = scope
        self._payload = payload
        self._dp_uow_provider = dp_uow_provider

    async def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
    ) -> str | None:
        resolved_source = resolve_gem_source_connection_id(source_connection_id, self._payload)
        if not resolved_source:
            raise ValueError(
                f"GemClient.get_id('{entity}', '{source_id}') requires a non-empty source_connection_id."
            )
        bindings = StitchBindingsView.from_context_metadata(self._scope.context_metadata)
        dest_conn = (
            dest_connection_id
            or self._scope.resource_scope_id
            or bindings.connection_id("destination")
            or ""
        ).strip() or None
        shard_res = await self._dp_uow_provider.resolve_shard_info(self._scope.tenant_id)
        if shard_res.is_err:
            raise RetryablePortError(
                f"Shard resolution failed for GEM lookup: {shard_res.unwrap_err().message}",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            )
        shard_id, shard_dsn = shard_res.unwrap()
        async with self._dp_uow_provider.get_data_plane_uow(
            self._scope.tenant_id, shard_id, shard_dsn
        ) as uow:
            if dest_conn is not None:
                entry = await uow.entity_maps.get_by_source_and_dest(
                    tenant_id=self._scope.tenant_id,
                    entity_domain=entity,
                    source_connection_id=resolved_source,
                    source_entity_id=source_id,
                    dest_connection_id=dest_conn,
                )
            else:
                entry = await uow.entity_maps.get_by_source(
                    tenant_id=self._scope.tenant_id,
                    entity_domain=entity,
                    source_connection_id=resolved_source,
                    source_entity_id=source_id,
                )
            if (
                entry is None
                or entry.match_status is GemMatchStatus.UNMATCHED
                or entry.dest_entity_id is None
            ):
                return None
            return entry.dest_entity_id.strip() or None

    async def link(
        self,
        entity: str,
        source_id: str,
        dest_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
        natural_key: str | None = None,
        canonical_id: str | None = None,
    ) -> str:
        cleaned_entity = entity.strip()
        cleaned_source_id = source_id.strip()
        cleaned_dest_id = dest_id.strip()
        if not cleaned_entity or not cleaned_source_id or not cleaned_dest_id:
            raise ValueError("GemClient.link requires non-empty entity, source_id, and dest_id.")
        resolved_source = resolve_gem_source_connection_id(source_connection_id, self._payload)
        if not resolved_source:
            raise ValueError(
                f"GemClient.link('{cleaned_entity}', '{cleaned_source_id}') "
                "requires a non-empty source_connection_id."
            )
        bindings = StitchBindingsView.from_context_metadata(self._scope.context_metadata)
        resolved_dest = (
            dest_connection_id
            or self._scope.resource_scope_id
            or bindings.connection_id("destination")
            or ""
        ).strip()
        if not resolved_dest:
            raise ValueError(
                f"GemClient.link('{cleaned_entity}', '{cleaned_source_id}') "
                "requires a non-empty dest_connection_id."
            )
        shard_res = await self._dp_uow_provider.resolve_shard_info(self._scope.tenant_id)
        if shard_res.is_err:
            raise RetryablePortError(
                f"Shard resolution failed for GEM link: {shard_res.unwrap_err().message}",
                error_code=HandlerPortErrorCode.CONNECTION_ERROR,
            )
        shard_id, shard_dsn = shard_res.unwrap()
        lock_key = format_gem_lock_key(
            self._scope.tenant_id,
            cleaned_entity,
            resolved_source,
            cleaned_source_id,
            resolved_dest,
        )
        async with self._dp_uow_provider.get_data_plane_uow(
            self._scope.tenant_id, shard_id, shard_dsn
        ) as uow:
            await uow.acquire_advisory_xact_lock(lock_key)
            entry = await promote_or_create_gem_link(
                uow.entity_maps,
                tenant_id=self._scope.tenant_id,
                entity_domain=cleaned_entity,
                source_connection_id=resolved_source,
                source_entity_id=cleaned_source_id,
                dest_connection_id=resolved_dest,
                dest_entity_id=cleaned_dest_id,
                trace_id=self._scope.trace_id,
                correlation_id=self._scope.correlation_id,
                natural_key=natural_key,
                canonical_id=canonical_id,
            )
            await uow.entity_maps.save(entry)
            await uow.commit()
            return entry.id


__all__ = ["EntityMapGemClientAdapter"]
