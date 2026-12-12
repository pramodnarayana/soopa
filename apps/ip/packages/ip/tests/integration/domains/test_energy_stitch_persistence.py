"""Narrow PostgreSQL Integration Tests for Control Plane Stitch Persistence and Advisory Token Refresh Locks."""

from __future__ import annotations

import asyncio

import pytest
from database.testing import TransactionalTestRouter
from database.types import GlobalSession
from ip.engine.adapters.outbound.auth.token_refresh_lock import (
    SqlAlchemyTokenRefreshLockAdapter,
)
from ip.engine.adapters.outbound.database.models.control_plane import IpOutboxRecord
from ip.engine.application.use_cases.stitch import (
    ListStitchesQuery,
    ListStitchesUseCase,
    RegisterStitchCommand,
    RegisterStitchUseCase,
)
from ip.engine.bootstrap.container import Container, create_ip_control_plane_uow
from ip.engine.domain.enums import IpEventType
from ip.engine.domain.stitch.stitch import StitchStatus
from ip.solutions.bootstrap import configure_solution_container
from sqlalchemy import select

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_postgres_stitch_repository_persists_tenant_stitches_with_outbox_events(
    global_session: GlobalSession,
    seeded_ip_tenant: str,
) -> None:
    """Verifies Stitches persist in PostgreSQL (`ip.stitches`) and stage STITCH_REGISTERED outbox events."""
    container = configure_solution_container(Container())
    cp_uow = create_ip_control_plane_uow(global_session)

    reg_uc = RegisterStitchUseCase(
        uow=cp_uow,
        blueprint_registry=container.blueprint_registry(),
        catalog_registry=container.catalog_registry(),
    )
    reg_res = await reg_uc.execute(
        RegisterStitchCommand(
            tenant_id=seeded_ip_tenant,
            blueprint_id="energy.handle_outage_detected",
            name="PG Outage Stitch",
            bindings={},
            status=StitchStatus.DRAFT,
        )
    )
    assert reg_res.is_ok
    created = reg_res.unwrap()

    list_uc = ListStitchesUseCase(uow=create_ip_control_plane_uow(global_session))
    listed = await list_uc.execute(ListStitchesQuery(tenant_id=seeded_ip_tenant))
    assert any(s.id == created.id for s in listed)

    persisted = await cp_uow.stitches.get_by_id(
        tenant_id=seeded_ip_tenant,
        stitch_id=created.id,
    )
    assert persisted is not None
    assert persisted.blueprint_id == "energy.handle_outage_detected"
    assert persisted.status == StitchStatus.DRAFT

    cp_outbox_stmt = select(IpOutboxRecord).where(
        IpOutboxRecord.tenant_id == seeded_ip_tenant,
        IpOutboxRecord.event_type == IpEventType.STITCH_REGISTERED.value,
    )
    cp_outbox_rows = (await global_session.execute(cp_outbox_stmt)).scalars().all()
    assert any(r.payload.get("stitch_id") == created.id for r in cp_outbox_rows)


@pytest.mark.asyncio
async def test_postgres_stitch_repository_enforces_strict_tenant_isolation(
    global_session: GlobalSession,
    seeded_ip_tenant: str,
) -> None:
    """Verifies tenant Stitches are strictly isolated and invisible across tenants in PostgreSQL."""
    container = configure_solution_container(Container())
    cp_uow = create_ip_control_plane_uow(global_session)
    reg_uc = RegisterStitchUseCase(
        uow=cp_uow,
        blueprint_registry=container.blueprint_registry(),
        catalog_registry=container.catalog_registry(),
    )

    reg_res = await reg_uc.execute(
        RegisterStitchCommand(
            tenant_id=seeded_ip_tenant,
            blueprint_id="energy.handle_outage_detected",
            name="Isolated Tenant Stitch",
            bindings={},
            status=StitchStatus.DRAFT,
        )
    )
    assert reg_res.is_ok
    stitch_id = reg_res.unwrap().id

    other_lookup = await cp_uow.stitches.get_by_id(
        tenant_id="other_concrete_tenant_999",
        stitch_id=stitch_id,
    )
    assert other_lookup is None


@pytest.mark.asyncio
async def test_postgres_token_refresh_lock_adapter_serializes_concurrent_workers(
    transactional_router: TransactionalTestRouter,
) -> None:
    """Verifies SqlAlchemyTokenRefreshLockAdapter acquires PostgreSQL `pg_advisory_xact_lock`."""
    lock_adapter_1 = SqlAlchemyTokenRefreshLockAdapter(db_router=transactional_router)
    lock_adapter_2 = SqlAlchemyTokenRefreshLockAdapter(db_router=transactional_router)
    order: list[str] = []

    async def _worker(adapter: SqlAlchemyTokenRefreshLockAdapter, label: str) -> None:
        async with adapter.acquire("conn_energy_oauth_01"):
            order.append(f"{label}_enter")
            await asyncio.sleep(0.01)
            order.append(f"{label}_exit")

    await asyncio.gather(_worker(lock_adapter_1, "w1"), _worker(lock_adapter_2, "w2"))
    assert order in (
        ["w1_enter", "w1_exit", "w2_enter", "w2_exit"],
        ["w2_enter", "w2_exit", "w1_enter", "w1_exit"],
    )
