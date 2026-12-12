"""Unit tests for Energy and TMS Hub-and-Spoke L4 handler and Blueprint registry assembly."""

from __future__ import annotations

from ip.engine.domain.constants import BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID
from ip.engine.domain.stitch.blueprint import (
    BlueprintTriggerMode,
    BlueprintVisibility,
    ProcessingLane,
)
from ip.solutions.domains.energy.handlers import EnergyEventType, EnergyHandlerId
from ip.solutions.domains.tms.stitches import TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID
from ip.solutions.registry_loader import (
    create_default_workflow_definition_registry,
    create_solution_registries,
)
from orchestration.application.services import InMemoryWorkflowDefinitionRegistry
from orchestration.domain.constants import Priority


def test_energy_domain_registers_handlers_with_blueprint_manifests() -> None:
    """Verify Energy domain registers plain sync handlers and PUBLIC/INTERNAL Blueprint manifests."""
    def_registry = InMemoryWorkflowDefinitionRegistry()
    handler_registry, blueprint_registry = create_solution_registries(
        definition_registry=def_registry
    )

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

    mdm_manifest = blueprint_registry.get_public(EnergyHandlerId.MDM_HES_EXTRACT.value)
    assert mdm_manifest is not None
    assert mdm_manifest.processing_lane is ProcessingLane.GEAR_2_BATCH_COLUMNAR
    assert mdm_manifest.trigger_mode is BlueprintTriggerMode.INBOUND_COMMAND
    route_events = {r.canonical_event_type for r in mdm_manifest.event_routes}
    assert route_events == {
        EnergyEventType.COMMAND_MDM_HES_EXTRACT.value,
        EnergyEventType.INTERVAL_BATCH_PROCESSED.value,
    }
    assert {s.key for s in mdm_manifest.connection_slots} == {
        "mdm",
        "hes_sources",
        "pickup_channels",
    }

    # Internal child handlers are never returned from public catalog
    assert blueprint_registry.get_public(EnergyHandlerId.DISPATCH_HES_SLICE.value) is None
    assert blueprint_registry.get_public(EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value) is None
    assert blueprint_registry.get_public(EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value) is None

    internal_slice = blueprint_registry.get_any(EnergyHandlerId.DISPATCH_HES_SLICE.value)
    assert internal_slice is not None
    assert internal_slice.visibility is BlueprintVisibility.INTERNAL


def test_tms_domain_registers_public_blueprint_manifest() -> None:
    """Verify TMS domain registers handler definition and PUBLIC Blueprint manifest."""
    def_registry = InMemoryWorkflowDefinitionRegistry()
    _, blueprint_registry = create_solution_registries(definition_registry=def_registry)
    tms_def_res = def_registry.get_latest(TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID)
    assert tms_def_res.is_ok
    assert tms_def_res.unwrap().default_priority == Priority.REALTIME
    assert len(tms_def_res.unwrap().nodes) == 1

    manifest = blueprint_registry.get_public(TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID)
    assert manifest is not None
    assert manifest.visibility is BlueprintVisibility.PUBLIC
    assert manifest.slot_by_key("destination") is not None


def test_default_solution_registry_loader_exposes_only_public_blueprints() -> None:
    """Verify solution registry loader registers all handlers and filters INTERNAL out of public catalog."""
    def_registry = create_default_workflow_definition_registry()
    workflow_ids = {d.workflow_id for d in def_registry.list_definitions()}
    assert BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID in workflow_ids
    assert EnergyHandlerId.MDM_HES_EXTRACT.value in workflow_ids
    assert EnergyHandlerId.DISPATCH_HES_SLICE.value in workflow_ids
    assert EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value in workflow_ids
    assert EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value in workflow_ids
    assert EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value in workflow_ids
    assert EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value in workflow_ids
    assert EnergyHandlerId.SYNC_METER_READING_ERP.value in workflow_ids
    assert TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID in workflow_ids

    _, blueprint_registry = create_solution_registries(
        definition_registry=InMemoryWorkflowDefinitionRegistry()
    )
    public_ids = {b.id for b in blueprint_registry.list_public()}
    assert BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID in public_ids
    assert EnergyHandlerId.MDM_HES_EXTRACT.value in public_ids
    assert TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID in public_ids
    assert EnergyHandlerId.DISPATCH_HES_SLICE.value not in public_ids
    assert EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value not in public_ids
    assert EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value not in public_ids
