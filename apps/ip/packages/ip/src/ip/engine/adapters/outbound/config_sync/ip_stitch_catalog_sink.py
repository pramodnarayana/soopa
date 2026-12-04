"""IP Data Plane ConfigApplySinkPort hydrating StitchCatalogRegistryPort via ReadableConfigSinkPort."""

from __future__ import annotations

import structlog
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.enums import IpConfigEntityType
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.runtime_config_registry_port import (
    IpRuntimeConfigRegistryPort,
    SyncedConnectionMetadataDTO,
    SyncedConnectionPolicyDTO,
)
from ip.engine.ports.outbound.stitch_catalog_registry_port import (
    StitchCatalogRegistryPort,
)
from seedwork.domain.types import JsonDict

from config_sync.domain.dtos import (
    ConfigCursor,
    ConfigDeltaEvent,
    ConfigEntityRecord,
    ConfigSnapshot,
)
from config_sync.domain.enums import ConfigChangeAction
from config_sync.ports.config_apply_sink_port import (
    ConfigApplySinkPort,
    ReadableConfigSinkPort,
)

logger = structlog.get_logger(__name__)


_FAIL_CLOSED_CONDITION = ConditionGroup(any=())


def _parse_condition(
    raw: object,
    *,
    stitch_id: str,
    tenant_id: str,
) -> StitchCondition | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        logger.error(
            "stitch_condition_corrupted_fail_closed",
            tenant_id=tenant_id,
            stitch_id=stitch_id,
            raw_type=type(raw).__name__,
        )
        return _FAIL_CLOSED_CONDITION
    res = ConditionGroup.from_dict(raw)
    if res.is_ok:
        return res.unwrap()
    logger.error(
        "stitch_condition_parse_failed_fail_closed",
        tenant_id=tenant_id,
        stitch_id=stitch_id,
        error=res.unwrap_err().message,
    )
    return _FAIL_CLOSED_CONDITION


def _payload_to_stitch(entity_id: str, tenant_id: str, payload: JsonDict) -> Stitch:
    raw_target_conn = payload.get("target_connection_id")
    raw_mapping_spec = payload.get("mapping_spec_id")
    raw_linked = payload.get("linked_stitch_id")
    raw_active = payload.get("is_active", True)
    resolved_id = str(payload.get("id") or entity_id)
    resolved_tenant = str(payload.get("tenant_id") or tenant_id)
    return Stitch(
        id=resolved_id,
        tenant_id=resolved_tenant,
        canonical_event_type=str(payload.get("canonical_event_type", "")),
        target_workflow_id=str(payload.get("target_workflow_id", "")),
        name=str(payload.get("name", "")),
        description=str(payload.get("description", "")),
        target_connection_id=raw_target_conn if isinstance(raw_target_conn, str) else None,
        mapping_spec_id=raw_mapping_spec if isinstance(raw_mapping_spec, str) else None,
        condition=_parse_condition(
            payload.get("condition"),
            stitch_id=resolved_id,
            tenant_id=resolved_tenant,
        ),
        is_active=bool(raw_active) if isinstance(raw_active, bool) else True,
        idempotency_key_field=str(payload.get("idempotency_key_field", "")),
        concurrency_key_field=str(payload.get("concurrency_key_field", "")),
        linked_stitch_id=raw_linked if isinstance(raw_linked, str) else None,
    )


def _payload_to_connection_metadata(
    entity_id: str,
    tenant_id: str,
    payload: JsonDict,
) -> SyncedConnectionMetadataDTO:
    raw_auth = str(payload.get("auth_type") or AuthType.NO_AUTH.value)
    try:
        auth_type = AuthType(raw_auth)
    except ValueError:
        auth_type = AuthType.NO_AUTH
    raw_status = str(payload.get("status") or ConnectionStatus.ACTIVE.value)
    try:
        status = ConnectionStatus(raw_status)
    except ValueError:
        status = ConnectionStatus.ERROR
    raw_public = payload.get("public_config")
    public_config: JsonDict = dict(raw_public) if isinstance(raw_public, dict) else {}
    return SyncedConnectionMetadataDTO(
        id=str(payload.get("id") or entity_id),
        tenant_id=str(payload.get("tenant_id") or tenant_id),
        app_id=str(payload.get("app_id") or ""),
        name=str(payload.get("name") or ""),
        auth_type=auth_type,
        public_config=public_config,
        status=status,
        updated_at=str(payload.get("updated_at") or ""),
    )


