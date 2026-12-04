"""Pure domain unit tests for HandlerSpec and InMemoryHandlerRegistry."""

from __future__ import annotations

from datetime import timedelta

from seedwork.domain.types import JsonDict

from orchestration.application.services.handler_registry import InMemoryHandlerRegistry
from orchestration.application.services.registries import InMemoryWorkflowDefinitionRegistry
from orchestration.domain.constants import Priority, WorkflowErrorCode
from orchestration.domain.handler import (
    HANDLER_NODE_KEY,
    HandlerCompleted,
    HandlerExecutionScope,
    HandlerOutcome,
    HandlerPriority,
    HandlerSpec,
)


def _sync_echo(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
    _ = scope
    return HandlerCompleted(output=dict(payload))


def test_handler_spec_rejects_empty_id() -> None:
    spec = HandlerSpec(
        id="",
        name="Invalid",
        description="Empty ID",
        fn=_sync_echo,
    )
    assert spec.validate().is_err


def test_handler_spec_rejects_non_positive_timeout() -> None:
    spec = HandlerSpec(
        id="erp.bad_timeout",
        name="Bad Timeout",
        description="Zero timeout",
        fn=_sync_echo,
        timeout=timedelta(seconds=0),
    )
    assert spec.validate().is_err


def test_handler_spec_compiles_single_step_workflow_definition() -> None:
    spec = HandlerSpec(
        id="erp.upsert_vendor",
        name="Upsert Vendor",
        description="Syncs vendor record",
        fn=_sync_echo,
        priority=HandlerPriority.BULK,
        tags=("crosswalk",),
    )
    res = spec.to_workflow_definition()
    assert res.is_ok
    defn = res.unwrap()
    assert defn.workflow_id == "erp.upsert_vendor"
    assert defn.default_priority == Priority.BULK
    assert len(defn.nodes) == 1
    assert defn.nodes[0].node_key == HANDLER_NODE_KEY
    assert spec.tags == ("crosswalk",)


def test_handler_registry_registers_syncs_workflow_definition() -> None:
    def_reg = InMemoryWorkflowDefinitionRegistry()
    reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    spec = HandlerSpec(
        id="erp.upsert_bill",
        name="Upsert Bill",
        description="Syncs bill record",
        fn=_sync_echo,
    )
    assert reg.register(spec).is_ok
    assert reg.get("erp.upsert_bill").is_ok
    assert def_reg.get_latest("erp.upsert_bill").is_ok
    assert [h.id for h in reg.list_handlers()] == ["erp.upsert_bill"]


def test_handler_registry_returns_step_handler_not_found_for_unknown_id() -> None:
    reg = InMemoryHandlerRegistry()
    res = reg.get("missing.handler")
    assert res.is_err
    assert res.unwrap_err().code == WorkflowErrorCode.STEP_HANDLER_NOT_FOUND
