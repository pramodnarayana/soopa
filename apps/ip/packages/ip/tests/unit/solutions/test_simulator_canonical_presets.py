"""Pure zero-mock unit tests for SolutionSimulatorApiProvider canonical entity presets."""

from __future__ import annotations

from ip.engine.domain.normalization.dtos import ReplicaSnapshot, TransformationContext
from ip.engine.domain.normalization.registries import GENERIC_SCHEMA_NORMALIZER_ID
from ip.solutions.bootstrap import (
    SolutionSimulatorApiProvider,
    create_solution_canonical_reader_registry,
    create_solution_canonical_writer_registry,
)
from ip.solutions.transformers.registry_loader import create_default_normalizer_registry


def test_solution_simulator_presets_cover_all_domain_tables() -> None:
    provider = SolutionSimulatorApiProvider()
    presets = provider.list_canonical_presets()

    table_names = {preset.table_name for preset in presets}
    assert "mdm_meter_readings" in table_names
    assert "mdm_service_points" in table_names
    assert "mdm_billing_readings" in table_names
    assert "tms_loads" in table_names
    assert "tms_carriers" in table_names


def test_solution_simulator_presets_contain_primary_key_in_sample_payload() -> None:
    provider = SolutionSimulatorApiProvider()
    for preset in provider.list_canonical_presets():
        assert preset.stream_name
        assert preset.primary_key
        assert preset.primary_key in preset.sample_payload
        if preset.cursor_field is not None:
            assert preset.cursor_field in preset.sample_payload


def test_solution_simulator_presets_normalize_cleanly_with_zero_rejections() -> None:
    provider = SolutionSimulatorApiProvider()
    normalizer_registry = create_default_normalizer_registry()

    for preset in provider.list_canonical_presets():
        normalizer = normalizer_registry.resolve_for_stream(
            app_id="universal_simulator",
            stream_name=preset.stream_name,
        )
        assert normalizer.normalizer_id != GENERIC_SCHEMA_NORMALIZER_ID, (
            f"No domain normalizer registered for universal_simulator/{preset.stream_name}"
        )
        record_key = str(preset.sample_payload[preset.primary_key])
        snapshot = ReplicaSnapshot(
            id="rep_preset_test",
            connection_id="conn_preset_test",
            stream=preset.stream_name,
            record_key=record_key,
            version=1,
            data=dict(preset.sample_payload),
            is_deleted=False,
        )
        context = TransformationContext(
            tenant_id="ten_preset_test",
            connection_id="conn_preset_test",
            stream=preset.stream_name,
            trace_id="ip_trc_preset_test",
        )
        result = normalizer.normalize(snapshot, context)
        assert result.rejections == (), (
            f"Preset {preset.canonical_type} rejected: {result.rejections}"
        )
        assert len(result.drafts) >= 1
        assert result.drafts[0].canonical_type == preset.canonical_type


def test_solution_simulator_presets_register_canonical_writers() -> None:
    provider = SolutionSimulatorApiProvider()
    writer_registry = create_solution_canonical_writer_registry()
    reader_registry = create_solution_canonical_reader_registry()

    for preset in provider.list_canonical_presets():
        assert writer_registry.get(preset.canonical_type) is not None, (
            f"Missing CanonicalWriterPort for preset {preset.canonical_type}"
        )
        assert reader_registry.get(preset.canonical_type) is not None, (
            f"Missing CanonicalReaderPort for preset {preset.canonical_type}"
        )
