"""Layer-4 Stitch adapters for IP Data Plane."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType

import structlog
from database.router import DatabaseRouterPort
from ip.engine.adapters.outbound.stitches.durable_workflow_orchestrator_adapter import (
    DurableWorkflowOrchestratorAdapter,
)
from ip.engine.application.use_cases.stitch.dispatch_canonical_event_to_stitches_use_case import (
    DispatchCanonicalEventResultDTO,
    DispatchCanonicalEventToStitchesCommand,
    DispatchCanonicalEventToStitchesUseCase,
)
from ip.engine.application.use_cases.stitch.gem_dependency_coordinator import (
    EntityMapRepoFromUowFactory,
    GemDependencyCoordinator,
    GemWorkflowTransactionScope,
    format_gem_lock_key,
    format_gem_wait_key,
)
from ip.engine.application.worker_ports import (
    ExecuteStitchWorkerTickCommand,
    IpGemWakeupExecutorPort,
    IpStitchCanonicalDispatcherPort,
    IpStitchWorkerTickExecutorPort,
    StitchWorkerTickResultDTO,
    WakeGemWaitersCommand,
    WakeGemWaitersResultDTO,
)
from ip.engine.domain.enums import IP_CONFIG_APP_ID
from ip.engine.domain.exceptions import (
    IpError,
    IpErrorCode,
    StitchRunNotFoundError,
    TenantShardNotFoundError,
)
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.stitch.routing_decision import StitchRoutingDecision
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.runtime_config_registry_port import IpRuntimeConfigRegistryPort
from ip.engine.ports.outbound.stitch_catalog_registry_port import (
    StitchCatalogRegistryPort,
    StitchShardGatewayPort,
)
from ip.engine.ports.outbound.stitch_routing_decision_repository_port import (
    StitchRoutingDecisionRepositoryPort,
)
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkProviderPort,
)
from orchestration.application.default_error_policy import DefaultStepErrorPolicy
from orchestration.application.services import WorkflowStepSchedulerService
from orchestration.application.use_cases import (
    ClaimStepsCommand,
    ClaimStepsUseCase,
    CompleteStepUseCase,
    FailStepUseCase,
    JobHandlerExecutor,
    ReapExpiredLeasesCommand,
    ReapExpiredLeasesUseCase,
    ResolveMatchConditionsUseCase,
    StartRunUseCase,
)
from orchestration.domain.constants import ConditionKind, RunStatus, WorkflowErrorCode
from orchestration.domain.exceptions import Result, WorkflowError
from orchestration.domain.matching import MatchEvent
from orchestration.domain.run import WorkflowRun
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort
from orchestration.ports.outbound import WorkflowUnitOfWorkPort
from orchestration.ports.outbound.repository_ports import (
    PayloadBlobStorePort,
    WorkflowConcurrencyPort,
    WorkflowIdempotencyPort,
    WorkflowMatchRepositoryPort,
    WorkflowPayloadStorePort,
    WorkflowQueuePort,
    WorkflowRateLimitPort,
    WorkflowRunRepositoryPort,
)
from seedwork.domain.types import JsonDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


def _to_dispatch_workflow_result(
    res: Result[DispatchCanonicalEventResultDTO, IpError],
) -> Result[DispatchCanonicalEventResultDTO, WorkflowError]:
    if res.is_err:
        return Result.err(
            WorkflowError(
                code=WorkflowErrorCode.INVALID_STATE_TRANSITION,
                message=res.unwrap_err().message,
            )
        )
    return Result.ok(res.unwrap())


class PerPhaseTenantWorkflowUow(WorkflowUnitOfWorkPort):
    """Opens a fresh RLS-scoped tenant session per `async with` so transaction-local
    `set_config('platform.current_tenant_id', ..., true)` is never lost across commits."""

    runs: WorkflowRunRepositoryPort
    matches: WorkflowMatchRepositoryPort
    queue: WorkflowQueuePort
    concurrency: WorkflowConcurrencyPort
    rate_limits: WorkflowRateLimitPort
    payloads: WorkflowPayloadStorePort
    idempotency: WorkflowIdempotencyPort

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
        workflow_uow_factory: Callable[[AsyncSession], WorkflowUnitOfWorkPort],
    ) -> None:
        self._db_router = db_router
        self._tenant_id = tenant_id
        self._shard_id = shard_id
        self._shard_dsn = shard_dsn
        self._workflow_uow_factory = workflow_uow_factory
        self._gen: AsyncGenerator[AsyncSession, None] | None = None
        self._inner: WorkflowUnitOfWorkPort | None = None

    async def __aenter__(self) -> PerPhaseTenantWorkflowUow:
        gen = self._db_router.get_tenant_session(self._tenant_id, self._shard_id, self._shard_dsn)
        self._gen = gen
        try:
            session = await gen.__anext__()
            inner = self._workflow_uow_factory(session)
            await inner.__aenter__()
            self._inner = inner
            self.runs = inner.runs
            self.matches = inner.matches
            self.queue = inner.queue
            self.concurrency = inner.concurrency
            self.rate_limits = inner.rate_limits
            self.payloads = inner.payloads
            self.idempotency = inner.idempotency
            return self
        except BaseException:
            if self._inner is not None:
                await self._inner.__aexit__(None, None, None)
            await gen.aclose()
            self._inner = None
            self._gen = None
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            if self._inner is not None:
                await self._inner.__aexit__(exc_type, exc_val, exc_tb)
        finally:
            if self._gen is not None:
                await self._gen.aclose()
            self._inner = None
            self._gen = None

    async def commit(self) -> None:
        if self._inner is not None:
            await self._inner.commit()

    async def rollback(self) -> None:
        if self._inner is not None:
            await self._inner.rollback()

    async def acquire_advisory_xact_lock(self, lock_key: str) -> None:
        if self._inner is not None:
            await self._inner.acquire_advisory_xact_lock(lock_key)


class _TenantSessionRoutingDecisionRepository(StitchRoutingDecisionRepositoryPort):
    """Persists each StitchRoutingDecision in its own RLS-scoped transaction."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        shard_id: str,
        shard_dsn: str,
        repo_factory: Callable[[AsyncSession], StitchRoutingDecisionRepositoryPort],
    ) -> None:
        self._db_router = db_router
        self._shard_id = shard_id
        self._shard_dsn = shard_dsn
        self._repo_factory = repo_factory

    async def save(self, decision: StitchRoutingDecision) -> None:
        async with contextlib.aclosing(
            self._db_router.get_tenant_session(decision.tenant_id, self._shard_id, self._shard_dsn)
        ) as gen:
            async for session in gen:
                repo = self._repo_factory(session)
                await repo.save(decision)
                await session.commit()

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[StitchRoutingDecision]:
        async with contextlib.aclosing(
            self._db_router.get_tenant_session(tenant_id, self._shard_id, self._shard_dsn)
        ) as gen:
            async for session in gen:
                return await self._repo_factory(session).list_by_trace_id(
                    tenant_id=tenant_id,
                    trace_id=trace_id,
                    limit=limit,
                )
        return ()

    async def delete_older_than_batch(
        self,
        *,
        tenant_id: str,
        cutoff: datetime,
        limit: int = 500,
    ) -> int:
        async with contextlib.aclosing(
            self._db_router.get_tenant_session(tenant_id, self._shard_id, self._shard_dsn)
        ) as gen:
            async for session in gen:
                deleted = await self._repo_factory(session).delete_older_than_batch(
                    tenant_id=tenant_id,
                    cutoff=cutoff,
                    limit=limit,
                )
                await session.commit()
                return deleted
        return 0