def _as_int(value: object, default: int) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return default
    return default


def _as_float(value: object, default: float) -> float:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _payload_to_connection_policy(
    entity_id: str,
    tenant_id: str,
    payload: JsonDict,
) -> SyncedConnectionPolicyDTO:
    raw_hours = payload.get("max_query_window_hours")
    max_hours = (
        raw_hours if isinstance(raw_hours, int) and not isinstance(raw_hours, bool) else None
    )
    raw_cron = payload.get("blackout_cron_schedule")
    raw_quirks = payload.get("vendor_quirks")
    raw_enabled = payload.get("is_enabled", True)
    raw_wildcard = payload.get("supports_wildcard_queries", False)
    return SyncedConnectionPolicyDTO(
        id=str(payload.get("id") or entity_id),
        tenant_id=str(payload.get("tenant_id") or tenant_id),
        connection_id=str(payload.get("connection_id") or ""),
        max_query_window_days=_as_int(payload.get("max_query_window_days"), 1),
        max_query_window_hours=max_hours,
        min_query_window_minutes=_as_int(payload.get("min_query_window_minutes"), 15),
        max_entities_per_call=_as_int(payload.get("max_entities_per_call"), 100),
        max_records_per_batch=_as_int(payload.get("max_records_per_batch"), 10000),
        supports_wildcard_queries=raw_wildcard if isinstance(raw_wildcard, bool) else False,
        max_concurrency=_as_int(payload.get("max_concurrency"), 2),
        rate_limit_rpm=_as_int(payload.get("rate_limit_rpm"), 60),
        cooldown_seconds_between_calls=_as_float(
            payload.get("cooldown_seconds_between_calls"), 0.0
        ),
        blackout_cron_schedule=raw_cron if isinstance(raw_cron, str) else None,
        blackout_duration_minutes=_as_int(payload.get("blackout_duration_minutes"), 0),
        vendor_quirks=dict(raw_quirks) if isinstance(raw_quirks, dict) else {},
        is_enabled=raw_enabled if isinstance(raw_enabled, bool) else True,
    )


