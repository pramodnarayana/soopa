"""Phase 2 Narrow PostgreSQL Integration Tests for Energy Hub-and-Spoke Plain Sync Handlers."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest
from database.testing import TransactionalTestRouter
from database.types import TenantSession
from ip.engine.adapters.outbound.database.data_plane.entity_map_repository import (
    SqlAlchemyGlobalEntityMapRepository,
)
from ip.engine.adapters.outbound.database.data_plane.stitch_routing_decision_repository import (
    SqlAlchemyStitchRoutingDecisionRepository,
)
from ip.engine.adapters.outbound.database.data_plane.tenant_lookup_adapters import (
    TenantAwareNotificationOutboxAdapter,
    TenantAwareReplicaLookupAdapter,
)
from ip.engine.adapters.outbound.database.models.data_plane import (
    IpDataPlaneOutboxRecord,
    StitchRoutingDecisionModel,
)
from ip.engine.adapters.outbound.database.tenant_resolver import SqlAlchemyIpTenantResolver
from ip.engine.adapters.outbound.stitches.ip_handler_ports_adapter import (
    create_ip_handler_ports_factory,
)
from ip.engine.adapters.outbound.stitches.ip_handler_registry import IpHandlerRegistry
from ip.engine.adapters.outbound.stitches.stitch_adapters import (
    IpStitchCanonicalDispatcherAdapter,
    IpStitchWorkerTickAdapter,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.adapters.outbound.stitches.sync_port_bridge import (
    AsyncHttpClientPort,
    AsyncKafkaProducerPort,
)
from ip.engine.application.use_cases.stitch.dispatch_canonical_event_to_stitches_use_case import (
    DispatchCanonicalEventToStitchesCommand,
)
from ip.engine.application.worker_ports import ExecuteStitchWorkerTickCommand
from ip.engine.bootstrap.container import (
    create_ip_tenant_uow_provider,
    create_ip_tenant_workflow_uow_resolver,
    create_ip_workflow_uow,
)
from ip.engine.domain.replication.replica_record import ReplicaRecord
from ip.engine.domain.stitch.filter_predicate import (
    ConditionGroup,
    FilterOperator,
    FilterPredicate,
)
from ip.engine.domain.stitch.routing_decision import StitchRoutingOutcome
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus
from ip.engine.ports.outbound.handler_ports import DeliveryResult
from ip.solutions.bootstrap import create_solution_data_plane_uow
from ip.solutions.domains.energy.canonical import EnergyEntityType
from ip.solutions.domains.energy.handlers import (
    DEFAULT_MDM_KAFKA_TOPIC,
    EnergyEventType,
    EnergyHandlerId,
    EnergyNotificationEvent,
    OutageStatus,
    register_energy_handlers,
)
from notification.domain.constants import NotificationEventType
from orchestration.adapters.outbound.database.models import WorkflowRunModel
from orchestration.application.services import (
    InMemoryHandlerRegistry,
    InMemoryWorkflowDefinitionRegistry,
    WorkflowStepSchedulerService,
)
from orchestration.application.use_cases import (
    ClaimStepsCommand,
    ClaimStepsUseCase,
    ResolveMatchConditionsUseCase,
)
from orchestration.domain.constants import RunStatus
from seedwork.domain.types import JsonDict
from sqlalchemy import select

pytestmark = pytest.mark.integration


class _RecordingAsyncHttpClient(AsyncHttpClientPort):
    def __init__(
        self,
        sink: list[JsonDict],
        *,
        responses: Sequence[DeliveryResult] | None = None,
    ) -> None:
        self._sink = sink
        self._responses = list(responses or ())

    def _next_result(self, default_external_id: str) -> DeliveryResult:
        if self._responses:
            return self._responses.pop(0)
        return DeliveryResult(external_id=default_external_id, status_code=200)

    async def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult:
        _ = response_id_path
        self._sink.append({"method": "POST", "path": path, "body": dict(body)})
        return self._next_result(f"ext_{len(self._sink)}")

    async def send(self, request: JsonDict) -> DeliveryResult:
        self._sink.append(dict(request))
        return self._next_result(f"hes_job_{len(self._sink)}")


class _RecordingAsyncKafkaProducer(AsyncKafkaProducerPort):
    def __init__(self, sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]]) -> None:
        self._sink = sink

    async def publish_batch(
        self,
        *,
        topic: str,
        partition_key_field: str,
        records: Sequence[JsonDict],
        headers: JsonDict | None = None,
    ) -> DeliveryResult:
        self._sink.append((topic, partition_key_field, tuple(records), dict(headers or {})))
        return DeliveryResult(
            status_code=200,
            metadata={"published_count": len(records), "topic": topic},
        )


def _build_pg_energy_runtime(
    *,
    transactional_router: TransactionalTestRouter,
    http_sink: list[JsonDict],
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]],
    http_responses: list[DeliveryResult] | None = None,
) -> tuple[
    InMemoryStitchCatalogRegistry,
    IpStitchCanonicalDispatcherAdapter,
    IpStitchWorkerTickAdapter,
    InMemoryWorkflowDefinitionRegistry,
]:
    resolver = SqlAlchemyIpTenantResolver(db_router=transactional_router)
    dp_uow_provider = create_ip_tenant_uow_provider(
        resolver=resolver,
        db_router=transactional_router,
    )
    def_registry = InMemoryWorkflowDefinitionRegistry()
    base_handler_registry = InMemoryHandlerRegistry(definition_registry=def_registry)
    shared_http = _RecordingAsyncHttpClient(http_sink, responses=http_responses)
    ports_factory = create_ip_handler_ports_factory(
        definition_registry=def_registry,
        uow_factory_resolver=create_ip_tenant_workflow_uow_resolver(
            db_router=transactional_router,
            dp_uow_provider=dp_uow_provider,
        ),
        dp_uow_provider=dp_uow_provider,
        replica_lookup=TenantAwareReplicaLookupAdapter(dp_uow_provider),
        notification_outbox=TenantAwareNotificationOutboxAdapter(dp_uow_provider),
        http_client_factory=lambda _scope: shared_http,
        kafka_producer_factory=lambda _scope: _RecordingAsyncKafkaProducer(kafka_sink),
    )
    ip_registry = IpHandlerRegistry(registry=base_handler_registry, ports_factory=ports_factory)
    register_energy_handlers(ip_registry)

    catalog = InMemoryStitchCatalogRegistry()
    dispatcher = IpStitchCanonicalDispatcherAdapter(
        db_router=transactional_router,
        dp_uow_provider=dp_uow_provider,
        stitch_catalog=catalog,
        definition_registry=def_registry,
        workflow_uow_factory=create_ip_workflow_uow,
        routing_decision_repo_factory=SqlAlchemyStitchRoutingDecisionRepository,
    )
    worker_tick = IpStitchWorkerTickAdapter(
        db_router=transactional_router,
        definition_registry=def_registry,
        job_handler_registry=base_handler_registry,
        workflow_uow_factory=create_ip_workflow_uow,
        entity_map_repo_factory=SqlAlchemyGlobalEntityMapRepository,
    )
    return catalog, dispatcher, worker_tick, def_registry


def _extract_notification_events(
    records: Sequence[IpDataPlaneOutboxRecord],
) -> list[tuple[str, JsonDict]]:
    extracted: list[tuple[str, JsonDict]] = []
    for rec in records:
        if rec.event_type != NotificationEventType.NOTIFICATION_TRIGGERED.value:
            continue
        inner = rec.payload.get("payload")
        if isinstance(inner, dict):
            notif_type = inner.get("notification_type")
            notif_data = inner.get("notification_data")
            if isinstance(notif_type, str) and isinstance(notif_data, dict):
                extracted.append((notif_type, notif_data))
    return extracted


@pytest.mark.asyncio
async def test_postgres_energy_mdm_hes_extract_fans_out_across_three_vendors(
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies MDM extract Stitch fans out 2 days x 3 explicit HES vendors into 6 durable child jobs in PG."""
    http_sink: list[JsonDict] = []
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []
    catalog, dispatcher, worker_tick, _ = _build_pg_energy_runtime(
        transactional_router=transactional_router,
        http_sink=http_sink,
        kafka_sink=kafka_sink,
    )
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_mdm_hes_extract",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.MDM_HES_EXTRACT.value,
            canonical_event_type=EnergyEventType.COMMAND_MDM_HES_EXTRACT.value,
            bindings={
                "mdm": ("ip_conn_mdm_01",),
                "hes_sources": ("ip_conn_001", "ip_conn_002", "ip_conn_003"),
            },
            idempotency_key_field="correlation_id",
            status=StitchStatus.ACTIVE,
        )
    )

    now = datetime.now(UTC)
    disp_res = await dispatcher.execute(
        DispatchCanonicalEventToStitchesCommand(
            tenant_id=seeded_ip_tenant,
            canonical_event_type=EnergyEventType.COMMAND_MDM_HES_EXTRACT.value,
            event_id="evt_mdm_01",
            payload={
                "correlation_id": "corr_pg_mdm_01",
                "hes_targets": [
                    {"connection_id": "ip_conn_001", "vendor": "itron"},
                    {"connection_id": "ip_conn_002", "vendor": "landis"},
                    {"connection_id": "ip_conn_003", "vendor": "siemens"},
                ],
                "start_time": "2026-05-01T00:00:00Z",
                "end_time": "2026-05-03T00:00:00Z",
                "meter_ids": ["MTR-100", "MTR-200"],
            },
            trace_id="tr_pg_mdm_01",
            correlation_id="corr_pg_mdm_01",
            now=now,
        )
    )
    assert disp_res.is_ok
    assert len(disp_res.unwrap().started_run_ids) == 1

    tick_1 = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(worker_id="w_pg_1", free_slots=10, now=now)
    )
    assert tick_1.is_ok
    assert len(tick_1.unwrap().completed_step_ids) == 1

    tick_2 = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="w_pg_1",
            free_slots=20,
            now=datetime.now(UTC) + timedelta(seconds=5),
        )
    )
    assert tick_2.is_ok
    assert len(tick_2.unwrap().completed_step_ids) == 6
    assert len(http_sink) == 6

    dispatched_paths = {str(req["path"]) for req in http_sink}
    assert dispatched_paths == {
        "/AsynchronousCollection/v1/Extract",
        "/api/v2/meter-readings/query",
        "/energyip/api/v1/meter-readings/intervals",
    }

    runs = (
        (
            await tenant_session.execute(
                select(WorkflowRunModel).where(
                    WorkflowRunModel.tenant_id == seeded_ip_tenant,
                    WorkflowRunModel.correlation_id == "corr_pg_mdm_01",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(runs) == 7
    assert all(r.status == RunStatus.SUCCEEDED.value for r in runs)


@pytest.mark.asyncio
async def test_postgres_energy_intervals_condition_filters_then_publishes_to_kafka(
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies valid_count > 0 filters empty batches in PG and streams valid batches to Kafka."""
    http_sink: list[JsonDict] = []
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []
    catalog, dispatcher, worker_tick, _ = _build_pg_energy_runtime(
        transactional_router=transactional_router,
        http_sink=http_sink,
        kafka_sink=kafka_sink,
    )
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_intervals_kafka",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.DELIVER_GEAR2_BATCH_TO_MDM.value,
            canonical_event_type="ip.interval_batch.processed",
            bindings={"mdm": ("ip_conn_kafka_mdm",)},
            condition=ConditionGroup(
                all=(FilterPredicate(field="valid_count", op=FilterOperator.GT, value=0),)
            ),
            idempotency_key_field="correlation_id",
            status=StitchStatus.ACTIVE,
        )
    )

    now = datetime.now(UTC)
    filtered_res = await dispatcher.execute(
        DispatchCanonicalEventToStitchesCommand(
            tenant_id=seeded_ip_tenant,
            canonical_event_type="ip.interval_batch.processed",
            event_id="evt_empty_batch",
            payload={
                "correlation_id": "corr_empty_batch",
                "source_app": "itron_openway_ami",
                "valid_count": 0,
                "records": [],
            },
            trace_id="tr_empty_batch",
            now=now,
        )
    )
    assert filtered_res.is_ok
    assert filtered_res.unwrap().started_run_ids == ()
    assert filtered_res.unwrap().filtered_stitch_ids == ("ip_stch_pg_intervals_kafka",)

    matched_res = await dispatcher.execute(
        DispatchCanonicalEventToStitchesCommand(
            tenant_id=seeded_ip_tenant,
            canonical_event_type="ip.interval_batch.processed",
            event_id="evt_valid_batch",
            payload={
                "correlation_id": "corr_valid_batch",
                "source_app": "landis_gyr_ami",
                "valid_count": 2,
                "records": [
                    {"meter_id": "MTR-1", "kwh": 2.1},
                    {"meter_id": "MTR-2", "kwh": 3.4},
                ],
            },
            trace_id="tr_valid_batch",
            now=now,
        )
    )
    assert matched_res.is_ok
    assert len(matched_res.unwrap().started_run_ids) == 1

    tick_res = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(worker_id="w_pg_2", free_slots=10, now=now)
    )
    assert tick_res.is_ok
    assert len(tick_res.unwrap().completed_step_ids) == 1
    assert len(kafka_sink) == 1
    topic, partition_key_field, records, headers = kafka_sink[0]
    assert topic == DEFAULT_MDM_KAFKA_TOPIC
    assert partition_key_field == "meter_id"
    assert len(records) == 2
    assert headers["source_hes"] == "landis_gyr_ami"

    decisions = (
        (
            await tenant_session.execute(
                select(StitchRoutingDecisionModel).where(
                    StitchRoutingDecisionModel.tenant_id == seeded_ip_tenant,
                    StitchRoutingDecisionModel.stitch_id == "ip_stch_pg_intervals_kafka",
                )
            )
        )
        .scalars()
        .all()
    )
    outcomes = {d.outcome for d in decisions}
    assert outcomes == {StitchRoutingOutcome.FILTERED.value, StitchRoutingOutcome.MATCHED.value}


@pytest.mark.asyncio
async def test_postgres_energy_outage_restored_handler_suppresses_delayed_escalation(
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Proves OUTAGE_DETECTED -> OUTAGE_RESTORED -> CHECK_OUTAGE_ESCALATION end-to-end with zero manual seeding."""
    http_sink: list[JsonDict] = []
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []
    catalog, dispatcher, worker_tick, _ = _build_pg_energy_runtime(
        transactional_router=transactional_router,
        http_sink=http_sink,
        kafka_sink=kafka_sink,
    )
    conn_id = "ip_conn_outage_ami"
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_outage_detected",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
            canonical_event_type=EnergyEventType.OUTAGE_DETECTED.value,
            bindings={"source": (conn_id,)},
            idempotency_key_field="outage_id",
            status=StitchStatus.ACTIVE,
        )
    )
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_outage_restored",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.HANDLE_OUTAGE_RESTORED.value,
            canonical_event_type=EnergyEventType.OUTAGE_RESTORED.value,
            bindings={"source": (conn_id,)},
            idempotency_key_field="outage_id",
            status=StitchStatus.ACTIVE,
        )
    )

    dp_uow = create_solution_data_plane_uow(tenant_session)
    await dp_uow.replica_records.save(
        ReplicaRecord.create(
            tenant_id=seeded_ip_tenant,
            connection_id=conn_id,
            stream="service_points",
            record_key="MTR-OUT-1",
            data={"service_point_id": "SP-OUT-1"},
            cursor_value="2026-05-01T10:00:00Z",
            source_inbound_record_id="ip_inb_out_sp_1",
            trace_id="tr_out_1",
        )
    )
    await dp_uow.commit()

    now = datetime.now(UTC)
    assert (
        await dispatcher.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=seeded_ip_tenant,
                canonical_event_type=EnergyEventType.OUTAGE_DETECTED.value,
                event_id="evt_out_1",
                payload={
                    "outage_id": "out_pg_skip_1",
                    "meter_serial_number": "MTR-OUT-1",
                    "detected_at": "2026-05-01T10:00:00Z",
                    "severity": "CRITICAL",
                    "escalation_delay_hours": 4,
                },
                trace_id="tr_out_1",
                now=now,
            )
        )
    ).is_ok

    tick_1 = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(worker_id="w_pg_out", free_slots=5, now=now)
    )
    assert tick_1.is_ok
    assert len(tick_1.unwrap().completed_step_ids) == 1

    # At +1h the 4h delayed escalation check must NOT be claimed yet.
    early_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="w_pg_out",
            free_slots=5,
            now=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    assert early_tick.is_ok
    assert early_tick.unwrap().completed_step_ids == ()

    # Meter restores before 4h -> dispatch OUTAGE_RESTORED handler (authoritatively persists RESTORED).
    restore_time = datetime.now(UTC) + timedelta(hours=1, minutes=30)
    assert (
        await dispatcher.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=seeded_ip_tenant,
                canonical_event_type=EnergyEventType.OUTAGE_RESTORED.value,
                event_id="evt_out_restored_1",
                payload={
                    "outage_id": "out_pg_skip_1",
                    "meter_serial_number": "MTR-OUT-1",
                    "restored_at": "2026-05-01T11:30:00Z",
                },
                trace_id="tr_out_1",
                now=restore_time,
            )
        )
    ).is_ok
    restore_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(worker_id="w_pg_out", free_slots=5, now=restore_time)
    )
    assert restore_tick.is_ok
    assert len(restore_tick.unwrap().completed_step_ids) == 1

    # Verify RESTORED snapshot was persisted in PG replica_records.
    restored_rec = await dp_uow.replica_records.get_latest_by_stream_key(
        tenant_id=seeded_ip_tenant,
        stream="outages",
        record_key="out_pg_skip_1",
    )
    assert restored_rec is not None
    assert restored_rec.data["status"] == OutageStatus.RESTORED.value

    # At +4h1m the delayed escalation runs and skips cleanly without emitting escalation alert.
    due_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="w_pg_out",
            free_slots=5,
            now=datetime.now(UTC) + timedelta(hours=4, minutes=1),
        )
    )
    assert due_tick.is_ok
    assert len(due_tick.unwrap().completed_step_ids) == 1

    outbox_rows = (
        (
            await tenant_session.execute(
                select(IpDataPlaneOutboxRecord).where(
                    IpDataPlaneOutboxRecord.tenant_id == seeded_ip_tenant,
                )
            )
        )
        .scalars()
        .all()
    )
    notif_events = _extract_notification_events(outbox_rows)
    notif_types = [nt for nt, _ in notif_events]
    assert EnergyNotificationEvent.OUTAGE_OPENED.value in notif_types
    assert EnergyNotificationEvent.OUTAGE_RESTORED.value in notif_types
    assert EnergyNotificationEvent.OUTAGE_ESCALATED.value not in notif_types


