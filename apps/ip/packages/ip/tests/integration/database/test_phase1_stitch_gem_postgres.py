"""Narrow PostgreSQL SAVEPOINT integration tests for Phase 1 Stitch routing, GEM wakeup, and Config Sync."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from config_sync.adapters.outbound.sqlalchemy_config_changelog_repository import (
    SqlAlchemyConfigChangelogRepository,
)
from config_sync.domain.dtos import ConfigCursor
from database.types import GlobalSession, TenantSession
from identity.domain.identity_context import PLATFORM_TENANT_ID
from ip.engine.adapters.outbound.config_sync.ip_config_catalog_provider import (
    IpConfigCatalogProvider,
)
from ip.engine.adapters.outbound.database.control_plane.connection_policy_repository import (
    SqlAlchemyConnectionPolicyRepository,
)
from ip.engine.adapters.outbound.database.control_plane.connection_repository import (
    SqlAlchemyConnectionRepository,
)
from ip.engine.adapters.outbound.database.control_plane.stitch_repository import (
    SqlAlchemyStitchRepository,
)
from ip.engine.adapters.outbound.database.data_plane.entity_map_repository import (
    SqlAlchemyGlobalEntityMapRepository,
)
from ip.engine.adapters.outbound.database.data_plane.stitch_routing_decision_repository import (
    SqlAlchemyStitchRoutingDecisionRepository,
)
from ip.engine.adapters.outbound.stitches.durable_workflow_orchestrator_adapter import (
    DurableWorkflowOrchestratorAdapter,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.application.use_cases.connections.delete_connection_use_case import (
    DeleteConnectionCommand,
    DeleteConnectionUseCase,
)
from ip.engine.application.use_cases.stitch.dispatch_canonical_event_to_stitches_use_case import (
    DispatchCanonicalEventToStitchesCommand,
    DispatchCanonicalEventToStitchesUseCase,
)
from ip.engine.application.use_cases.stitch.gem_dependency_coordinator import (
    GemDependencyCoordinator,
    GemWorkflowTransactionScope,
    ParkGemWaitCommand,
    UpsertGemAndWakeCommand,
)
from ip.engine.application.use_cases.stitch.update_stitch_use_case import (
    UpdateStitchCommand,
    UpdateStitchUseCase,
)
from ip.engine.bootstrap.container import (
    create_ip_control_plane_uow,
    create_ip_workflow_uow,
)
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.connection_policy import ConnectionPolicy
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.enums import IpConfigEntityType, IpIdPrefix
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.stitch.filter_predicate import (
    ConditionGroup,
    FilterOperator,
    FilterPredicate,
)
from ip.engine.domain.stitch.routing_decision import StitchRoutingDecision, StitchRoutingOutcome
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from orchestration.application.services.handler_registry import InMemoryHandlerRegistry
from orchestration.application.services.registries import InMemoryWorkflowDefinitionRegistry
from orchestration.application.services.step_scheduler_service import WorkflowStepSchedulerService
from orchestration.application.use_cases.claim_steps_use_case import (
    ClaimStepsCommand,
    ClaimStepsUseCase,
)
from orchestration.application.use_cases.resolve_match_conditions_use_case import (
    ResolveMatchConditionsUseCase,
)
from orchestration.application.use_cases.start_run_use_case import (
    StartRunCommand,
    StartRunUseCase,
)
from orchestration.domain.constants import RunStatus, StepFailureCode, StepStatus
from orchestration.domain.handler import (
    HANDLER_NODE_KEY,
    HandlerCompleted,
    HandlerExecutionScope,
    HandlerOutcome,
    HandlerSpec,
)
from orchestration.ports.outbound.repository_ports import WorkflowUnitOfWorkPort
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession


def _noop_handler(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
    _ = scope
    return HandlerCompleted(output=dict(payload))


class _PgGemTxScope(GemWorkflowTransactionScope):
    def __init__(self, session: AsyncSession) -> None:
        self._workflow = create_ip_workflow_uow(session)
        self._entity_maps = SqlAlchemyGlobalEntityMapRepository(session)

    @property
    def workflow(self) -> WorkflowUnitOfWorkPort:
        return self._workflow

    @property
    def entity_maps(self) -> GlobalEntityMapRepositoryPort:
        return self._entity_maps

    async def commit(self) -> None:
        await self._workflow.commit()


@pytest.mark.asyncio
async def test_postgres_stitch_routing_decisions_dispatch_with_chunked_purge(
    tenant_session: TenantSession,
) -> None:
    tenant_id = f"t_srd_{generate_id('t')[:8]}"
    now = datetime(2026, 12, 3, 15, 0, tzinfo=UTC)

    def_reg = InMemoryWorkflowDefinitionRegistry()
    handler_reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    assert handler_reg.register(
        HandlerSpec(
            id="erp.sync_bill_pg",
            name="Sync Bill PG",
            description="PG dispatch test handler",
            fn=_noop_handler,
        )
    ).is_ok

    def uow_factory() -> WorkflowUnitOfWorkPort:
        return create_ip_workflow_uow(tenant_session)

    scheduler = WorkflowStepSchedulerService()
    start_run = StartRunUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    orchestrator = DurableWorkflowOrchestratorAdapter(
        start_run_use_case=start_run,
        definition_registry=def_reg,
    )

    catalog = InMemoryStitchCatalogRegistry()
    matched_stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=tenant_id,
        name="Invoice to ERP",
        canonical_event_type="erp.invoice.upserted",
        target_workflow_id="erp.sync_bill_pg",
        target_connection_id="ip_conn_erp_1",
        condition=FilterPredicate(field="status", op=FilterOperator.EQ, value="APPROVED"),
        is_active=True,
    )
    filtered_stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=tenant_id,
        name="Invoice to Archive",
        canonical_event_type="erp.invoice.upserted",
        target_workflow_id="erp.sync_bill_pg",
        target_connection_id="ip_conn_sftp_1",
        condition=FilterPredicate(field="attachments.length", op=FilterOperator.GT, value=0),
        is_active=True,
    )
    catalog.register_stitch(matched_stitch)
    catalog.register_stitch(filtered_stitch)

    decision_repo = SqlAlchemyStitchRoutingDecisionRepository(tenant_session)
    dispatcher = DispatchCanonicalEventToStitchesUseCase(
        stitch_catalog=catalog,
        orchestrator=orchestrator,
        routing_decision_repo=decision_repo,
    )

    res = await dispatcher.execute(
        DispatchCanonicalEventToStitchesCommand(
            tenant_id=tenant_id,
            canonical_event_type="erp.invoice.upserted",
            event_id="evt_pg_1",
            payload={"status": "APPROVED", "attachments": []},
            trace_id="ip_trc_srd_1",
            correlation_id="corr_srd_1",
            now=now,
        )
    )
    assert res.is_ok
    dto = res.unwrap()
    assert len(dto.started_run_ids) == 1
    assert dto.filtered_stitch_ids == (filtered_stitch.id,)

    decisions = await decision_repo.list_by_trace_id(
        tenant_id=tenant_id,
        trace_id="ip_trc_srd_1",
    )
    by_stitch = {d.stitch_id: d for d in decisions}
    assert by_stitch[matched_stitch.id].outcome == StitchRoutingOutcome.MATCHED
    assert by_stitch[matched_stitch.id].workflow_run_id == dto.started_run_ids[0]
    assert by_stitch[filtered_stitch.id].outcome == StitchRoutingOutcome.FILTERED
    assert by_stitch[filtered_stitch.id].reason is not None

    # Add a fresh routing decision after cutoff to prove chunked retention preserves fresh rows.
    fresh_decision = StitchRoutingDecision.create(
        tenant_id=tenant_id,
        trace_id="ip_trc_srd_fresh",
        correlation_id="corr_fresh",
        stitch_id=matched_stitch.id,
        canonical_event_type="erp.invoice.upserted",
        outcome=StitchRoutingOutcome.MATCHED,
        workflow_run_id="wf_run_fresh",
        now=now + timedelta(days=2),
    )
    await decision_repo.save(fresh_decision)

    # Verify tenant-scoped composite-PK retention purge deletes ONLY expired rows cleanly.
    deleted = await decision_repo.delete_older_than_batch(
        tenant_id=tenant_id,
        cutoff=now + timedelta(days=1),
        limit=10,
    )
    assert deleted == 2
    remaining_old = await decision_repo.list_by_trace_id(
        tenant_id=tenant_id,
        trace_id="ip_trc_srd_1",
    )
    assert remaining_old == ()
    remaining_fresh = await decision_repo.list_by_trace_id(
        tenant_id=tenant_id,
        trace_id="ip_trc_srd_fresh",
    )
    assert len(remaining_fresh) == 1
    assert remaining_fresh[0].id == fresh_decision.id


@pytest.mark.asyncio
async def test_postgres_gem_multi_destination_isolation_wakes_single_tx(
    tenant_session: TenantSession,
) -> None:
    tenant_id = f"t_gem_{generate_id('t')[:8]}"
    now = datetime(2026, 12, 3, 16, 0, tzinfo=UTC)

    def_reg = InMemoryWorkflowDefinitionRegistry()
    handler_reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    assert handler_reg.register(
        HandlerSpec(
            id="erp.sync_bill_gem",
            name="Sync Bill GEM",
            description="Waits for vendor GEM in PG",
            fn=_noop_handler,
            tags=("gem",),
        )
    ).is_ok

    def uow_factory() -> WorkflowUnitOfWorkPort:
        return create_ip_workflow_uow(tenant_session)

    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    start_run = StartRunUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    claim_steps = ClaimStepsUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )

    @asynccontextmanager
    async def _tx_scope() -> AsyncGenerator[GemWorkflowTransactionScope]:
        yield _PgGemTxScope(tenant_session)

    coordinator = GemDependencyCoordinator(
        tx_scope_factory=_tx_scope,
        match_resolver=match_resolver,
    )

    run_us_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id=tenant_id,
                    workflow_id="erp.sync_bill_gem",
                    idempotency_key="bill_pg_gem_us",
                    input_payload={"vendor_id": "src_v_44"},
                    trace_id="ip_trc_gem_pg_us",
                    resource_scope_id="ip_conn_erp_us",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )
    run_ca_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id=tenant_id,
                    workflow_id="erp.sync_bill_gem",
                    idempotency_key="bill_pg_gem_ca",
                    input_payload={"vendor_id": "src_v_44"},
                    trace_id="ip_trc_gem_pg_ca",
                    resource_scope_id="ip_conn_erp_ca",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )
    claimed_batch = (
        (await claim_steps.execute(ClaimStepsCommand(worker_id="pg_w1", free_slots=5, now=now)))
        .unwrap()
        .claimed_steps
    )
    claimed_by_run = {c.context.run_id: c for c in claimed_batch}

    park_us = await coordinator.park_if_missing(
        ParkGemWaitCommand(
            tenant_id=tenant_id,
            run_id=run_us_id,
            node_key=HANDLER_NODE_KEY,
            fencing_retry_count=claimed_by_run[run_us_id].context.retry_count,
            entity_domain="vendor",
            source_connection_id="ip_conn_src_1",
            source_entity_id="src_v_44",
            dest_connection_id="ip_conn_erp_us",
            timeout=timedelta(minutes=30),
            existing_input_payload=claimed_by_run[run_us_id].input_payload,
            now=now,
        )
    )
    park_ca = await coordinator.park_if_missing(
        ParkGemWaitCommand(
            tenant_id=tenant_id,
            run_id=run_ca_id,
            node_key=HANDLER_NODE_KEY,
            fencing_retry_count=claimed_by_run[run_ca_id].context.retry_count,
            entity_domain="vendor",
            source_connection_id="ip_conn_src_1",
            source_entity_id="src_v_44",
            dest_connection_id="ip_conn_erp_ca",
            timeout=timedelta(minutes=30),
            existing_input_payload=claimed_by_run[run_ca_id].input_payload,
            now=now,
        )
    )
    assert park_us.is_ok and park_us.unwrap().was_parked is True
    assert park_ca.is_ok and park_ca.unwrap().was_parked is True

    # Upsert US mapping first: MUST wake ONLY run_us while run_ca stays WAITING!
    wake_us = await coordinator.upsert_gem_and_wake_waiters(
        UpsertGemAndWakeCommand(
            entity_map=GlobalEntityMap.create(
                tenant_id=tenant_id,
                trace_id="ip_trc_gem_v_us",
                entity_domain="vendor",
                canonical_id="canon_v44",
                source_connection_id="ip_conn_src_1",
                source_entity_id="src_v_44",
                dest_connection_id="ip_conn_erp_us",
                dest_entity_id="dest_us_88",
            ),
            now=now + timedelta(seconds=5),
        )
    )
    assert wake_us.is_ok
    assert len(wake_us.unwrap().woken_step_ids) == 1

    run_us_after_us = (
        await create_ip_workflow_uow(tenant_session).runs.get_by_id(tenant_id, run_us_id)
    ).unwrap()
    run_ca_after_us = (
        await create_ip_workflow_uow(tenant_session).runs.get_by_id(tenant_id, run_ca_id)
    ).unwrap()
    assert run_us_after_us.steps[HANDLER_NODE_KEY].status == StepStatus.READY
    assert run_ca_after_us.steps[HANDLER_NODE_KEY].status == StepStatus.WAITING

    # Upsert CA mapping second: wakes run_ca without colliding with US GEM row.
    wake_ca = await coordinator.upsert_gem_and_wake_waiters(
        UpsertGemAndWakeCommand(
            entity_map=GlobalEntityMap.create(
                tenant_id=tenant_id,
                trace_id="ip_trc_gem_v_ca",
                entity_domain="vendor",
                canonical_id="canon_v44",
                source_connection_id="ip_conn_src_1",
                source_entity_id="src_v_44",
                dest_connection_id="ip_conn_erp_ca",
                dest_entity_id="dest_ca_99",
            ),
            now=now + timedelta(seconds=6),
        )
    )
    assert wake_ca.is_ok
    assert len(wake_ca.unwrap().woken_step_ids) == 1

    gem_repo = SqlAlchemyGlobalEntityMapRepository(tenant_session)
    us_row = await gem_repo.get_by_source_and_dest(
        tenant_id, "vendor", "ip_conn_src_1", "src_v_44", "ip_conn_erp_us"
    )
    ca_row = await gem_repo.get_by_source_and_dest(
        tenant_id, "vendor", "ip_conn_src_1", "src_v_44", "ip_conn_erp_ca"
    )
    assert us_row is not None and us_row.dest_entity_id == "dest_us_88"
    assert ca_row is not None and ca_row.dest_entity_id == "dest_ca_99"

    run_ca_woken = (
        await create_ip_workflow_uow(tenant_session).runs.get_by_id(tenant_id, run_ca_id)
    ).unwrap()
    assert run_ca_woken.status == RunStatus.RUNNING
    assert run_ca_woken.steps[HANDLER_NODE_KEY].status == StepStatus.READY


@pytest.mark.asyncio
async def test_postgres_config_sync_persists_recursive_condition_with_connection_deltas(
    global_session: GlobalSession,
) -> None:
    tenant_id = f"t_cfg_{generate_id('t')[:8]}"
    conn_repo = SqlAlchemyConnectionRepository(global_session)
    policy_repo = SqlAlchemyConnectionPolicyRepository(global_session)
    stitch_repo = SqlAlchemyStitchRepository(global_session)

    conn = Connection(
        id=generate_id(IpIdPrefix.CONNECTION.value),
        tenant_id=tenant_id,
        app_id="generic_erp",
        name="ERP Prod",
        auth_type=AuthType.NO_AUTH,
        public_config={"base_url": "https://api.example.test"},
        connection_fingerprint=f"fp_{tenant_id}",
        status=ConnectionStatus.ACTIVE,
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )
    assert (await conn_repo.save(conn)).is_ok

    policy = ConnectionPolicy(
        id=generate_id(IpIdPrefix.CONNECTION_POLICY.value),
        tenant_id=tenant_id,
        connection_id=conn.id,
        max_concurrency=4,
    )
    await policy_repo.save(policy)

    recursive_cond = ConditionGroup(
        any=(
            ConditionGroup(
                all=(
                    FilterPredicate(field="status", op=FilterOperator.EQ, value="APPROVED"),
                    FilterPredicate(field="currency", op=FilterOperator.IN, value=["USD", "CAD"]),
                )
            ),
            ConditionGroup(
                not_=FilterPredicate(field="vendor_tier", op=FilterOperator.EQ, value="BLOCKED")
            ),
        )
    )
    tenant_stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=tenant_id,
        name="Tenant Stitch",
        canonical_event_type="erp.invoice.upserted",
        target_workflow_id="erp.sync_bill",
        target_connection_id=conn.id,
        condition=recursive_cond,
        linked_stitch_id="ip_stch_linked_1",
        is_active=True,
    )
    platform_stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=PLATFORM_TENANT_ID,
        name="Platform Blueprint",
        canonical_event_type="erp.invoice.upserted",
        target_workflow_id="erp.sync_bill",
        is_active=True,
    )
    await stitch_repo.save(tenant_stitch)
    await stitch_repo.save(platform_stitch)

    # Verify Stitch update preserves linked_stitch_id and recursive condition.
    tenant_stitch.update_metadata(name="Tenant Stitch v2")
    await stitch_repo.save(tenant_stitch)
    reloaded = await stitch_repo.get_by_id(tenant_id=tenant_id, stitch_id=tenant_stitch.id)
    assert reloaded is not None
    assert reloaded.linked_stitch_id == "ip_stch_linked_1"
    assert reloaded.condition == recursive_cond

    @asynccontextmanager
    async def _session_scope() -> AsyncGenerator[AsyncSession]:
        yield global_session

    changelog_repo = SqlAlchemyConfigChangelogRepository(
        _session_scope,
        shared_tenant_ids=(PLATFORM_TENANT_ID,),
    )
    provider = IpConfigCatalogProvider(
        session_factory=_session_scope,
        changelog_repo=changelog_repo,
        cp_uow_factory=create_ip_control_plane_uow,
    )
    snapshot = await provider.get_tenant_snapshot(tenant_id=tenant_id)
    entity_types = [e.entity_type for e in snapshot.entities]
    assert entity_types.index(IpConfigEntityType.CONNECTION.value) < entity_types.index(
        IpConfigEntityType.CONNECTION_POLICY.value
    )
    assert entity_types.index(IpConfigEntityType.CONNECTION.value) < entity_types.index(
        IpConfigEntityType.STITCH.value
    )

    stitch_entities = [
        e for e in snapshot.entities if e.entity_type == IpConfigEntityType.STITCH.value
    ]
    assert [e.entity_id for e in stitch_entities] == [tenant_stitch.id]
    assert stitch_entities[0].payload["condition"] == recursive_cond.to_dict()

    # Verify deltas include CONNECTION, CONNECTION_POLICY, and tenant STITCH — NEVER PLATFORM_TENANT_ID!
    deltas = await provider.get_deltas_since(
        tenant_id=tenant_id,
        since_cursor=ConfigCursor.zero(),
    )
    delta_types = {d.entity_type for d in deltas}
    assert IpConfigEntityType.CONNECTION.value in delta_types
    assert IpConfigEntityType.CONNECTION_POLICY.value in delta_types
    assert IpConfigEntityType.STITCH.value in delta_types
    assert all(d.tenant_id == tenant_id for d in deltas)


@pytest.mark.asyncio
async def test_postgres_stitch_target_connection_fk_restrict_prevents_delete(
    global_session: GlobalSession,
) -> None:
    tenant_id = f"t_fk_{generate_id('t')[:8]}"
    conn_repo = SqlAlchemyConnectionRepository(global_session)
    stitch_repo = SqlAlchemyStitchRepository(global_session)

    conn = Connection(
        id=generate_id(IpIdPrefix.CONNECTION.value),
        tenant_id=tenant_id,
        app_id="generic_erp",
        name="Bound ERP",
        auth_type=AuthType.NO_AUTH,
        public_config={},
        connection_fingerprint=f"fp_{tenant_id}",
        status=ConnectionStatus.ACTIVE,
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )
    assert (await conn_repo.save(conn)).is_ok

    stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=tenant_id,
        name="Bound Stitch",
        canonical_event_type="erp.vendor.upserted",
        target_workflow_id="erp.sync_vendor",
        target_connection_id=conn.id,
        is_active=True,
    )
    await stitch_repo.save(stitch)
    await global_session.flush()

    with pytest.raises(IntegrityError):
        await conn_repo.delete(conn)


@pytest.mark.asyncio
async def test_postgres_delete_connection_use_case_returns_409_for_bound_stitch(
    global_session: GlobalSession,
) -> None:
    tenant_id = f"t_del409_{generate_id('t')[:8]}"
    uow = create_ip_control_plane_uow(global_session)
    conn = Connection(
        id=generate_id(IpIdPrefix.CONNECTION.value),
        tenant_id=tenant_id,
        app_id="generic_erp",
        name="Bound ERP 409",
        auth_type=AuthType.NO_AUTH,
        public_config={},
        connection_fingerprint=f"fp_{tenant_id}",
        status=ConnectionStatus.ACTIVE,
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )
    stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=tenant_id,
        name="Bound Stitch 409",
        canonical_event_type="erp.vendor.upserted",
        target_workflow_id="erp.sync_vendor",
        target_connection_id=conn.id,
        is_active=True,
    )
    assert (await uow.connections.save(conn)).is_ok
    await uow.stitches.save(stitch)
    await global_session.flush()

    res = await DeleteConnectionUseCase(uow=uow).execute(
        DeleteConnectionCommand(connection_id=conn.id, tenant_id=tenant_id)
    )
    assert not res.success
    assert res.error is not None
    assert res.error.http_status == 409
    assert res.error.details["referencing_stitch_ids"] == [stitch.id]


@pytest.mark.asyncio
async def test_postgres_update_stitch_rejects_platform_blueprint_mutation(
    global_session: GlobalSession,
) -> None:
    tenant_id = f"t_bp_{generate_id('t')[:8]}"
    uow = create_ip_control_plane_uow(global_session)
    platform_stitch = Stitch(
        id=generate_id(IpIdPrefix.STITCH.value),
        tenant_id=PLATFORM_TENANT_ID,
        name="Immutable Blueprint",
        canonical_event_type="erp.invoice.upserted",
        target_workflow_id="erp.sync_bill",
        is_active=True,
    )
    await uow.stitches.save(platform_stitch)
    await global_session.flush()

    uc = UpdateStitchUseCase(stitch_catalog=InMemoryStitchCatalogRegistry(), uow=uow)
    res = await uc.execute(
        UpdateStitchCommand(
            tenant_id=tenant_id,
            stitch_id=platform_stitch.id,
            name="Hijacked Blueprint",
        )
    )
    assert res.is_err
    assert res.unwrap_err().http_status == 404


@pytest.mark.asyncio
async def test_postgres_gem_expire_timed_out_waits_marks_dependency_timeout(
    tenant_session: TenantSession,
) -> None:
    tenant_id = f"t_gexp_{generate_id('t')[:8]}"
    now = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)
    def_reg = InMemoryWorkflowDefinitionRegistry()
    handler_reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    assert handler_reg.register(
        HandlerSpec(
            id="erp.sync_bill_exp",
            name="Sync Bill Exp",
            description="Expires in PG",
            fn=_noop_handler,
        )
    ).is_ok

    def uow_factory() -> WorkflowUnitOfWorkPort:
        return create_ip_workflow_uow(tenant_session)

    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    start_run = StartRunUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    claim_steps = ClaimStepsUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )

    @asynccontextmanager
    async def _tx_scope() -> AsyncGenerator[GemWorkflowTransactionScope]:
        yield _PgGemTxScope(tenant_session)

    coordinator = GemDependencyCoordinator(
        tx_scope_factory=_tx_scope,
        match_resolver=match_resolver,
    )
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id=tenant_id,
                    workflow_id="erp.sync_bill_exp",
                    idempotency_key="bill_exp_1",
                    input_payload={"vendor_id": "v_missing"},
                    trace_id="ip_trc_exp",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )
    claimed = (
        (await claim_steps.execute(ClaimStepsCommand(worker_id="pg_w1", now=now)))
        .unwrap()
        .claimed_steps[0]
    )
    park = await coordinator.park_if_missing(
        ParkGemWaitCommand(
            tenant_id=tenant_id,
            run_id=run_id,
            node_key=HANDLER_NODE_KEY,
            fencing_retry_count=claimed.context.retry_count,
            entity_domain="vendor",
            source_connection_id="ip_conn_src",
            source_entity_id="v_missing",
            dest_connection_id="ip_conn_erp",
            timeout=timedelta(minutes=5),
            existing_input_payload=claimed.input_payload,
            now=now,
        )
    )
    assert park.is_ok and park.unwrap().was_parked is True

    sweep1 = await coordinator.expire_timed_out_waits(now=now + timedelta(minutes=6))
    assert sweep1.is_ok
    assert len(sweep1.unwrap()) == 1

    sweep2 = await coordinator.expire_timed_out_waits(now=now + timedelta(minutes=7))
    assert sweep2.is_ok
    assert sweep2.unwrap() == ()

    reloaded = (
        await create_ip_workflow_uow(tenant_session).runs.get_by_id(tenant_id, run_id)
    ).unwrap()
    assert reloaded.status == RunStatus.FAILED
    assert reloaded.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.DEPENDENCY_TIMEOUT.value