class IpStitchCatalogSink(ConfigApplySinkPort):
    """Applies verified IP Dynamic Watch snapshots & deltas into Stitch & RuntimeConfig registries.

    Strictly enforces tenant isolation (`include_shared=False`) and Zero Adapter-to-Adapter Coupling.
    """

    def __init__(
        self,
        *,
        stitch_catalog: StitchCatalogRegistryPort,
        backing_sink: ReadableConfigSinkPort,
        tenant_id: str,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None = None,
    ) -> None:
        self._stitch_catalog = stitch_catalog
        self._backing_sink = backing_sink
        self._tenant_id = tenant_id
        self._runtime_config_registry = runtime_config_registry
        if not self._backing_sink.current_cursor.is_zero:
            self._rebuild_all_registries()

    def _rebuild_all_registries(self) -> tuple[int, int, int]:
        stitch_records = self._backing_sink.list_by_type(IpConfigEntityType.STITCH.value)
        self._rebuild_stitch_catalog(stitch_records)
        conn_count = 0
        policy_count = 0
        if self._runtime_config_registry is not None:
            conn_records = self._backing_sink.list_by_type(IpConfigEntityType.CONNECTION.value)
            connections = [
                _payload_to_connection_metadata(rec.entity_id, rec.tenant_id, rec.payload)
                for rec in conn_records
                if rec.tenant_id == self._tenant_id
            ]
            self._runtime_config_registry.replace_tenant_connections(
                tenant_id=self._tenant_id,
                connections=connections,
            )
            conn_count = len(connections)

            policy_records = self._backing_sink.list_by_type(
                IpConfigEntityType.CONNECTION_POLICY.value
            )
            policies = [
                _payload_to_connection_policy(rec.entity_id, rec.tenant_id, rec.payload)
                for rec in policy_records
                if rec.tenant_id == self._tenant_id
            ]
            self._runtime_config_registry.replace_tenant_policies(
                tenant_id=self._tenant_id,
                policies=policies,
            )
            policy_count = len(policies)
        return len(stitch_records), conn_count, policy_count

    def _rebuild_stitch_catalog(self, stitch_records: tuple[ConfigEntityRecord, ...]) -> None:
        existing_keys = {
            (s.tenant_id, s.id)
            for s in self._stitch_catalog.list_stitches(tenant_id=self._tenant_id)
            if s.tenant_id == self._tenant_id
        }
        incoming_keys: set[tuple[str, str]] = set()
        for rec in stitch_records:
            if rec.tenant_id != self._tenant_id:
                continue
            stitch = _payload_to_stitch(rec.entity_id, rec.tenant_id, rec.payload)
            self._stitch_catalog.register_stitch(stitch)
            incoming_keys.add((stitch.tenant_id, stitch.id))
        for stale_tenant, stale_id in existing_keys - incoming_keys:
            self._stitch_catalog.unregister_stitch(tenant_id=stale_tenant, stitch_id=stale_id)

    async def get_current_cursor(self, *, app_id: str, tenant_id: str) -> ConfigCursor:
        return await self._backing_sink.get_current_cursor(app_id=app_id, tenant_id=tenant_id)

    async def apply_snapshot(self, snapshot: ConfigSnapshot) -> None:
        prev_cursor = self._backing_sink.current_cursor
        await self._backing_sink.apply_snapshot(snapshot)
        if not snapshot.cursor.is_zero and self._backing_sink.current_cursor <= prev_cursor:
            return
        stitch_count, conn_count, policy_count = self._rebuild_all_registries()
        logger.info(
            "ip_stitch_catalog_snapshot_applied",
            tenant_id=self._tenant_id,
            cursor=self._backing_sink.current_cursor.encode(),
            stitch_count=stitch_count,
            connection_count=conn_count,
            connection_policy_count=policy_count,
        )

    async def apply_delta(self, delta: ConfigDeltaEvent) -> None:
        prev_cursor = self._backing_sink.current_cursor
        await self._backing_sink.apply_delta(delta)
        if self._backing_sink.current_cursor <= prev_cursor:
            return
        if delta.tenant_id != self._tenant_id:
            return
        if delta.entity_type == IpConfigEntityType.STITCH.value:
            if delta.action == ConfigChangeAction.DELETE:
                self._stitch_catalog.unregister_stitch(
                    tenant_id=delta.tenant_id,
                    stitch_id=delta.entity_id,
                )
            else:
                stitch = _payload_to_stitch(delta.entity_id, delta.tenant_id, delta.payload)
                self._stitch_catalog.register_stitch(stitch)
            logger.info(
                "ip_stitch_catalog_delta_applied",
                tenant_id=delta.tenant_id,
                stitch_id=delta.entity_id,
                action=delta.action.value,
                version=delta.version,
            )
            return
        if self._runtime_config_registry is None:
            return
        if delta.entity_type == IpConfigEntityType.CONNECTION.value:
            if delta.action == ConfigChangeAction.DELETE:
                self._runtime_config_registry.remove_connection(
                    tenant_id=delta.tenant_id,
                    connection_id=delta.entity_id,
                )
            else:
                self._runtime_config_registry.upsert_connection(
                    _payload_to_connection_metadata(delta.entity_id, delta.tenant_id, delta.payload)
                )
            logger.info(
                "ip_connection_config_delta_applied",
                tenant_id=delta.tenant_id,
                connection_id=delta.entity_id,
                action=delta.action.value,
                version=delta.version,
            )
        elif delta.entity_type == IpConfigEntityType.CONNECTION_POLICY.value:
            if delta.action == ConfigChangeAction.DELETE:
                self._runtime_config_registry.remove_connection_policy(
                    tenant_id=delta.tenant_id,
                    policy_id=delta.entity_id,
                )
            else:
                self._runtime_config_registry.upsert_connection_policy(
                    _payload_to_connection_policy(delta.entity_id, delta.tenant_id, delta.payload)
                )
            logger.info(
                "ip_connection_policy_delta_applied",
                tenant_id=delta.tenant_id,
                policy_id=delta.entity_id,
                action=delta.action.value,
                version=delta.version,
            )


__all__ = ["IpStitchCatalogSink"]
