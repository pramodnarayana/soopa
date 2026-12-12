"""IP Data Plane ConfigApplySinkPort hydrating StitchCatalogRegistryPort via ReadableConfigSinkPort."""

from __future__ import annotations

import structlog
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.connection.stream_schema import StreamField
from ip.engine.domain.enums import IpConfigEntityType
from ip.engine.domain.mapping.enums import MappingRuleType
from ip.engine.domain.replication.enums import SyncMode
from ip.engine.domain.stitch.blueprint import BlueprintEventRoute
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
from ip.engine.ports.outbound.runtime_config_registry_port import (
    IpRuntimeConfigRegistryPort,
    SyncedConnectionEntityDTO,
    SyncedConnectionMetadataDTO,
    SyncedConnectionPolicyDTO,
    SyncedMappingRuleDTO,
    SyncedMappingSpecDTO,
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


def _parse_bindings(
    raw: object,
    *,
    stitch_id: str,
    tenant_id: str,
) -> tuple[dict[str, tuple[str, ...]], bool]:
    if raw is None:
        return {}, True
    if not isinstance(raw, dict):
        logger.error(
            "stitch_bindings_corrupted_fail_closed",
            tenant_id=tenant_id,
            stitch_id=stitch_id,
            raw_type=type(raw).__name__,
        )
        return {}, False
    parsed: dict[str, tuple[str, ...]] = {}
    for slot_key, raw_ids in raw.items():
        if not isinstance(slot_key, str) or not isinstance(raw_ids, list):
            logger.error(
                "stitch_bindings_slot_corrupted_fail_closed",
                tenant_id=tenant_id,
                stitch_id=stitch_id,
                slot_key=str(slot_key),
            )
            return {}, False
        clean_ids: list[str] = []
        for item in raw_ids:
            if not isinstance(item, str) or not item.strip():
                logger.error(
                    "stitch_bindings_entry_corrupted_fail_closed",
                    tenant_id=tenant_id,
                    stitch_id=stitch_id,
                    slot_key=slot_key,
                )
                return {}, False
            clean_ids.append(item.strip())
        if clean_ids:
            parsed[slot_key.strip()] = tuple(clean_ids)
    return parsed, True


def _parse_event_routes(
    raw: object,
    *,
    stitch_id: str,
    tenant_id: str,
) -> tuple[BlueprintEventRoute, ...]:
    if not isinstance(raw, list):
        return ()
    routes: list[BlueprintEventRoute] = []
    for item in raw:
        if not isinstance(item, dict):
            logger.error(
                "stitch_event_route_corrupted",
                tenant_id=tenant_id,
                stitch_id=stitch_id,
            )
            continue
        ev = item.get("canonical_event_type")
        handler = item.get("target_handler_id")
        if isinstance(ev, str) and ev.strip() and isinstance(handler, str) and handler.strip():
            idem = item.get("idempotency_key_field")
            conc = item.get("concurrency_key_field")
            routes.append(
                BlueprintEventRoute(
                    canonical_event_type=ev.strip(),
                    target_handler_id=handler.strip(),
                    idempotency_key_field=idem.strip() if isinstance(idem, str) else "",
                    concurrency_key_field=conc.strip() if isinstance(conc, str) else "",
                )
            )
    return tuple(routes)


def _payload_to_stitch(entity_id: str, tenant_id: str, payload: JsonDict) -> Stitch:
    raw_mapping_spec = payload.get("mapping_spec_id")
    raw_source_entity = payload.get("source_connection_entity_id")
    raw_source_ct = payload.get("source_canonical_type")
    raw_config = payload.get("config")
    # Envelope identity is authoritative; inner payload must never override tenant or entity scope.
    resolved_id = entity_id
    resolved_tenant = tenant_id
    parsed_bindings, bindings_ok = _parse_bindings(
        payload.get("bindings"),
        stitch_id=resolved_id,
        tenant_id=resolved_tenant,
    )
    raw_status = payload.get("status")
    try:
        parsed_status = (
            StitchStatus(raw_status) if isinstance(raw_status, str) else StitchStatus.PAUSED
        )
    except ValueError:
        logger.error(
            "stitch_status_corrupted_fail_closed",
            tenant_id=resolved_tenant,
            stitch_id=resolved_id,
            raw_status=str(raw_status),
        )
        parsed_status = StitchStatus.PAUSED
    if not bindings_ok:
        parsed_status = StitchStatus.PAUSED

    raw_version = payload.get("blueprint_version", 1)
    blueprint_version = (
        raw_version if isinstance(raw_version, int) and not isinstance(raw_version, bool) else 1
    )
    return Stitch(
        id=resolved_id,
        tenant_id=resolved_tenant,
        blueprint_id=str(payload.get("blueprint_id", "")),
        blueprint_version=blueprint_version,
        canonical_event_type=str(payload.get("canonical_event_type", "")),
        status=parsed_status,
        name=str(payload.get("name", "")),
        description=str(payload.get("description", "")),
        bindings=parsed_bindings,
        source_connection_entity_id=(
            raw_source_entity if isinstance(raw_source_entity, str) else None
        ),
        source_canonical_type=raw_source_ct if isinstance(raw_source_ct, str) else None,
        mapping_spec_id=raw_mapping_spec if isinstance(raw_mapping_spec, str) else None,
        condition=_parse_condition(
            payload.get("condition"),
            stitch_id=resolved_id,
            tenant_id=resolved_tenant,
        ),
        config=dict(raw_config) if isinstance(raw_config, dict) else {},
        idempotency_key_field=str(payload.get("idempotency_key_field", "")),
        concurrency_key_field=str(payload.get("concurrency_key_field", "")),
        event_routes=_parse_event_routes(
            payload.get("event_routes"),
            stitch_id=resolved_id,
            tenant_id=resolved_tenant,
        ),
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
        id=entity_id,
        tenant_id=tenant_id,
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
        id=entity_id,
        tenant_id=tenant_id,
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


def _payload_to_mapping_spec(
    entity_id: str,
    tenant_id: str,
    payload: JsonDict,
) -> SyncedMappingSpecDTO:
    raw_rules = payload.get("rules")
    parsed_rules: list[SyncedMappingRuleDTO] = []
    if isinstance(raw_rules, list):
        for item in raw_rules:
            if not isinstance(item, dict):
                continue
            raw_type = str(item.get("rule_type") or MappingRuleType.DIRECT.value).strip().upper()
            try:
                rule_type = MappingRuleType(raw_type)
            except ValueError:
                logger.error(
                    "ip_config_sync_invalid_mapping_rule_type_skipped",
                    tenant_id=tenant_id,
                    mapping_spec_id=entity_id,
                    target_field=item.get("target_field"),
                    raw_rule_type=raw_type,
                )
                continue
            raw_source = item.get("source_field")
            raw_gem_domain = item.get("gem_entity_domain")
            parsed_rules.append(
                SyncedMappingRuleDTO(
                    target_field=str(item.get("target_field") or ""),
                    rule_type=rule_type,
                    source_field=str(raw_source) if isinstance(raw_source, str) else None,
                    constant_value=item.get("constant_value"),
                    gem_entity_domain=(
                        str(raw_gem_domain) if isinstance(raw_gem_domain, str) else None
                    ),
                )
            )
    raw_active = payload.get("is_active", True)
    return SyncedMappingSpecDTO(
        id=entity_id,
        tenant_id=tenant_id,
        name=str(payload.get("name") or ""),
        description=str(payload.get("description") or ""),
        source_type=str(payload.get("source_type") or ""),
        target_connection_id=str(payload.get("target_connection_id") or ""),
        target_entity_name=str(payload.get("target_entity_name") or ""),
        rules=tuple(parsed_rules),
        is_active=raw_active if isinstance(raw_active, bool) else True,
    )


def _payload_to_connection_entity(
    entity_id: str,
    tenant_id: str,
    payload: JsonDict,
) -> SyncedConnectionEntityDTO:
    raw_sync_mode = str(payload.get("sync_mode") or SyncMode.INCREMENTAL.value)
    try:
        sync_mode = SyncMode(raw_sync_mode)
    except ValueError:
        sync_mode = SyncMode.INCREMENTAL
    raw_pk = payload.get("primary_key")
    pk_tuple = (
        tuple(str(item) for item in raw_pk if isinstance(item, str) and item.strip())
        if isinstance(raw_pk, list)
        else ()
    )
    raw_fields = payload.get("fields")
    fields_list: list[StreamField] = []
    if isinstance(raw_fields, list):
        for item in raw_fields:
            if not isinstance(item, dict):
                continue
            f_name = item.get("name")
            if not isinstance(f_name, str) or not f_name:
                continue
            f_type = item.get("data_type")
            f_nullable = item.get("nullable")
            f_desc = item.get("description")
            fields_list.append(
                StreamField(
                    name=f_name,
                    data_type=f_type if isinstance(f_type, str) else "string",
                    nullable=f_nullable if isinstance(f_nullable, bool) else True,
                    description=f_desc if isinstance(f_desc, str) else None,
                )
            )
    raw_canonical_type = payload.get("canonical_entity_type")
    canonical_entity_type = (
        raw_canonical_type.strip()
        if isinstance(raw_canonical_type, str) and raw_canonical_type.strip()
        else None
    )
    raw_cursor = payload.get("cursor_field")
    cursor_field = (
        raw_cursor.strip() if isinstance(raw_cursor, str) and raw_cursor.strip() else None
    )
    raw_enabled = payload.get("is_enabled", True)
    return SyncedConnectionEntityDTO(
        id=entity_id,
        tenant_id=tenant_id,
        connection_id=str(payload.get("connection_id", "")),
        stream_name=str(payload.get("stream_name", "")),
        canonical_entity_type=canonical_entity_type,
        sync_mode=sync_mode,
        primary_key=pk_tuple,
        fields=tuple(fields_list),
        cursor_field=cursor_field,
        is_enabled=bool(raw_enabled) if isinstance(raw_enabled, bool) else True,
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

    def _rebuild_all_registries(self) -> tuple[int, int, int, int, int]:
        stitch_records = self._backing_sink.list_by_type(IpConfigEntityType.STITCH.value)
        self._rebuild_stitch_catalog(stitch_records)
        conn_count = 0
        entity_count = 0
        policy_count = 0
        mapping_spec_count = 0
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

            entity_records = self._backing_sink.list_by_type(
                IpConfigEntityType.CONNECTION_ENTITY.value
            )
            entities = [
                _payload_to_connection_entity(rec.entity_id, rec.tenant_id, rec.payload)
                for rec in entity_records
                if rec.tenant_id == self._tenant_id
            ]
            self._runtime_config_registry.replace_tenant_connection_entities(
                tenant_id=self._tenant_id,
                entities=entities,
            )
            entity_count = len(entities)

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

            mapping_records = self._backing_sink.list_by_type(IpConfigEntityType.MAPPING_SPEC.value)
            mapping_specs = [
                _payload_to_mapping_spec(rec.entity_id, rec.tenant_id, rec.payload)
                for rec in mapping_records
                if rec.tenant_id == self._tenant_id
            ]
            self._runtime_config_registry.replace_tenant_mapping_specs(
                tenant_id=self._tenant_id,
                specs=mapping_specs,
            )
            mapping_spec_count = len(mapping_specs)
        return len(stitch_records), conn_count, entity_count, policy_count, mapping_spec_count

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
        stitch_count, conn_count, entity_count, policy_count, mapping_spec_count = (
            self._rebuild_all_registries()
        )
        logger.info(
            "ip_stitch_catalog_snapshot_applied",
            tenant_id=self._tenant_id,
            cursor=self._backing_sink.current_cursor.encode(),
            stitch_count=stitch_count,
            connection_count=conn_count,
            connection_entity_count=entity_count,
            connection_policy_count=policy_count,
            mapping_spec_count=mapping_spec_count,
        )

    def _apply_entity_or_policy_delta(
        self,
        registry: IpRuntimeConfigRegistryPort,
        delta: ConfigDeltaEvent,
    ) -> bool:
        if delta.entity_type == IpConfigEntityType.CONNECTION_ENTITY.value:
            if delta.action == ConfigChangeAction.DELETE:
                registry.remove_connection_entity(
                    tenant_id=delta.tenant_id, entity_id=delta.entity_id
                )
            else:
                registry.upsert_connection_entity(
                    _payload_to_connection_entity(delta.entity_id, delta.tenant_id, delta.payload)
                )
            logger.info(
                "ip_connection_entity_delta_applied",
                tenant_id=delta.tenant_id,
                entity_id=delta.entity_id,
                action=delta.action.value,
                version=delta.version,
            )
            return True
        if delta.entity_type == IpConfigEntityType.CONNECTION_POLICY.value:
            if delta.action == ConfigChangeAction.DELETE:
                registry.remove_connection_policy(
                    tenant_id=delta.tenant_id, policy_id=delta.entity_id
                )
            else:
                registry.upsert_connection_policy(
                    _payload_to_connection_policy(delta.entity_id, delta.tenant_id, delta.payload)
                )
            logger.info(
                "ip_connection_policy_delta_applied",
                tenant_id=delta.tenant_id,
                policy_id=delta.entity_id,
                action=delta.action.value,
                version=delta.version,
            )
            return True
        return False

    def _apply_runtime_config_delta(self, delta: ConfigDeltaEvent) -> None:
        registry = self._runtime_config_registry
        if registry is None:
            return
        if delta.entity_type == IpConfigEntityType.CONNECTION.value:
            if delta.action == ConfigChangeAction.DELETE:
                registry.remove_connection(tenant_id=delta.tenant_id, connection_id=delta.entity_id)
            else:
                registry.upsert_connection(
                    _payload_to_connection_metadata(delta.entity_id, delta.tenant_id, delta.payload)
                )
            logger.info(
                "ip_connection_config_delta_applied",
                tenant_id=delta.tenant_id,
                connection_id=delta.entity_id,
                action=delta.action.value,
                version=delta.version,
            )
            return
        if self._apply_entity_or_policy_delta(registry, delta):
            return
        if delta.entity_type == IpConfigEntityType.MAPPING_SPEC.value:
            if delta.action == ConfigChangeAction.DELETE:
                registry.remove_mapping_spec(
                    tenant_id=delta.tenant_id, mapping_spec_id=delta.entity_id
                )
            else:
                registry.upsert_mapping_spec(
                    _payload_to_mapping_spec(delta.entity_id, delta.tenant_id, delta.payload)
                )
            logger.info(
                "ip_mapping_spec_delta_applied",
                tenant_id=delta.tenant_id,
                mapping_spec_id=delta.entity_id,
                action=delta.action.value,
                version=delta.version,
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
        self._apply_runtime_config_delta(delta)


__all__ = ["IpStitchCatalogSink"]
