"""Narrow PostgreSQL Integration Tests for Energy Canonical Writers and Container Stitch Step Handlers."""

from __future__ import annotations

import inspect
from datetime import UTC, datetime

import pytest
from database.testing import TransactionalTestRouter
from database.types import GlobalSession, TenantSession
from dependency_injector import providers
from ip.engine.adapters.outbound.database.models.data_plane import IpDataPlaneOutboxRecord
from ip.engine.adapters.outbound.database.tenant_resolver import SqlAlchemyIpTenantResolver
from ip.engine.application.use_cases.normalization.bind_stream_transformation_use_case import (
    BindStreamTransformationCommand,
)
from ip.engine.application.use_cases.normalization.normalize_replica_record_use_case import (
    NormalizeReplicaRecordCommand,
)
from ip.engine.bootstrap.container import Container, create_ip_control_plane_uow
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import AuthType
from ip.engine.domain.normalization.enums import (
    NormalizationOutcome,
    TransformationMode,
)
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.solutions.bootstrap import (
    configure_solution_container,
    create_solution_data_plane_uow,
)
from ip.solutions.domains.energy.handlers import EnergyHandlerId, EnergyNotificationEvent
from ip.solutions.domains.energy.repository import SqlAlchemyEnergyDomainRepository
from notification.domain.constants import NotificationEventType
from orchestration.domain.handler import HandlerCompleted, HandlerExecutionScope
from sqlalchemy import select

pytestmark = pytest.mark.integration


def _configure_test_container(transactional_router: TransactionalTestRouter) -> Container:
    resolver = SqlAlchemyIpTenantResolver(transactional_router)
    container = configure_solution_container(Container())
    container.config.allow_private_ips.from_value(True)
    container.db_router.override(providers.Object(transactional_router))
    container.tenant_resolver.override(providers.Object(resolver))
    return container


