"""Unit tests for Energy and TMS Hub-and-Spoke L4 handler and Stitch registry assembly."""

from __future__ import annotations

from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.domain.stitch.stitch import Stitch
from ip.solutions.domains.energy.canonical import EnergyEntityType
from ip.solutions.domains.energy.handlers import (
    EnergyEventType,
    EnergyHandlerId,
    build_energy_stitches,
)
from ip.solutions.domains.tms.canonical import TmsEntityType
from ip.solutions.domains.tms.stitches import (
    TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
    build_load_tender_erp_sync_stitch,
    build_tms_stitches,
)
from ip.solutions.registry_loader import (
    build_default_stitches,
    create_default_workflow_definition_registry,
    create_solution_handler_registry,
    register_default_stitches,
)
from orchestration.application.services import InMemoryWorkflowDefinitionRegistry
from orchestration.domain.constants import Priority


def test_energy_domain_registers_handlers_with_stitches() -> None:
    """Verify Energy domain registers plain sync handlers and declarative Hub-and-Spoke Stitches."""
    def_registry = InMemoryWorkflowDefinitionRegistry()
    handler_registry = create_solution_handler_registry(definition_registry=def_registry)

    for handler_id in EnergyHandlerId:
        spec_res = handler_registry.get(handler_id.value)
        assert spec_res.is_ok
        defn_res = def_registry.get_latest(handler_id.value)
        assert defn_res.is_ok
        assert len(defn_res.unwrap().nodes) == 1

    outage_def = def_registry.get_latest(EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value).unwrap()
    assert outage_def.default_priority == Priority.REALTIME

    extract_def = def_registry.get_latest(EnergyHandlerId.MDM_HES_EXTRACT.value).unwrap()
    assert extract_def.default_priority == Priority.BULK

    energy_stitches = build_energy_stitches()
    assert len(energy_stitches) == 5
    by_id = {s.id: s for s in energy_stitches}

    extract_stitch = by_id["ip_stch_energy_mdm_hes_extract"]
    assert extract_stitch.canonical_event_type == EnergyEventType.COMMAND_MDM_HES_EXTRACT.value
    assert extract_stitch.target_workflow_id == EnergyHandlerId.MDM_HES_EXTRACT.value

    kafka_stitch = by_id["ip_stch_energy_intervals_to_kafka"]
    assert kafka_stitch.canonical_event_type == EnergyEventType.INTERVALS_NORMALIZED.value
    assert kafka_stitch.target_workflow_id == EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value
    assert kafka_stitch.matches_payload({"valid_count": 10}) is True
    assert kafka_stitch.matches_payload({"valid_count": 0}) is False

    reading_stitch = by_id["ip_stch_energy_reading_erp_sync"]
    assert isinstance(reading_stitch, Stitch)
    assert reading_stitch.target_workflow_id == EnergyHandlerId.SYNC_METER_READING_ERP.value
    assert reading_stitch.canonical_event_type == EnergyEntityType.MDM_METER_READING.value
    assert reading_stitch.is_active is False

    for stitch in energy_stitches:
        assert stitch.id.startswith("ip_stch_")
        assert handler_registry.get(stitch.target_workflow_id).is_ok


def test_tms_domain_registers_handler_with_stitch_instance() -> None:
    """Verify TMS domain registers handler definition and trigger stitch."""
    def_registry = create_default_workflow_definition_registry()
    tms_def_res = def_registry.get_latest(TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID)
    assert tms_def_res.is_ok
    assert tms_def_res.unwrap().default_priority == Priority.REALTIME
    assert len(tms_def_res.unwrap().nodes) == 1

    tms_stitch = build_load_tender_erp_sync_stitch()
    assert isinstance(tms_stitch, Stitch)
    assert tms_stitch.target_workflow_id == TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID
    assert tms_stitch.canonical_event_type == TmsEntityType.TMS_LOAD.value
    assert len(build_tms_stitches()) == 1


def test_default_solution_registry_loader_registers_all_handlers() -> None:
    """Verify solution registry loader registers all vertical handlers and platform stitches."""
    def_registry = create_default_workflow_definition_registry()
    all_defs = def_registry.list_definitions()
    workflow_ids = {d.workflow_id for d in all_defs}
    assert EnergyHandlerId.MDM_HES_EXTRACT.value in workflow_ids
    assert EnergyHandlerId.DISPATCH_HES_SLICE.value in workflow_ids
    assert EnergyHandlerId.PUBLISH_INTERVALS_KAFKA.value in workflow_ids
    assert EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value in workflow_ids
    assert EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value in workflow_ids
    assert EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value in workflow_ids
    assert EnergyHandlerId.SYNC_METER_READING_ERP.value in workflow_ids
    assert TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID in workflow_ids

    catalog = InMemoryStitchCatalogRegistry()
    register_default_stitches(catalog)
    default_stitches = build_default_stitches()
    assert len(default_stitches) == 8
    assert all(stitch.id.startswith("ip_stch_") for stitch in default_stitches)
