"""Single source of truth Dynamic Watch payload serializers for IP Control Plane aggregates."""

from __future__ import annotations

from seedwork.domain.types import JsonDict, JsonValue

from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.connection_policy import ConnectionPolicy
from ip.engine.domain.mapping.mapping_spec import MappingSpec
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.stitch.stitch import Stitch


def connection_to_config_payload(connection: Connection) -> JsonDict:
    """Explicit non-secret Data Mapper from `Connection` aggregate (never streams secrets)."""
    return {
        "id": connection.id,
        "tenant_id": connection.tenant_id,
        "app_id": connection.app_id,
        "name": connection.name,
        "auth_type": connection.auth_type.value,
        "public_config": dict(connection.public_config),
        "status": connection.status.value,
        "updated_at": connection.updated_at,
    }


def connection_policy_to_config_payload(policy: ConnectionPolicy) -> JsonDict:
    """Explicit Data Mapper from `ConnectionPolicy` aggregate to canonical Dynamic Watch payload."""
    return {
        "id": policy.id,
        "tenant_id": policy.tenant_id,
        "connection_id": policy.connection_id,
        "max_query_window_days": policy.max_query_window_days,
        "max_query_window_hours": policy.max_query_window_hours,
        "min_query_window_minutes": policy.min_query_window_minutes,
        "max_entities_per_call": policy.max_entities_per_call,
        "max_records_per_batch": policy.max_records_per_batch,
        "supports_wildcard_queries": policy.supports_wildcard_queries,
        "max_concurrency": policy.max_concurrency,
        "rate_limit_rpm": policy.rate_limit_rpm,
        "cooldown_seconds_between_calls": policy.cooldown_seconds_between_calls,
        "blackout_cron_schedule": policy.blackout_cron_schedule,
        "blackout_duration_minutes": policy.blackout_duration_minutes,
        "vendor_quirks": dict(policy.vendor_quirks),
        "is_enabled": policy.is_enabled,
    }


def stitch_to_config_payload(stitch: Stitch) -> JsonDict:
    """Explicit deterministic Data Mapper from `Stitch` aggregate to Dynamic Watch payload."""
    sorted_bindings: JsonDict = {
        slot_key: list(conn_ids) for slot_key, conn_ids in sorted(stitch.bindings.items())
    }
    routes_value: list[JsonValue] = [
        {
            "canonical_event_type": route.canonical_event_type,
            "target_handler_id": route.target_handler_id,
            "idempotency_key_field": route.idempotency_key_field,
            "concurrency_key_field": route.concurrency_key_field,
        }
        for route in stitch.event_routes
    ]
    return {
        "id": stitch.id,
        "tenant_id": stitch.tenant_id,
        "blueprint_id": stitch.blueprint_id,
        "blueprint_version": stitch.blueprint_version,
        "canonical_event_type": stitch.canonical_event_type,
        "status": stitch.status.value,
        "name": stitch.name,
        "description": stitch.description,
        "bindings": sorted_bindings,
        "source_connection_entity_id": stitch.source_connection_entity_id,
        "source_canonical_type": stitch.source_canonical_type,
        "mapping_spec_id": stitch.mapping_spec_id,
        "condition": stitch.condition.to_dict() if stitch.condition is not None else None,
        "config": dict(sorted(stitch.config.items())),
        "idempotency_key_field": stitch.idempotency_key_field,
        "concurrency_key_field": stitch.concurrency_key_field,
        "event_routes": routes_value,
    }


def mapping_spec_to_config_payload(spec: MappingSpec) -> JsonDict:
    """Explicit Data Mapper from `MappingSpec` aggregate to canonical Dynamic Watch payload."""
    rules_value: list[JsonValue] = [
        {
            "target_field": r.target_field,
            "rule_type": r.rule_type.value,
            "source_field": r.source_field,
            "constant_value": r.constant_value,
            "gem_entity_domain": r.gem_entity_domain,
        }
        for r in spec.rules
    ]
    return {
        "id": spec.id,
        "tenant_id": spec.tenant_id,
        "name": spec.name,
        "description": spec.description,
        "source_type": spec.source_type,
        "target_connection_id": spec.target_connection_id,
        "target_entity_name": spec.target_entity_name,
        "rules": rules_value,
        "is_active": spec.is_active,
    }


def connection_entity_to_config_payload(entity: ConnectionEntity) -> JsonDict:
    """Explicit Data Mapper from `ConnectionEntity` aggregate to canonical Dynamic Watch payload."""
    pk_values: list[JsonValue] = list(entity.primary_key)
    fields_value: list[JsonValue] = [
        {
            "name": f.name,
            "data_type": f.data_type,
            "nullable": f.nullable,
            "description": f.description,
        }
        for f in entity.fields
    ]
    return {
        "id": entity.id,
        "tenant_id": entity.tenant_id,
        "connection_id": entity.connection_id,
        "stream_name": entity.stream_name,
        "canonical_entity_type": entity.canonical_entity_type,
        "sync_mode": entity.sync_mode.value,
        "primary_key": pk_values,
        "fields": fields_value,
        "cursor_field": entity.cursor_field,
        "is_enabled": entity.is_enabled,
    }


__all__ = [
    "connection_entity_to_config_payload",
    "connection_policy_to_config_payload",
    "connection_to_config_payload",
    "mapping_spec_to_config_payload",
    "stitch_to_config_payload",
]