@pytest.mark.asyncio
async def test_energy_canonical_writers_back_patch_out_of_order_service_point_references(
    global_session: GlobalSession,
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies Container wires Energy canonical writers (`mdm_meter_readings`, `mdm_service_points`)
    against PostgreSQL, including out-of-order reference back-patching.
    """
    container = _configure_test_container(transactional_router)
    cp_uow = create_ip_control_plane_uow(global_session)
    dp_uow = create_solution_data_plane_uow(tenant_session)
    now = datetime.now(UTC)
    conn_id = "ip_conn_itron_energy_01"

    conn = Connection(
        id=conn_id,
        tenant_id=seeded_ip_tenant,
        app_id="itron_mdm",
        name="Itron Smart Grid MDM",
        auth_type=AuthType.BEARER_TOKEN,
        public_config={"base_url": "https://api.itron.example.com"},
        encrypted_credentials=b"enc",
        connection_fingerprint="fp_energy_001",
        created_at=now.isoformat(),
        updated_at=now.isoformat(),
    )
    await cp_uow.connections.save(conn)
    await cp_uow.commit()

    bind_uc = container.bind_stream_transformation_use_case(control_plane_uow=cp_uow)
    res_bind_reading = await bind_uc.execute(
        BindStreamTransformationCommand(
            tenant_id=seeded_ip_tenant,
            connection_id=conn_id,
            stream="meter_readings",
            transformation_id="energy.ami_meter_reading",
            transformation_version=2,
            mode=TransformationMode.ACTIVE,
        )
    )
    assert res_bind_reading.is_ok

    res_bind_sp = await bind_uc.execute(
        BindStreamTransformationCommand(
            tenant_id=seeded_ip_tenant,
            connection_id=conn_id,
            stream="service_points",
            transformation_id="energy.ami_service_point",
            transformation_version=1,
            mode=TransformationMode.ACTIVE,
        )
    )
    assert res_bind_sp.is_ok

    reading_rep = ReplicaRecord.create(
        tenant_id=seeded_ip_tenant,
        connection_id=conn_id,
        stream="meter_readings",
        record_key="MTR-700:2026-10-27T12:00:00Z",
        data={
            "meter_serial": "MTR-700",
            "service_point_id": "SP-ERCOT-700",
            "timestamp": "2026-10-27T12:00:00Z",
            "interval_minutes": 15,
            "kwh_delivered": 32.5,
            "kwh_received": 1.5,
            "voltage_avg": 240.8,
            "quality": "VALIDATED",
        },
        cursor_value="2026-10-27T12:00:00Z",
        source_inbound_record_id="ip_inb_energy_700",
        trace_id="ip_trc_energy_700",
        correlation_id="MTR-700",
    )
    await dp_uow.replica_records.save(reading_rep)
    await dp_uow.commit()

    norm_uc = container.normalize_replica_record_use_case(control_plane_uow=cp_uow)
    norm_reading_res = await norm_uc.execute(
        NormalizeReplicaRecordCommand(
            tenant_id=seeded_ip_tenant,
            connection_id=conn_id,
            stream="meter_readings",
            replica_record_id=reading_rep.id,
            replica_version=reading_rep.version,
            trace_id="ip_trc_energy_700",
            correlation_id="MTR-700",
        )
    )
    assert norm_reading_res.is_ok
    assert norm_reading_res.unwrap().outcome is NormalizationOutcome.NORMALIZED

    energy_repo = SqlAlchemyEnergyDomainRepository(tenant_session)
    readings = await energy_repo.list_readings_by_meter(seeded_ip_tenant, "MTR-700")
    assert len(readings) == 1
    assert readings[0].kwh_delivered == 32.5
    assert readings[0].voltage_avg == 240.8
    assert readings[0].service_point_id == "SP-ERCOT-700"
    assert readings[0].transformation_id == "energy.ami_meter_reading"
    assert readings[0].transformation_version == 2

    sp_rep = ReplicaRecord.create(
        tenant_id=seeded_ip_tenant,
        connection_id=conn_id,
        stream="service_points",
        record_key="SP-ERCOT-700",
        data={
            "service_point_id": "SP-ERCOT-700",
            "meter_id": "MTR-700",
            "customer_id": "CUST-700",
            "address": "700 Grid Substation Way",
            "status": "ACTIVE",
        },
        cursor_value="2026-10-27T12:01:00Z",
        source_inbound_record_id="ip_inb_sp_700",
        trace_id="ip_trc_sp_700",
        correlation_id="SP-ERCOT-700",
    )
    await dp_uow.replica_records.save(sp_rep)
    await dp_uow.commit()

    norm_sp_res = await norm_uc.execute(
        NormalizeReplicaRecordCommand(
            tenant_id=seeded_ip_tenant,
            connection_id=conn_id,
            stream="service_points",
            replica_record_id=sp_rep.id,
            replica_version=sp_rep.version,
            trace_id="ip_trc_sp_700",
            correlation_id="SP-ERCOT-700",
        )
    )
    assert norm_sp_res.is_ok
    sp_outcome = norm_sp_res.unwrap()
    assert sp_outcome.outcome is NormalizationOutcome.NORMALIZED
    assert sp_outcome.resolved_references_count == 1

    saved_sp = await energy_repo.get_service_point_by_external_id(seeded_ip_tenant, "SP-ERCOT-700")
    assert saved_sp is not None
    assert saved_sp.meter_serial_number == "MTR-700"
    assert saved_sp.transformation_id == "energy.ami_service_point"
    assert saved_sp.transformation_version == 1

    updated_readings = await energy_repo.list_readings_by_meter(seeded_ip_tenant, "MTR-700")
    assert len(updated_readings) == 1
    assert updated_readings[0].service_point_id == saved_sp.id


@pytest.mark.asyncio
async def test_energy_container_executes_registered_job_handlers(
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies Container registers and executes Energy Job Handlers against real PostgreSQL."""
    container = _configure_test_container(transactional_router)
    dp_uow = create_solution_data_plane_uow(tenant_session)
    conn_id = "ip_conn_itron_energy_02"

    sp_rep = ReplicaRecord.create(
        tenant_id=seeded_ip_tenant,
        connection_id=conn_id,
        stream="service_points",
        record_key="MTR-701",
        data={
            "service_point_id": "SP-ERCOT-701",
            "meter_id": "MTR-701",
            "customer_id": "CUST-701",
        },
        cursor_value="2026-10-27T12:01:00Z",
        source_inbound_record_id="ip_inb_sp_701",
        trace_id="ip_trc_sp_701",
        correlation_id="SP-ERCOT-701",
    )
    await dp_uow.replica_records.save(sp_rep)
    await dp_uow.commit()

    job_reg = container.job_handler_registry()
    outage_handler_res = job_reg.get(EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value)
    assert outage_handler_res.is_ok

    scope = HandlerExecutionScope(
        tenant_id=seeded_ip_tenant,
        run_id="wfr_energy_01",
        step_run_id="wfs_energy_01",
        handler_id=EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
        retry_count=0,
        trace_id="ip_trc_sp_701",
        correlation_id="MTR-701",
        resource_scope_id=conn_id,
    )
    raw_outcome = outage_handler_res.unwrap().fn(
        {
            "outage_id": "out_701",
            "meter_serial_number": "MTR-701",
            "detected_at": "2026-10-27T12:05:00Z",
            "severity": "CRITICAL",
            "escalation_delay_hours": 4,
        },
        scope,
    )
    outcome = await raw_outcome if inspect.isawaitable(raw_outcome) else raw_outcome
    assert isinstance(outcome, HandlerCompleted)
    meta = outcome.output["metadata"]
    assert isinstance(meta, dict)
    assert meta["outage_id"] == "out_701"
    assert isinstance(meta["escalation_job_id"], str)

    outbox_stmt = select(IpDataPlaneOutboxRecord).where(
        IpDataPlaneOutboxRecord.tenant_id == seeded_ip_tenant,
        IpDataPlaneOutboxRecord.event_type == NotificationEventType.NOTIFICATION_TRIGGERED.value,
    )
    outbox_rows = (await tenant_session.execute(outbox_stmt)).scalars().all()
    assert len(outbox_rows) == 1
    inner_payload = outbox_rows[0].payload.get("payload")
    assert isinstance(inner_payload, dict)
    assert inner_payload["notification_type"] == EnergyNotificationEvent.OUTAGE_OPENED.value
    notif_data = inner_payload["notification_data"]
    assert isinstance(notif_data, dict)
    assert notif_data["service_point_id"] == "SP-ERCOT-701"