@pytest.mark.asyncio
async def test_postgres_energy_outage_delayed_escalation_alerts_when_open(
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies durable 4h delayed outage escalation emits Stage-1 notification.triggered when open."""
    http_sink: list[JsonDict] = []
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []
    catalog, dispatcher, worker_tick, _ = _build_pg_energy_runtime(
        transactional_router=transactional_router,
        http_sink=http_sink,
        kafka_sink=kafka_sink,
    )
    conn_id = "ip_conn_outage_ami_open"
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_outage_open",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.HANDLE_OUTAGE_DETECTED.value,
            canonical_event_type=EnergyEventType.OUTAGE_DETECTED.value,
            bindings={"source": (conn_id,)},
            idempotency_key_field="outage_id",
            status=StitchStatus.ACTIVE,
        )
    )

    now = datetime.now(UTC)
    assert (
        await dispatcher.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=seeded_ip_tenant,
                canonical_event_type=EnergyEventType.OUTAGE_DETECTED.value,
                event_id="evt_out_open_1",
                payload={
                    "outage_id": "out_pg_open_1",
                    "meter_serial_number": "MTR-OPEN-1",
                    "detected_at": "2026-05-01T10:00:00Z",
                    "severity": "CRITICAL",
                    "escalation_delay_hours": 4,
                },
                trace_id="tr_out_open_1",
                now=now,
            )
        )
    ).is_ok

    tick_1 = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(worker_id="w_pg_open", free_slots=5, now=now)
    )
    assert tick_1.is_ok
    assert len(tick_1.unwrap().completed_step_ids) == 1

    due_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="w_pg_open",
            free_slots=5,
            now=datetime.now(UTC) + timedelta(hours=4, minutes=1),
        )
    )
    assert due_tick.is_ok
    assert len(due_tick.unwrap().completed_step_ids) == 1

    outbox_rows = (
        (
            await tenant_session.execute(
                select(IpDataPlaneOutboxRecord).where(
                    IpDataPlaneOutboxRecord.tenant_id == seeded_ip_tenant,
                    IpDataPlaneOutboxRecord.event_type
                    == NotificationEventType.NOTIFICATION_TRIGGERED.value,
                )
            )
        )
        .scalars()
        .all()
    )
    escalations = [
        data
        for nt, data in _extract_notification_events(outbox_rows)
        if nt == EnergyNotificationEvent.OUTAGE_ESCALATED.value
    ]
    assert len(escalations) == 1
    assert escalations[0]["outage_id"] == "out_pg_open_1"


@pytest.mark.asyncio
async def test_postgres_energy_meter_reading_erp_sync_enriches_service_point(
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies MDM_METER_READING Stitch enriches service_point_id from PG replicas and upserts ERP."""
    http_sink: list[JsonDict] = []
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []
    catalog, dispatcher, worker_tick, _ = _build_pg_energy_runtime(
        transactional_router=transactional_router,
        http_sink=http_sink,
        kafka_sink=kafka_sink,
    )
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_reading_erp",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.SYNC_METER_READING_ERP.value,
            canonical_event_type=EnergyEntityType.MDM_METER_READING.value,
            bindings={"destination": ("ip_conn_erp_sap",)},
            status=StitchStatus.ACTIVE,
        )
    )

    dp_uow = create_solution_data_plane_uow(tenant_session)
    await dp_uow.replica_records.save(
        ReplicaRecord.create(
            tenant_id=seeded_ip_tenant,
            connection_id="ip_conn_cis_source",
            stream="service_points",
            record_key="MTR-ERP-1",
            data={"service_point_id": "SP-ERP-999"},
            cursor_value="2026-05-01T12:00:00Z",
            source_inbound_record_id="ip_inb_sp_erp_1",
            trace_id="tr_erp_1",
        )
    )
    await dp_uow.commit()

    now = datetime.now(UTC)
    assert (
        await dispatcher.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=seeded_ip_tenant,
                canonical_event_type=EnergyEntityType.MDM_METER_READING.value,
                event_id="evt_reading_1",
                payload={
                    "meter_serial_number": "MTR-ERP-1",
                    "reading_timestamp": "2026-05-01T12:00:00Z",
                    "kwh_delivered": 14.5,
                },
                trace_id="tr_erp_1",
                now=now,
            )
        )
    ).is_ok

    tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(worker_id="w_pg_erp", free_slots=5, now=now)
    )
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 1
    assert len(http_sink) == 1
    assert http_sink[0]["path"] == "/meter-readings"
    body = http_sink[0]["body"]
    assert isinstance(body, dict)
    assert body["service_point_id"] == "SP-ERP-999"
    assert body["kwh_delivered"] == 14.5


