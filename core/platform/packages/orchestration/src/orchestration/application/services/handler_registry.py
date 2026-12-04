"""Composition-Root HandlerRegistry mapping string handler IDs to plain Python callables."""

from __future__ import annotations

from orchestration.domain.constants import WorkflowErrorCode
from orchestration.domain.exceptions import DagValidationError, Result, WorkflowError
from orchestration.domain.handler import HandlerSpec
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort


class InMemoryHandlerRegistry(HandlerRegistryPort):
    """Immutable-after-startup HandlerRegistry synchronized with WorkflowDefinitionRegistryPort."""

    def __init__(
        self,
        *,
        definition_registry: WorkflowDefinitionRegistryPort | None = None,
    ) -> None:
        self._handlers: dict[str, HandlerSpec] = {}
        self._definition_registry = definition_registry

    def register(self, spec: HandlerSpec) -> Result[HandlerSpec, DagValidationError]:
        val_res = spec.validate()
        if val_res.is_err:
            return val_res

        if self._definition_registry is not None:
            defn_res = spec.to_workflow_definition()
            if defn_res.is_err:
                return Result.err(defn_res.unwrap_err())
            reg_res = self._definition_registry.register(defn_res.unwrap())
            if reg_res.is_err:
                return Result.err(reg_res.unwrap_err())

        self._handlers[spec.id] = spec
        return Result.ok(spec)

    def get(self, handler_id: str) -> Result[HandlerSpec, WorkflowError]:
        spec = self._handlers.get(handler_id)
        if spec is None:
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.STEP_HANDLER_NOT_FOUND,
                    message=f"Job handler '{handler_id}' is not registered.",
                )
            )
        return Result.ok(spec)

    def list_handlers(self) -> tuple[HandlerSpec, ...]:
        return tuple(self._handlers[key] for key in sorted(self._handlers.keys()))


__all__ = [
    "HandlerRegistryPort",
    "InMemoryHandlerRegistry",
]
