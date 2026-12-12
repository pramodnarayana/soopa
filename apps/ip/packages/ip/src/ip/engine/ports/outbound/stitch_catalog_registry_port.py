"""Outbound port for discovering Data-Plane-replicated Stitches bound to canonical events."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from orchestration.domain.constants import RunStatus
from orchestration.domain.run import WorkflowRun
from seedwork.domain.types import JsonDict

from ip.engine.domain.exceptions import IpError, Result
from ip.engine.domain.stitch.blueprint import BlueprintEventRoute
from ip.engine.domain.stitch.stitch import Stitch


class StitchCatalogRegistryPort(Protocol):
    """Data-Plane local registry for active Stitches indexed by tenant and BlueprintEventRoute."""

    def register_stitch(self, stitch: Stitch) -> None: ...

    def list_stitches_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> Sequence[Stitch]: ...

    def list_stitch_routes_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> Sequence[tuple[Stitch, BlueprintEventRoute]]: ...

    def list_stitches(
        self,
        *,
        tenant_id: str,
    ) -> Sequence[Stitch]: ...

    def get_stitch(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> Stitch | None: ...

    def unregister_stitch(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> bool: ...


class StitchShardGatewayPort(Protocol):
    """Outbound port for dispatching events and querying WorkflowRuns on a tenant's Data Plane shard."""

    async def get_run(
        self,
        *,
        tenant_id: str,
        run_id: str,
    ) -> Result[WorkflowRun, IpError]: ...

    async def list_runs(
        self,
        *,
        tenant_id: str,
        workflow_id: str | None = None,
        stitch_id: str | None = None,
        status: RunStatus | None = None,
        trace_id: str | None = None,
        limit: int = 50,
    ) -> Result[tuple[WorkflowRun, ...], IpError]: ...

    async def dispatch_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
        event_id: str,
        payload: JsonDict,
        trace_id: str,
        correlation_id: str | None = None,
        target_stitch_id: str | None = None,
    ) -> Result[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]], IpError]: ...


__all__ = ["StitchCatalogRegistryPort", "StitchShardGatewayPort"]
