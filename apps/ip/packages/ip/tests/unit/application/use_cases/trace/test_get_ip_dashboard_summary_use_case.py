"""Zero-mock unit tests for GetIpDashboardSummaryUseCase."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from types import TracebackType

import pytest
from ip.engine.application.use_cases.trace.get_ip_dashboard_summary_use_case import (
    GetIpDashboardSummaryQuery,
    GetIpDashboardSummaryUseCase,
)
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.exceptions import (
    DuplicateConnectionFingerprintError,
    Result,
    TenantShardNotFoundError,
)
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.domain.trace.dashboard import (
    IpDashboardCriteria,
    IpTraceDashboardAggregation,
    IpTraceStageCandidate,
    aggregate_ip_trace_stage_candidates,
)
from ip.engine.domain.trace.enums import IpTraceStatus
from ip.engine.ports.outbound.connection_repository_port import ConnectionRepositoryPort
from ip.engine.ports.outbound.stitch_repository_port import StitchRepositoryPort
from ip.engine.ports.outbound.trace_dashboard_query_port import TraceDashboardQueryPort
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
from seedwork.domain.time_series import RollingTimeWindow


class _FakeConnRepo(ConnectionRepositoryPort):
    def __init__(self, statuses: Sequence[ConnectionStatus]) -> None:
        self._statuses = list(statuses)

    async def save(
        self, connection: Connection
    ) -> Result[Connection, DuplicateConnectionFingerprintError]:
        raise NotImplementedError

    async def get_by_id(self, connection_id: str) -> Connection | None:
        return None

    async def get_by_fingerprint(self, tenant_id: str, fingerprint: str) -> Connection | None:
        return None

    async def list_by_tenant(
        self, tenant_id: str, status: ConnectionStatus | None = None
    ) -> Sequence[Connection]:
        return []

    async def list_statuses_by_tenant(self, tenant_id: str) -> Sequence[ConnectionStatus]:
        _ = tenant_id
        return self._statuses


class _FakeStitchRepo(StitchRepositoryPort):
    def __init__(self, active_count: int) -> None:
        self._active_count = active_count

    async def save(self, stitch: Stitch) -> None:
        return None

    async def get_by_id(self, *, tenant_id: str, stitch_id: str) -> Stitch | None:
        return None

    async def get_by_id_global(self, *, stitch_id: str) -> Stitch | None:
        return None

    async def list_by_tenant(self, *, tenant_id: str) -> list[Stitch]:
        return []

    async def list_for_event(self, *, tenant_id: str, canonical_event_type: str) -> list[Stitch]:
        return []

    async def list_by_mapping_spec_id(
        self, *, tenant_id: str, mapping_spec_id: str
    ) -> list[Stitch]:
        return []

    async def delete(self, *, tenant_id: str, stitch_id: str) -> None:
        return None

    async def count_active_by_tenant(self, *, tenant_id: str) -> int:
        _ = tenant_id
        return self._active_count


class _FakeControlPlaneUoW(IpControlPlaneUnitOfWorkPort):
    def __init__(self, statuses: Sequence[ConnectionStatus], active_stitches: int) -> None:
        self.connections = _FakeConnRepo(statuses)
        self.stitches = _FakeStitchRepo(active_stitches)

    async def __aenter__(self) -> _FakeControlPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class _FakeTraceDashboardQuery(TraceDashboardQueryPort):
    def __init__(self, candidates: Sequence[IpTraceStageCandidate]) -> None:
        self._candidates = list(candidates)

    async def get_dashboard_summary(
        self, criteria: IpDashboardCriteria
    ) -> IpTraceDashboardAggregation:
        return aggregate_ip_trace_stage_candidates(self._candidates, criteria)


class _FakeDataPlaneUoW(IpDataPlaneUnitOfWorkPort):
    def __init__(self, query_repo: TraceDashboardQueryPort) -> None:
        self.trace_dashboard = query_repo

    async def __aenter__(self) -> _FakeDataPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


class _FakeDataPlaneUoWProvider(IpDataPlaneUnitOfWorkProviderPort):
    def __init__(
        self,
        uow: IpDataPlaneUnitOfWorkPort | None,
        *,
        shard_error: TenantShardNotFoundError | None = None,
    ) -> None:
        self._uow = uow
        self._shard_error = shard_error

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        if self._shard_error is not None:
            return Result.err(self._shard_error)
        return Result.ok(("ip_shard_1", "postgresql+asyncpg://localhost/ip_shard_1"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self, tenant_id: str, shard_id: str, shard_dsn: str
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (tenant_id, shard_id, shard_dsn)
        assert self._uow is not None
        yield self._uow


@pytest.mark.asyncio
async def test_use_case_rejects_blank_tenant_id() -> None:
    use_case = GetIpDashboardSummaryUseCase(
        cp_uow=_FakeControlPlaneUoW([], 0),
        dp_uow_provider=_FakeDataPlaneUoWProvider(_FakeDataPlaneUoW(_FakeTraceDashboardQuery([]))),
    )
    res = await use_case.execute(GetIpDashboardSummaryQuery(tenant_id="   "))
    assert res.is_err
    assert res.unwrap_err().http_status == 422


@pytest.mark.asyncio
async def test_use_case_returns_shard_not_found_error() -> None:
    missing_err = TenantShardNotFoundError(
        tenant_id="ten_missing",
        message="No shard registered for tenant ten_missing.",
    )
    use_case = GetIpDashboardSummaryUseCase(
        cp_uow=_FakeControlPlaneUoW([], 0),
        dp_uow_provider=_FakeDataPlaneUoWProvider(None, shard_error=missing_err),
    )
    res = await use_case.execute(GetIpDashboardSummaryQuery(tenant_id="ten_missing"))
    assert res.is_err
    assert res.unwrap_err().http_status == 404


@pytest.mark.asyncio
async def test_use_case_combines_control_plane_health_with_data_plane_metrics() -> None:
    now = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
    candidates = [
        IpTraceStageCandidate(
            trace_id="ip_trc_1",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.DELIVERED,
            timestamp=now,
            entity_type="Order",
        ),
        IpTraceStageCandidate(
            trace_id="ip_trc_2",
            stage_rank=3,
            primary_layer=PipelineStage.NORMALIZE,
            status=IpTraceStatus.FAILED,
            timestamp=now,
            entity_type="Invoice",
        ),
    ]
    use_case = GetIpDashboardSummaryUseCase(
        cp_uow=_FakeControlPlaneUoW(
            [ConnectionStatus.ACTIVE, ConnectionStatus.ERROR],
            active_stitches=3,
        ),
        dp_uow_provider=_FakeDataPlaneUoWProvider(
            _FakeDataPlaneUoW(_FakeTraceDashboardQuery(candidates))
        ),
    )
    res = await use_case.execute(
        GetIpDashboardSummaryQuery(
            tenant_id="ten_01",
            window=RollingTimeWindow.HOURS_24,
            now=now,
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert dto.kpis.total_traces == 2
    assert dto.kpis.succeeded_traces == 1
    assert dto.kpis.failed_traces == 1
    assert dto.kpis.active_connections == 1
    assert dto.kpis.attention_connections == 1
    assert dto.kpis.active_stitches == 3
    assert dto.kpis.failed_by_stage.normalize == 1
