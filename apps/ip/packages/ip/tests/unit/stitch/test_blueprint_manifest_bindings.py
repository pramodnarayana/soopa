"""Pure unit tests for BlueprintManifest, Stitch multi-bindings, StitchBindingsView, and Tier-B routing."""

from __future__ import annotations

import pytest
from ip.engine.adapters.outbound.stitches.delivery_support import (
    SharedRequestSequence,
    enforce_authorized_connection_binding,
    next_scoped_idempotency_key,
)
from ip.engine.domain.exceptions import IpErrorCode
from ip.engine.domain.normalization.dtos import ReplicaSnapshot, TransformationContext
from ip.engine.domain.normalization.registries import GenericSchemaNormalizer
from ip.engine.domain.stitch.blueprint import (
    BlueprintConfigFieldSpec,
    BlueprintEventRoute,
    BlueprintManifest,
    BlueprintTriggerMode,
    BlueprintVisibility,
    ConfigFieldType,
)
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
from ip.engine.ports.outbound.handler_ports import BoundConnection, StitchBindingsView
from orchestration.domain.handler import HandlerExecutionScope


def test_blueprint_manifest_validates_typed_config_with_defaults() -> None:
    manifest = BlueprintManifest(
        id="test.sample_bp",
        name="Sample Blueprint",
        description="Tests config validation",
        visibility=BlueprintVisibility.PUBLIC,
        trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
        event_routes=(
            BlueprintEventRoute(
                canonical_event_type="canonical.item",
                target_handler_id="test.sample_bp",
            ),
        ),
        config_fields=(
            BlueprintConfigFieldSpec(
                key="mode",
                label="Mode",
                field_type=ConfigFieldType.SELECT,
                enum_values=("UPSERT", "CREATE"),
                default="UPSERT",
            ),
            BlueprintConfigFieldSpec(
                key="max_days",
                label="Max Days",
                field_type=ConfigFieldType.INTEGER,
                min_value=1,
                max_value=30,
                default=7,
            ),
            BlueprintConfigFieldSpec(
                key="enabled_flag",
                label="Enabled",
                field_type=ConfigFieldType.BOOLEAN,
                default=True,
            ),
        ),
    )

    ok_res = manifest.validate_config({"max_days": 14})
    assert ok_res.is_ok
    assert ok_res.unwrap() == {"mode": "UPSERT", "max_days": 14, "enabled_flag": True}

    bad_range = manifest.validate_config({"max_days": 99})
    assert bad_range.is_err
    assert bad_range.unwrap_err().code == IpErrorCode.INVALID_STITCH_CONFIG

    bad_unknown = manifest.validate_config({"unexpected_field": "x"})
    assert bad_unknown.is_err
    assert bad_unknown.unwrap_err().code == IpErrorCode.INVALID_STITCH_CONFIG


def test_stitch_normalizes_multi_slot_bindings() -> None:
    stitch = Stitch(
        id="ip_stch_multi",
        tenant_id="ten_01",
        blueprint_id="platform.multi_source_extract",
        canonical_event_type="command.hub.batch_extract",
        status=StitchStatus.ACTIVE,
        bindings={
            "primary_hub": ("conn_hub",),
            "data_sources": ("conn_src_a", "conn_src_b", "conn_src_a"),
        },
        event_routes=(
            BlueprintEventRoute(
                canonical_event_type="command.hub.batch_extract",
                target_handler_id="platform.multi_source_extract",
                idempotency_key_field="correlation_id",
            ),
            BlueprintEventRoute(
                canonical_event_type="ip.interval_batch.processed",
                target_handler_id="platform.deliver_batch_to_hub",
                idempotency_key_field="batch_id",
            ),
        ),
    )
    assert stitch.bindings == {
        "data_sources": ("conn_src_a", "conn_src_b"),
        "primary_hub": ("conn_hub",),
    }
    assert stitch.all_bound_connection_ids() == frozenset({"conn_hub", "conn_src_a", "conn_src_b"})
    assert stitch.slot_keys_for_connection("conn_src_b") == ("data_sources",)
    batch_route = stitch.route_for_event("ip.interval_batch.processed")
    assert batch_route is not None
    assert batch_route.target_handler_id == "platform.deliver_batch_to_hub"


def test_stitch_bindings_view_round_trips_context_metadata() -> None:
    view = StitchBindingsView(
        stitch_id="ip_stch_01",
        blueprint_id="platform.multi_source_extract",
        bindings={
            "primary_hub": (BoundConnection(connection_id="conn_hub", app_id="kafka"),),
            "data_sources": (
                BoundConnection(connection_id="conn_alpha", app_id="source_alpha"),
                BoundConnection(connection_id="conn_beta", app_id="source_beta"),
            ),
        },
        config={"delivery_topic": "hub.custom"},
        mapping_spec_id=None,
    )
    metadata = view.to_context_metadata()
    restored = StitchBindingsView.from_context_metadata(metadata)
    assert restored.stitch_id == "ip_stch_01"
    assert restored.connection_id("primary_hub") == "conn_hub"
    assert restored.connection_ids("data_sources") == ("conn_alpha", "conn_beta")
    assert restored.config == {"delivery_topic": "hub.custom"}


def test_enforce_authorized_connection_binding_blocks_unbound_target() -> None:
    view = StitchBindingsView(
        stitch_id="ip_stch_01",
        blueprint_id="platform.entity_destination_sync",
        bindings={
            "destination": (BoundConnection(connection_id="conn_allowed", app_id="http"),),
        },
    )
    scope = HandlerExecutionScope(
        tenant_id="ten_01",
        run_id="run_01",
        step_run_id="step_01",
        handler_id="platform.entity_destination_sync",
        trace_id="trc_01",
        context_metadata=view.to_context_metadata(),
    )
    enforce_authorized_connection_binding(scope=scope, target_connection_id="conn_allowed")
    with pytest.raises(ValueError, match="not bound"):
        enforce_authorized_connection_binding(scope=scope, target_connection_id="conn_rogue")

    seq = SharedRequestSequence()
    k1 = next_scoped_idempotency_key(scope, seq.next_seq(), connection_id="conn_a")
    k2 = next_scoped_idempotency_key(scope, seq.next_seq(), connection_id="conn_b")
    assert k1 != k2
    assert "conn_a:1" in k1
    assert "conn_b:2" in k2


def test_generic_schema_normalizer_emits_tier_b_entity_event_type() -> None:
    normalizer = GenericSchemaNormalizer(canonical_type="")
    snapshot = ReplicaSnapshot(
        id="rep_01",
        connection_id="conn_01",
        stream="custom_widgets",
        record_key="W-100",
        version=1,
        data={"sku": "W-100"},
    )
    context = TransformationContext(
        connection_id="conn_01",
        stream="custom_widgets",
        tenant_id="ten_01",
        trace_id="trc_01",
        connection_entity_id="ip_cent_xyz",
    )
    result = normalizer.normalize(snapshot, context)
    assert len(result.drafts) == 1
    assert result.drafts[0].canonical_type == "entity:ip_cent_xyz"
