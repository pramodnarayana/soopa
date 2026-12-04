"""Inbound port storing validated plain-Python Job Handler registrations."""

from __future__ import annotations

from typing import Protocol

from orchestration.domain.exceptions import DagValidationError, Result, WorkflowError
from orchestration.domain.handler import HandlerSpec


class HandlerRegistryPort(Protocol):
    """Port storing validated Job Handler registrations."""

    def register(self, spec: HandlerSpec) -> Result[HandlerSpec, DagValidationError]: ...

    def get(self, handler_id: str) -> Result[HandlerSpec, WorkflowError]: ...

    def list_handlers(self) -> tuple[HandlerSpec, ...]: ...


__all__ = ["HandlerRegistryPort"]
