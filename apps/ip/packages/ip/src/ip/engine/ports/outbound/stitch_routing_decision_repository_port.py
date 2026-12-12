"""Outbound repository port for partitioned StitchRoutingDecision audit rows."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from ip.engine.domain.stitch.routing_decision import StitchRoutingDecision


class StitchRoutingDecisionRepositoryPort(Protocol):
    """Persists and queries Support-First StitchRoutingDecision records per trace."""

    async def save(self, decision: StitchRoutingDecision) -> None: ...

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[StitchRoutingDecision]: ...

    async def delete_older_than_batch(
        self,
        *,
        tenant_id: str,
        cutoff: datetime,
        limit: int = 500,
    ) -> int: ...


__all__ = ["StitchRoutingDecisionRepositoryPort"]