class IpStitchCanonicalDispatcherAdapter(IpStitchCanonicalDispatcherPort, StitchShardGatewayPort):
    """Routes `DispatchCanonicalEventToStitchesCommand` and run queries to the tenant's IP data plane."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        stitch_catalog: StitchCatalogRegistryPort,
        definition_registry: WorkflowDefinitionRegistryPort,
        workflow_uow_factory: Callable[[AsyncSession], WorkflowUnitOfWorkPort],
        routing_decision_repo_factory: Callable[[AsyncSession], StitchRoutingDecisionRepositoryPort]
        | None = None,
        payload_blob_store: PayloadBlobStorePort | None = None,
        runtime_config_registry: IpRuntimeConfigRegistryPort | None = None,
    ) -> None:
        self._db_router = db_router
        self._dp_uow_provider = dp_uow_provider
        self._stitch_catalog = stitch_catalog
        self._definition_registry = definition_registry
        self._workflow_uow_factory = workflow_uow_factory
        self._routing_decision_repo_factory = routing_decision_repo_factory
        self._payload_blob_store = payload_blob_store
        self._runtime_config_registry = runtime_config_registry
        self._scheduler = WorkflowStepSchedulerService()

    async def get_run(
        self,
        *,
        tenant_id: str,
        run_id: str,
    ) -> Result[WorkflowRun, IpError]:
        shard_res = await self._dp_uow_provider.resolve_shard_info(tenant_id)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        shard_id, shard_dsn = shard_res.unwrap()

        async with contextlib.aclosing(
            self._db_router.get_tenant_session(tenant_id, shard_id, shard_dsn)
        ) as session_gen:
            async for session in session_gen:
                uow = self._workflow_uow_factory(session)
                async with uow:
                    run_res = await uow.runs.get_by_id(tenant_id, run_id)
                    if run_res.is_err:
                        return Result.err(StitchRunNotFoundError.for_id(run_id))
                    return Result.ok(run_res.unwrap())

        return Result.err(StitchRunNotFoundError.for_id(run_id))

    async def list_runs(
        self,
        *,
        tenant_id: str,
        workflow_id: str | None = None,
        stitch_id: str | None = None,
        status: RunStatus | None = None,
        trace_id: str | None = None,
        limit: int = 50,
    ) -> Result[tuple[WorkflowRun, ...], IpError]:
        bound = logger.bind(
            tenant_id=tenant_id,
            workflow_id=workflow_id,
            stitch_id=stitch_id,
            status=status.value if status is not None else None,
            trace_id=trace_id,
            limit=limit,
        )
        bound.info("ip_stitch_adapter.list_runs_started")
        shard_res = await self._dp_uow_provider.resolve_shard_info(tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error(
                "ip_stitch_adapter.shard_resolution_failed",
                error_code=err.code.value,
                message=err.message,
            )
            return Result.err(err)
        shard_id, shard_dsn = shard_res.unwrap()

        async with contextlib.aclosing(
            self._db_router.get_tenant_session(tenant_id, shard_id, shard_dsn)
        ) as session_gen:
            async for session in session_gen:
                uow = self._workflow_uow_factory(session)
                async with uow:
                    runs = await uow.runs.list_recent(
                        tenant_id,
                        workflow_id=workflow_id,
                        status=status,
                        trace_id=trace_id,
                        limit=limit * 3 if stitch_id else limit,
                    )
                    filtered_runs = (
                        tuple(r for r in runs if r.trigger_id == stitch_id)[:limit]
                        if stitch_id
                        else tuple(runs)
                    )
                    bound.info(
                        "ip_stitch_adapter.list_runs_completed",
                        shard_id=shard_id,
                        count=len(filtered_runs),
                    )
                    return Result.ok(filtered_runs)

        bound.error("ip_stitch_adapter.session_unavailable", shard_id=shard_id)
        return Result.err(TenantShardNotFoundError.for_tenant(tenant_id))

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
    ) -> Result[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]], IpError]:
        shard_res = await self._dp_uow_provider.resolve_shard_info(tenant_id)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
        res = await self.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=tenant_id,
                canonical_event_type=canonical_event_type,
                event_id=event_id,
                payload=payload,
                trace_id=trace_id,
                correlation_id=correlation_id,
                target_stitch_id=target_stitch_id,
            )
        )
        if res.is_err:
            wf_err = res.unwrap_err()
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=wf_err.message,
                    http_status=400,
                    details=dict(wf_err.details),
                )
            )
        dto = res.unwrap()
        return Result.ok(
            (
                dto.started_run_ids,
                dto.deduplicated_run_ids,
                dto.signalled_step_ids,
            )
        )

    async def execute(
        self, command: DispatchCanonicalEventToStitchesCommand
    ) -> Result[DispatchCanonicalEventResultDTO, WorkflowError]:
        shard_res = await self._dp_uow_provider.resolve_shard_info(command.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.RUN_NOT_FOUND,
                    message=err.message,
                    details={"tenant_id": command.tenant_id},
                )
            )
        shard_id, shard_dsn = shard_res.unwrap()

        def _uow_factory() -> WorkflowUnitOfWorkPort:
            return PerPhaseTenantWorkflowUow(
                db_router=self._db_router,
                tenant_id=command.tenant_id,
                shard_id=shard_id,
                shard_dsn=shard_dsn,
                workflow_uow_factory=self._workflow_uow_factory,
            )

        start_run = StartRunUseCase(
            uow_factory=_uow_factory,
            definition_registry=self._definition_registry,
            step_scheduler=self._scheduler,
            payload_blob_store=self._payload_blob_store,
        )
        orchestrator = DurableWorkflowOrchestratorAdapter(
            start_run_use_case=start_run,
            definition_registry=self._definition_registry,
        )
        routing_decision_repo: StitchRoutingDecisionRepositoryPort | None = (
            _TenantSessionRoutingDecisionRepository(
                db_router=self._db_router,
                shard_id=shard_id,
                shard_dsn=shard_dsn,
                repo_factory=self._routing_decision_repo_factory,
            )
            if self._routing_decision_repo_factory is not None
            else None
        )
        use_case = DispatchCanonicalEventToStitchesUseCase(
            stitch_catalog=self._stitch_catalog,
            orchestrator=orchestrator,
            routing_decision_repo=routing_decision_repo,
            runtime_config_registry=self._runtime_config_registry,
        )
        dispatch_res = await use_case.execute(command)
        return _to_dispatch_workflow_result(dispatch_res)


class _PerPhaseShardWorkflowUow(WorkflowUnitOfWorkPort):
    """Opens a fresh independent AsyncSession per `async with` so concurrent slots and
    background lease heartbeats never collide on a shared asyncpg connection."""

    runs: WorkflowRunRepositoryPort
    matches: WorkflowMatchRepositoryPort
    queue: WorkflowQueuePort
    concurrency: WorkflowConcurrencyPort
    rate_limits: WorkflowRateLimitPort
    payloads: WorkflowPayloadStorePort
    idempotency: WorkflowIdempotencyPort

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        shard_name: str,
        shard_dsn: str,
        workflow_uow_factory: Callable[[AsyncSession], WorkflowUnitOfWorkPort],
    ) -> None:
        self._db_router = db_router
        self._shard_name = shard_name
        self._shard_dsn = shard_dsn
        self._workflow_uow_factory = workflow_uow_factory
        self._gen: AsyncGenerator[AsyncSession, None] | None = None
        self._inner: WorkflowUnitOfWorkPort | None = None
        self.active_session: AsyncSession | None = None

    async def __aenter__(self) -> _PerPhaseShardWorkflowUow:
        gen = self._db_router.get_shard_session(self._shard_name, self._shard_dsn)
        self._gen = gen
        try:
            session = await gen.__anext__()
            self.active_session = session
            inner = self._workflow_uow_factory(session)
            await inner.__aenter__()
            self._inner = inner
            self.runs = inner.runs
            self.matches = inner.matches
            self.queue = inner.queue
            self.concurrency = inner.concurrency
            self.rate_limits = inner.rate_limits
            self.payloads = inner.payloads
            self.idempotency = inner.idempotency
            return self
        except BaseException:
            if self._inner is not None:
                await self._inner.__aexit__(None, None, None)
            await gen.aclose()
            self._inner = None
            self._gen = None
            self.active_session = None
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        try:
            if self._inner is not None:
                await self._inner.__aexit__(exc_type, exc_val, exc_tb)
        finally:
            if self._gen is not None:
                await self._gen.aclose()
            self._inner = None
            self._gen = None
            self.active_session = None

    async def commit(self) -> None:
        if self._inner is not None:
            await self._inner.commit()

    async def rollback(self) -> None:
        if self._inner is not None:
            await self._inner.rollback()

    async def acquire_advisory_xact_lock(self, lock_key: str) -> None:
        if self._inner is not None:
            await self._inner.acquire_advisory_xact_lock(lock_key)


class _SingleSessionGemTxScope(GemWorkflowTransactionScope):
    """Single-session transaction scope bundling WorkflowUnitOfWorkPort + entity_maps."""

    def __init__(
        self,
        *,
        workflow: WorkflowUnitOfWorkPort,
        entity_maps: GlobalEntityMapRepositoryPort,
    ) -> None:
        self._workflow = workflow
        self._entity_maps = entity_maps

    @property
    def workflow(self) -> WorkflowUnitOfWorkPort:
        return self._workflow

    @property
    def entity_maps(self) -> GlobalEntityMapRepositoryPort:
        return self._entity_maps

    async def commit(self) -> None:
        await self._workflow.commit()


class _TenantRlsScopedEntityMapRepository(GlobalEntityMapRepositoryPort):
    """Binds transaction-local PostgreSQL RLS tenant GUC before every GEM query on shard sessions."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        inner: GlobalEntityMapRepositoryPort,
    ) -> None:
        self._session = session
        self._inner = inner

    async def _bind_tenant(self, tenant_id: str) -> None:
        await self._session.execute(
            text("SELECT set_config('platform.current_tenant_id', :tenant_id, true)"),
            {"tenant_id": tenant_id},
        )

    async def save(self, entity_map: GlobalEntityMap) -> None:
        await self._bind_tenant(entity_map.tenant_id)
        await self._inner.save(entity_map)

    async def get_by_id(self, tenant_id: str, gem_id: str) -> GlobalEntityMap | None:
        await self._bind_tenant(tenant_id)
        return await self._inner.get_by_id(tenant_id, gem_id)

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        await self._bind_tenant(tenant_id)
        return await self._inner.get_by_source(
            tenant_id, entity_domain, source_connection_id, source_entity_id
        )

    async def get_by_source_and_dest(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str,
    ) -> GlobalEntityMap | None:
        await self._bind_tenant(tenant_id)
        return await self._inner.get_by_source_and_dest(
            tenant_id,
            entity_domain,
            source_connection_id,
            source_entity_id,
            dest_connection_id,
        )

    async def get_by_canonical_id(
        self,
        tenant_id: str,
        canonical_id: str,
    ) -> Sequence[GlobalEntityMap]:
        await self._bind_tenant(tenant_id)
        return await self._inner.get_by_canonical_id(tenant_id, canonical_id)

    async def list_by_natural_key(
        self,
        tenant_id: str,
        entity_domain: str,
        natural_key: str,
    ) -> Sequence[GlobalEntityMap]:
        await self._bind_tenant(tenant_id)
        return await self._inner.list_by_natural_key(tenant_id, entity_domain, natural_key)

    async def list_entries(
        self,
        tenant_id: str,
        *,
        entity_domain: str | None = None,
        source_connection_id: str | None = None,
        dest_connection_id: str | None = None,
        match_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[GlobalEntityMap]:
        await self._bind_tenant(tenant_id)
        return await self._inner.list_entries(
            tenant_id,
            entity_domain=entity_domain,
            source_connection_id=source_connection_id,
            dest_connection_id=dest_connection_id,
            match_status=match_status,
            limit=limit,
            offset=offset,
        )

    async def list_by_source_ids(
        self,
        tenant_id: str,
        *,
        entity_domain: str,
        source_connection_id: str,
        source_entity_ids: Sequence[str],
    ) -> Sequence[GlobalEntityMap]:
        await self._bind_tenant(tenant_id)
        return await self._inner.list_by_source_ids(
            tenant_id,
            entity_domain=entity_domain,
            source_connection_id=source_connection_id,
            source_entity_ids=source_entity_ids,
        )

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[GlobalEntityMap]:
        await self._bind_tenant(tenant_id)
        return await self._inner.get_by_trace_id(trace_id, tenant_id, limit=limit)


@dataclass(frozen=True)
class _ShardTickOutcome:
    completed: tuple[str, ...]
    failed: tuple[str, ...]
    parked: tuple[str, ...]
    woken: tuple[str, ...]
    waiting: tuple[str, ...]
    requeued: tuple[str, ...]
    reaped: tuple[str, ...]


class IpStitchWorkerTickAdapter(IpStitchWorkerTickExecutorPort):
    """Claims steps uniformly per shard, reaps expired leases, and dispatches Job Handlers concurrently."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        definition_registry: WorkflowDefinitionRegistryPort,
        job_handler_registry: HandlerRegistryPort,
        workflow_uow_factory: Callable[[AsyncSession], WorkflowUnitOfWorkPort],
        entity_map_repo_factory: Callable[[AsyncSession], GlobalEntityMapRepositoryPort]
        | None = None,
        payload_blob_store: PayloadBlobStorePort | None = None,
        app_slug: str = IP_CONFIG_APP_ID,
        max_shard_concurrency: int = 16,
    ) -> None:
        self._db_router = db_router
        self._definition_registry = definition_registry
        self._job_handler_registry = job_handler_registry
        self._workflow_uow_factory = workflow_uow_factory
        self._entity_map_repo_factory = entity_map_repo_factory
        self._payload_blob_store = payload_blob_store
        self._app_slug = app_slug
        self._max_shard_concurrency = max(1, max_shard_concurrency)
        self._scheduler = WorkflowStepSchedulerService()
        self._error_policy = DefaultStepErrorPolicy()

    def _build_shard_uow_factory(
        self,
        *,
        shard_name: str,
        shard_dsn: str,
    ) -> Callable[[], WorkflowUnitOfWorkPort]:
        def _factory() -> WorkflowUnitOfWorkPort:
            return _PerPhaseShardWorkflowUow(
                db_router=self._db_router,
                shard_name=shard_name,
                shard_dsn=shard_dsn,
                workflow_uow_factory=self._workflow_uow_factory,
            )

        return _factory

    def _build_gem_coordinator(
        self,
        *,
        uow_factory: Callable[[], WorkflowUnitOfWorkPort],
        match_resolver: ResolveMatchConditionsUseCase,
    ) -> GemDependencyCoordinator | None:
        if self._entity_map_repo_factory is None:
            return None
        repo_factory = self._entity_map_repo_factory

        def _repo_from_uow(uow: WorkflowUnitOfWorkPort) -> GlobalEntityMapRepositoryPort:
            if isinstance(uow, _PerPhaseShardWorkflowUow) and uow.active_session is not None:
                return _TenantRlsScopedEntityMapRepository(
                    session=uow.active_session,
                    inner=repo_factory(uow.active_session),
                )
            raise RuntimeError("Expected _PerPhaseShardWorkflowUow with active AsyncSession.")

        @asynccontextmanager
        async def _tx_scope() -> AsyncIterator[GemWorkflowTransactionScope]:
            async with uow_factory() as uow:
                yield _SingleSessionGemTxScope(
                    workflow=uow,
                    entity_maps=_repo_from_uow(uow),
                )

        entity_map_from_uow: EntityMapRepoFromUowFactory = _repo_from_uow
        return GemDependencyCoordinator(
            tx_scope_factory=_tx_scope,
            match_resolver=match_resolver,
            entity_map_repo_from_uow=entity_map_from_uow,
        )

    async def _execute_shard_tick(
        self,
        *,
        shard_name: str,
        shard_dsn: str,
        command: ExecuteStitchWorkerTickCommand,
    ) -> _ShardTickOutcome:
        uow_factory = self._build_shard_uow_factory(
            shard_name=shard_name,
            shard_dsn=shard_dsn,
        )
        match_resolver = ResolveMatchConditionsUseCase(
            uow_factory=uow_factory,
            definition_registry=self._definition_registry,
            step_scheduler=self._scheduler,
        )
        claim_steps = ClaimStepsUseCase(
            uow_factory=uow_factory,
            definition_registry=self._definition_registry,
            step_scheduler=self._scheduler,
            match_resolver=match_resolver,
        )
        complete_step = CompleteStepUseCase(
            uow_factory=uow_factory,
            definition_registry=self._definition_registry,
            step_scheduler=self._scheduler,
            match_resolver=match_resolver,
        )
        fail_step = FailStepUseCase(
            uow_factory=uow_factory,
            definition_registry=self._definition_registry,
            error_policy=self._error_policy,
            step_scheduler=self._scheduler,
            match_resolver=match_resolver,
        )
        reap_leases = ReapExpiredLeasesUseCase(
            uow_factory=uow_factory,
            definition_registry=self._definition_registry,
            fail_step_use_case=fail_step,
            complete_step_use_case=complete_step,
        )

        # Reap crashed-worker expired leases & timed-out steps first so slots recover promptly.
        shard_reaped: list[str] = []
        reap_res = await reap_leases.execute(
            ReapExpiredLeasesCommand(
                batch_limit=max(20, command.free_slots * 2),
                now=command.now,
            )
        )
        if reap_res.is_ok:
            reap_dto = reap_res.unwrap()
            shard_reaped.extend(reap_dto.reaped_lease_step_ids)
            shard_reaped.extend(reap_dto.reconciled_step_ids)
            shard_reaped.extend(reap_dto.timed_out_step_ids)
        else:
            reap_err = reap_res.unwrap_err()
            logger.error(
                "ip_stitch_tick_shard_lease_reap_failed",
                shard_name=shard_name,
                error_code=reap_err.code.value,
                message=reap_err.message,
            )

        claim_res = await claim_steps.execute(
            ClaimStepsCommand(
                worker_id=command.worker_id,
                queue_name=command.queue_name,
                free_slots=command.free_slots,
                lease_ttl=command.lease_ttl,
                now=command.now,
            )
        )
        if claim_res.is_err:
            err = claim_res.unwrap_err()
            logger.error(
                "ip_stitch_tick_shard_claim_failed",
                shard_name=shard_name,
                error_code=err.code.value,
                message=err.message,
            )
            return _ShardTickOutcome(
                completed=(),
                failed=(),
                parked=(),
                woken=(),
                waiting=(),
                requeued=(),
                reaped=tuple(shard_reaped),
            )
        claim_dto = claim_res.unwrap()

        shard_completed: list[str] = []
        shard_failed: list[str] = []
        shard_waiting: list[str] = []
        shard_requeued: list[str] = []
        shard_parked: list[str] = list(claim_dto.parked_step_ids)
        shard_woken: list[str] = list(claim_dto.woken_timer_step_ids)

        gem_coordinator = self._build_gem_coordinator(
            uow_factory=uow_factory,
            match_resolver=match_resolver,
        )

        if claim_dto.claimed_steps:
            job_executor = JobHandlerExecutor(
                uow_factory=uow_factory,
                handler_registry=self._job_handler_registry,
                claim_steps_use_case=claim_steps,
                complete_step_use_case=complete_step,
                fail_step_use_case=fail_step,
                definition_registry=self._definition_registry,
                step_scheduler=self._scheduler,
                match_resolver=match_resolver,
                payload_blob_store=self._payload_blob_store,
                dependency_readiness=gem_coordinator,
                in_tx_completion_hook=gem_coordinator,
            )
            job_dto = await job_executor.execute_claimed_steps(
                claimed_steps=claim_dto.claimed_steps,
                worker_id=command.worker_id,
                queue_name=command.queue_name,
                lease_ttl=command.lease_ttl,
                frozen_now=command.now,
            )
            shard_completed.extend(job_dto.completed_step_ids)
            shard_completed.extend(job_dto.skipped_step_ids)
            shard_waiting.extend(job_dto.waiting_step_ids)
            shard_requeued.extend(job_dto.requeued_step_ids)
            shard_failed.extend(job_dto.failed_or_retried_step_ids)

        if gem_coordinator is not None:
            expire_res = await gem_coordinator.expire_timed_out_waits(now=command.now)
            if expire_res.is_ok:
                shard_failed.extend(expire_res.unwrap())

        return _ShardTickOutcome(
            completed=tuple(shard_completed),
            failed=tuple(shard_failed),
            parked=tuple(shard_parked),
            woken=tuple(shard_woken),
            waiting=tuple(shard_waiting),
            requeued=tuple(shard_requeued),
            reaped=tuple(shard_reaped),
        )

    async def execute(
        self, command: ExecuteStitchWorkerTickCommand
    ) -> Result[StitchWorkerTickResultDTO, WorkflowError]:
        shards = await self._db_router.get_all_shards(app_slug=self._app_slug)
        if not shards:
            return Result.ok(
                StitchWorkerTickResultDTO(
                    completed_step_ids=(),
                    failed_or_retried_step_ids=(),
                    parked_step_ids=(),
                    woken_timer_step_ids=(),
                    waiting_step_ids=(),
                    requeued_step_ids=(),
                    reaped_step_ids=(),
                )
            )

        sem = asyncio.Semaphore(self._max_shard_concurrency)

        async def _run_bounded(shard_name: str, shard_dsn: str) -> _ShardTickOutcome:
            async with sem:
                return await self._execute_shard_tick(
                    shard_name=shard_name,
                    shard_dsn=shard_dsn,
                    command=command,
                )

        raw_outcomes = await asyncio.gather(
            *(_run_bounded(name, dsn) for name, dsn in shards),
            return_exceptions=True,
        )

        completed: list[str] = []
        failed: list[str] = []
        parked: list[str] = []
        woken: list[str] = []
        waiting: list[str] = []
        requeued: list[str] = []
        reaped: list[str] = []
        shard_failures = 0

        for (shard_name, _), outcome in zip(shards, raw_outcomes, strict=True):
            if isinstance(outcome, BaseException):
                if isinstance(outcome, asyncio.CancelledError):
                    raise outcome
                shard_failures += 1
                logger.error(
                    "ip_stitch_tick_shard_exception",
                    shard_name=shard_name,
                    error=str(outcome),
                    exc_info=(type(outcome), outcome, outcome.__traceback__),
                )
                continue
            completed.extend(outcome.completed)
            failed.extend(outcome.failed)
            parked.extend(outcome.parked)
            woken.extend(outcome.woken)
            waiting.extend(outcome.waiting)
            requeued.extend(outcome.requeued)
            reaped.extend(outcome.reaped)

        if shard_failures == len(shards):
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.HANDLER_EXECUTION_ERROR,
                    message=f"All {len(shards)} IP shard tick(s) failed.",
                )
            )

        return Result.ok(
            StitchWorkerTickResultDTO(
                completed_step_ids=tuple(completed),
                failed_or_retried_step_ids=tuple(failed),
                parked_step_ids=tuple(parked),
                woken_timer_step_ids=tuple(woken),
                waiting_step_ids=tuple(waiting),
                requeued_step_ids=tuple(requeued),
                reaped_step_ids=tuple(reaped),
            )
        )


class IpGemWakeupExecutorAdapter(IpGemWakeupExecutorPort):
    """Wakes parked `WaitForGem` Stitch steps under a per-key PostgreSQL advisory lock."""

    def __init__(
        self,
        *,
        db_router: DatabaseRouterPort,
        dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        definition_registry: WorkflowDefinitionRegistryPort,
        workflow_uow_factory: Callable[[AsyncSession], WorkflowUnitOfWorkPort],
    ) -> None:
        self._db_router = db_router
        self._dp_uow_provider = dp_uow_provider
        self._definition_registry = definition_registry
        self._workflow_uow_factory = workflow_uow_factory
        self._scheduler = WorkflowStepSchedulerService()

    async def wake_waiters(
        self, command: WakeGemWaitersCommand
    ) -> Result[WakeGemWaitersResultDTO, WorkflowError]:
        shard_res = await self._dp_uow_provider.resolve_shard_info(command.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.RUN_NOT_FOUND,
                    message=err.message,
                    details={"tenant_id": command.tenant_id},
                )
            )
        shard_id, shard_dsn = shard_res.unwrap()

        def _uow_factory() -> WorkflowUnitOfWorkPort:
            return PerPhaseTenantWorkflowUow(
                db_router=self._db_router,
                tenant_id=command.tenant_id,
                shard_id=shard_id,
                shard_dsn=shard_dsn,
                workflow_uow_factory=self._workflow_uow_factory,
            )

        wait_key = format_gem_wait_key(
            command.entity_domain,
            command.source_connection_id,
            command.source_entity_id,
            command.dest_connection_id,
        )
        lock_key = format_gem_lock_key(
            command.tenant_id,
            command.entity_domain,
            command.source_connection_id,
            command.source_entity_id,
            command.dest_connection_id,
        )
        match_resolver = ResolveMatchConditionsUseCase(
            uow_factory=_uow_factory,
            definition_registry=self._definition_registry,
            step_scheduler=self._scheduler,
        )
        async with _uow_factory() as uow:
            await uow.acquire_advisory_xact_lock(lock_key)
            resolve_res = await match_resolver.resolve_in_uow(
                uow=uow,
                initial_event=MatchEvent(
                    tenant_id=command.tenant_id,
                    condition_kind=ConditionKind.CANONICAL_EVENT,
                    event_key=wait_key,
                    resource_hint=None,
                    payload={
                        "gem_id": command.gem_id,
                        "entity_domain": command.entity_domain,
                        "source_connection_id": command.source_connection_id,
                        "source_entity_id": command.source_entity_id,
                        "dest_connection_id": command.dest_connection_id,
                        "dest_entity_id": command.dest_entity_id,
                    },
                    occurred_at=command.now,
                ),
                now=command.now,
            )
            if resolve_res.is_err:
                return Result.err(resolve_res.unwrap_err())
            await uow.commit()
            woken_step_ids = resolve_res.unwrap().queued_step_ids

        logger.info(
            "ip_gem_wakeup_completed",
            tenant_id=command.tenant_id,
            gem_id=command.gem_id,
            wait_key=wait_key,
            woken_count=len(woken_step_ids),
        )
        return Result.ok(
            WakeGemWaitersResultDTO(
                wait_key=wait_key,
                woken_step_ids=woken_step_ids,
            )
        )


__all__ = [
    "IpGemWakeupExecutorAdapter",
    "IpStitchCanonicalDispatcherAdapter",
    "IpStitchWorkerTickAdapter",
    "PerPhaseTenantWorkflowUow",
]