@pytest.mark.asyncio
async def test_postgres_energy_dispatch_hes_slice_retries_on_429_then_succeeds(
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies 429 with Retry-After requeues durably in PG and succeeds on retry once due."""
    http_sink: list[JsonDict] = []
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []
    catalog, dispatcher, worker_tick, _ = _build_pg_energy_runtime(
        transactional_router=transactional_router,
        http_sink=http_sink,
        kafka_sink=kafka_sink,
        http_responses=[
            DeliveryResult(status_code=429, retry_after=timedelta(seconds=20)),
            DeliveryResult(external_id="hes_ok_after_429", status_code=200),
        ],
    )
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_slice_429",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
            canonical_event_type="command.single_hes_slice",
            bindings={"hes_sources": ("ip_conn_itron_1",)},
            status=StitchStatus.ACTIVE,
        )
    )

    now = datetime.now(UTC)
    assert (
        await dispatcher.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=seeded_ip_tenant,
                canonical_event_type="command.single_hes_slice",
                event_id="evt_slice_429",
                payload={
                    "correlation_id": "corr_429",
                    "hes_connection": "ip_conn_itron_1",
                    "vendor": "itron",
                    "slice_start": "2026-05-01T00:00:00Z",
                    "slice_end": "2026-05-02T00:00:00Z",
                },
                trace_id="tr_429",
                now=now,
            )
        )
    ).is_ok

    tick_1 = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(worker_id="w_pg_429", free_slots=5, now=now)
    )
    assert tick_1.is_ok
    assert len(tick_1.unwrap().failed_or_retried_step_ids) == 1
    assert tick_1.unwrap().completed_step_ids == ()

    # Too early (+5s < 20s Retry-After).
    early_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="w_pg_429", free_slots=5, now=now + timedelta(seconds=5)
        )
    )
    assert early_tick.is_ok
    assert early_tick.unwrap().completed_step_ids == ()

    # After Retry-After (+25s) -> succeeds cleanly.
    retry_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="w_pg_429", free_slots=5, now=now + timedelta(seconds=25)
        )
    )
    assert retry_tick.is_ok
    assert len(retry_tick.unwrap().completed_step_ids) == 1
    assert len(http_sink) == 2


@pytest.mark.asyncio
async def test_postgres_worker_tick_reaps_expired_lease_for_recovery(
    tenant_session: TenantSession,
    transactional_router: TransactionalTestRouter,
    seeded_ip_tenant: str,
) -> None:
    """Verifies IpStitchWorkerTickAdapter reaps an abandoned worker's expired lease and completes the job."""
    http_sink: list[JsonDict] = []
    kafka_sink: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []
    catalog, dispatcher, worker_tick, def_registry = _build_pg_energy_runtime(
        transactional_router=transactional_router,
        http_sink=http_sink,
        kafka_sink=kafka_sink,
    )
    catalog.register_stitch(
        Stitch(
            id="ip_stch_pg_reap",
            tenant_id=seeded_ip_tenant,
            blueprint_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
            canonical_event_type="command.reap_test_slice",
            bindings={"hes_sources": ("ip_conn_itron_1",)},
            status=StitchStatus.ACTIVE,
        )
    )

    now = datetime.now(UTC)
    assert (
        await dispatcher.execute(
            DispatchCanonicalEventToStitchesCommand(
                tenant_id=seeded_ip_tenant,
                canonical_event_type="command.reap_test_slice",
                event_id="evt_reap_1",
                payload={
                    "correlation_id": "corr_reap_1",
                    "hes_connection": "ip_conn_reap_1",
                    "vendor": "siemens",
                    "slice_start": "2026-05-01T00:00:00Z",
                    "slice_end": "2026-05-02T00:00:00Z",
                },
                trace_id="tr_reap_1",
                now=now,
            )
        )
    ).is_ok

    # Simulate crashed worker claiming the step with a 10s lease and never completing it.
    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=lambda: create_ip_workflow_uow(tenant_session),
        definition_registry=def_registry,
        step_scheduler=scheduler,
    )
    claimer = ClaimStepsUseCase(
        uow_factory=lambda: create_ip_workflow_uow(tenant_session),
        definition_registry=def_registry,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    claimed = await claimer.execute(
        ClaimStepsCommand(
            worker_id="crashed-worker-1",
            free_slots=5,
            lease_ttl=timedelta(seconds=10),
            now=now,
        )
    )
    assert claimed.is_ok
    assert len(claimed.unwrap().claimed_steps) == 1

    # Healthy worker ticks past lease expiry (+30s): reaps expired lease and schedules retry with backoff.
    recovery_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="healthy-worker-2",
            free_slots=5,
            now=now + timedelta(seconds=30),
        )
    )
    assert recovery_tick.is_ok
    result = recovery_tick.unwrap()
    assert len(result.reaped_step_ids) == 1

    # Once the reaped retry backoff elapses (+60s), healthy worker claims and completes the job.
    complete_tick = await worker_tick.execute(
        ExecuteStitchWorkerTickCommand(
            worker_id="healthy-worker-2",
            free_slots=5,
            now=now + timedelta(seconds=60),
        )
    )
    assert complete_tick.is_ok
    assert len(complete_tick.unwrap().completed_step_ids) == 1
    assert len(http_sink) == 1
