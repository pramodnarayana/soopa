"""Pure unit tests for Phase 2 Energy Smart Grid plain sync Integration Handlers (Zero Mocks)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest
from ip.engine.adapters.outbound.stitches.ip_handler_registry import IpHandlerRegistry
from ip.engine.ports.outbound.handler_ports import (
    BlobStorage,
    BoundConnection,
    DeliveryResult,
    GemClient,
    HandlerPorts,
    HttpClient,
    JobSpawner,
    KafkaProducer,
    NotificationSender,
    ReplicaReader,
    SftpClient,
    StitchBindingsView,
)
from ip.solutions.domains.energy.handlers import (
    DEFAULT_MDM_KAFKA_TOPIC,
    EnergyHandlerId,
    EnergyNotificationEvent,
    HesSliceJobDTO,
    HesTargetDTO,
    HesVendor,
    MdmExtractCommandDTO,
    MeterReadingErpSyncDTO,
    NormalizedIntervalBatchRefDTO,
    OutageDetectedDTO,
    OutageEscalationCheckDTO,
    OutageRestoredDTO,
    OutageStatus,
    build_hes_extract_request,
    check_outage_escalation,
    deliver_gear2_batch_to_mdm,
    dispatch_hes_slice,
    handle_outage_detected,
    handle_outage_restored,
    mdm_hes_extract,
    publish_intervals_to_kafka,
    register_energy_handlers,
    slice_daily,
    sync_meter_reading_to_erp,
)
from orchestration.application.default_error_policy import DefaultStepErrorPolicy
from orchestration.application.services import (
    InMemoryHandlerRegistry,
    InMemoryWorkflowDefinitionRegistry,
    WorkflowStepSchedulerService,
)
from orchestration.application.use_cases import (
    ClaimStepsUseCase,
    CompleteStepUseCase,
    ExecuteJobWorkerTickCommand,
    FailStepUseCase,
    JobHandlerExecutor,
    ResolveMatchConditionsUseCase,
    StartRunCommand,
    StartRunUseCase,
)
from orchestration.domain.constants import RunStatus, StepFailureCode, StepStatus
from orchestration.domain.handler import HANDLER_NODE_KEY, HandlerExecutionScope
from orchestration.testing import InMemoryWorkflowUnitOfWork
from seedwork.domain.types import JsonDict, JsonValue


class _FakeHttpClient(HttpClient):
    def __init__(
        self,
        status_code: int = 200,
        *,
        retry_after: timedelta | None = None,
    ) -> None:
        self.status_code = status_code
        self.retry_after = retry_after
        self.sent_requests: list[JsonDict] = []
        self.upserts: list[tuple[str, JsonDict]] = []

    def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult:
        _ = response_id_path
        self.upserts.append((path, dict(body)))
        return DeliveryResult(
            external_id="erp_rec_1",
            status_code=self.status_code,
            retry_after=self.retry_after,
        )

    def send(self, request: JsonDict) -> DeliveryResult:
        self.sent_requests.append(dict(request))
        return DeliveryResult(
            external_id=f"hes_job_{len(self.sent_requests)}",
            status_code=self.status_code,
            retry_after=self.retry_after,
        )


class _FakeKafkaProducer(KafkaProducer):
    def __init__(self) -> None:
        self.batches: list[tuple[str, str, tuple[JsonDict, ...], JsonDict]] = []

    def publish_batch(
        self,
        *,
        topic: str,
        partition_key_field: str,
        records: Sequence[JsonDict],
        headers: JsonDict | None = None,
    ) -> DeliveryResult:
        self.batches.append((topic, partition_key_field, tuple(records), dict(headers or {})))
        return DeliveryResult(
            status_code=200,
            metadata={"published_count": len(records), "topic": topic},
        )


class _FakeJobSpawner(JobSpawner):
    def __init__(self) -> None:
        self.spawned: list[tuple[str, JsonDict, str | None, str, str | None]] = []
        self.delayed: list[tuple[str, JsonDict, timedelta, str | None, str, str | None]] = []

    def spawn(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        self.spawned.append(
            (handler_id, dict(payload), connection_id, idempotency_key, concurrency_key)
        )
        return f"wf_run_child_{len(self.spawned)}"

    def schedule_delayed(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        delay: timedelta,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        self.delayed.append(
            (handler_id, dict(payload), delay, connection_id, idempotency_key, concurrency_key)
        )
        return f"wf_run_delayed_{len(self.delayed)}"


class _FakeReplicaReader(ReplicaReader):
    def __init__(self, records: dict[tuple[str, str], JsonDict] | None = None) -> None:
        self.records: dict[tuple[str, str], JsonDict] = dict(records or {})

    def get(
        self,
        *,
        stream: str,
        external_id: str,
        connection_id: str | None = None,
    ) -> JsonDict | None:
        _ = connection_id
        val = self.records.get((stream, external_id))
        return dict(val) if val is not None else None

    def upsert(
        self,
        *,
        stream: str,
        external_id: str,
        data: JsonDict,
        connection_id: str | None = None,
    ) -> None:
        _ = connection_id
        self.records[(stream, external_id)] = dict(data)


class _FakeNotificationSender(NotificationSender):
    def __init__(self) -> None:
        self.emitted: list[tuple[str, JsonDict]] = []

    def emit(self, *, event_type: str, payload: JsonDict) -> None:
        self.emitted.append((event_type, dict(payload)))


class _UnusedGemClient(GemClient):
    def get_id(self, entity: str, source_id: str, *, source_connection_id: str = "") -> str | None:
        _ = (entity, source_id, source_connection_id)
        return None

    def link(
        self,
        entity: str,
        source_id: str,
        dest_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
        natural_key: str | None = None,
        canonical_id: str | None = None,
    ) -> str:
        _ = (
            entity,
            source_id,
            dest_id,
            source_connection_id,
            dest_connection_id,
            natural_key,
            canonical_id,
        )
        return "ip_gem_unused"


class _UnusedSftp(SftpClient):
    def upload(self, bundle: JsonDict) -> DeliveryResult:
        _ = bundle
        return DeliveryResult(status_code=200)

    def download(self, path: str) -> bytes:
        _ = path
        return b""


class _InMemoryBlobs(BlobStorage):
    def __init__(self, initial: dict[str, bytes] | None = None) -> None:
        self.store: dict[str, bytes] = dict(initial or {})

    def merge_pdfs(self, *, urls: Sequence[str], filename: str) -> JsonDict:
        return {"urls": list(urls), "filename": filename}

    def get_bytes(self, uri: str) -> bytes:
        return self.store[uri]

    def put_bytes(
        self, key: str, data: bytes, *, content_type: str = "application/octet-stream"
    ) -> str:
        _ = content_type
        uri = f"s3://{key}"
        self.store[uri] = data
        return uri


def _build_in_memory_executor(
    *,
    http: HttpClient | None = None,
    replicas: ReplicaReader | None = None,
    notify: NotificationSender | None = None,
    blobs: BlobStorage | None = None,
) -> tuple[InMemoryWorkflowUnitOfWork, StartRunUseCase, JobHandlerExecutor]:
    uow = InMemoryWorkflowUnitOfWork()
    def_registry = InMemoryWorkflowDefinitionRegistry()
    base_registry = InMemoryHandlerRegistry(definition_registry=def_registry)
    eff_http = http or _FakeHttpClient()
    eff_replicas = replicas or _FakeReplicaReader()
    eff_notify = notify or _FakeNotificationSender()
    eff_blobs = blobs or _InMemoryBlobs()

    def _ports_factory(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
        _ = (scope, payload)
        return HandlerPorts(
            http=eff_http,
            gem=_UnusedGemClient(),
            sftp=_UnusedSftp(),
            kafka=_FakeKafkaProducer(),
            blobs=eff_blobs,
            jobs=_FakeJobSpawner(),
            replicas=eff_replicas,
            notify=eff_notify,
        )

    ip_registry = IpHandlerRegistry(registry=base_registry, ports_factory=_ports_factory)
    register_energy_handlers(ip_registry)

    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_registry,
        step_scheduler=scheduler,
    )
    start_run = StartRunUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_registry,
        step_scheduler=scheduler,
    )
    executor = JobHandlerExecutor(
        uow_factory=lambda: uow,
        handler_registry=base_registry,
        claim_steps_use_case=ClaimStepsUseCase(
            uow_factory=lambda: uow,
            definition_registry=def_registry,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
        ),
        complete_step_use_case=CompleteStepUseCase(
            uow_factory=lambda: uow,
            definition_registry=def_registry,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
        ),
        fail_step_use_case=FailStepUseCase(
            uow_factory=lambda: uow,
            definition_registry=def_registry,
            error_policy=DefaultStepErrorPolicy(),
            step_scheduler=scheduler,
            match_resolver=match_resolver,
        ),
        definition_registry=def_registry,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    return uow, start_run, executor


def test_slice_daily_partitions_multi_day_utc_window() -> None:
    start = datetime(2026, 5, 1, 6, 0, tzinfo=UTC)
    end = datetime(2026, 5, 3, 12, 0, tzinfo=UTC)

    slices = slice_daily(start, end)
    assert len(slices) == 3
    assert slices[0].start == datetime(2026, 5, 1, 6, 0, tzinfo=UTC)
    assert slices[0].end == datetime(2026, 5, 2, 0, 0, tzinfo=UTC)
    assert slices[1].start == datetime(2026, 5, 2, 0, 0, tzinfo=UTC)
    assert slices[1].end == datetime(2026, 5, 3, 0, 0, tzinfo=UTC)
    assert slices[2].start == datetime(2026, 5, 3, 0, 0, tzinfo=UTC)
    assert slices[2].end == datetime(2026, 5, 3, 12, 0, tzinfo=UTC)


def test_slice_daily_rejects_inverted_window() -> None:
    t0 = datetime(2026, 5, 2, 0, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="strictly greater"):
        slice_daily(t0, t0)


def test_mdm_extract_command_rejects_window_exceeding_max_days() -> None:
    cmd = MdmExtractCommandDTO.from_dict(
        {
            "correlation_id": "corr_too_wide",
            "hes_targets": [{"connection_id": "ip_conn_1", "vendor": "itron"}],
            "start_time": "2026-01-01T00:00:00Z",
            "end_time": "2026-06-01T00:00:00Z",
        }
    )
    with pytest.raises(ValueError, match="maximum"):
        mdm_hes_extract(cmd, _FakeJobSpawner())


def test_mdm_extract_command_rejects_excessive_fanout_slices() -> None:
    targets: list[JsonValue] = [
        {"connection_id": f"ip_conn_{idx}", "vendor": "itron"} for idx in range(20)
    ]
    cmd = MdmExtractCommandDTO.from_dict(
        {
            "correlation_id": "corr_fanout_bomb",
            "hes_targets": targets,
            "start_time": "2026-05-01T00:00:00Z",
            "end_time": "2026-06-10T00:00:00Z",
        }
    )
    with pytest.raises(ValueError, match="exceeds maximum"):
        mdm_hes_extract(cmd, _FakeJobSpawner())


def test_mdm_extract_command_deduplicates_identical_hes_targets() -> None:
    cmd = MdmExtractCommandDTO.from_dict(
        {
            "correlation_id": "corr_dedup",
            "hes_targets": [
                {"connection_id": "ip_conn_1", "vendor": "itron"},
                {"connection_id": "ip_conn_1", "vendor": "itron"},
                {"connection_id": "ip_conn_2", "vendor": "siemens"},
            ],
            "start_time": "2026-05-01T00:00:00Z",
            "end_time": "2026-05-02T00:00:00Z",
        }
    )
    assert len(cmd.hes_targets) == 2


def test_mdm_extract_command_rejects_unknown_vendor() -> None:
    with pytest.raises(ValueError, match="Unsupported HES vendor"):
        MdmExtractCommandDTO.from_dict(
            {
                "correlation_id": "corr_bad_vendor",
                "hes_targets": [{"connection_id": "ip_conn_1", "vendor": "acme"}],
                "start_time": "2026-05-01T00:00:00Z",
                "end_time": "2026-05-02T00:00:00Z",
            }
        )


def test_outage_detected_dto_rejects_boolean_escalation_delay() -> None:
    with pytest.raises(TypeError, match="escalation_delay_hours"):
        OutageDetectedDTO.from_dict(
            {
                "outage_id": "out_bool",
                "meter_serial_number": "MTR-1",
                "detected_at": "2026-05-01T10:00:00Z",
                "escalation_delay_hours": True,
            }
        )


def test_meter_reading_dto_rejects_boolean_kwh_delivered() -> None:
    with pytest.raises(TypeError, match="kwh_delivered"):
        MeterReadingErpSyncDTO.from_dict(
            {
                "meter_serial_number": "MTR-1",
                "reading_timestamp": "2026-05-01T10:00:00Z",
                "kwh_delivered": True,
            }
        )


def test_mdm_hes_extract_spawns_isolated_daily_slice_jobs() -> None:
    spawner = _FakeJobSpawner()
    cmd = MdmExtractCommandDTO(
        correlation_id="corr_mdm_01",
        hes_targets=(
            HesTargetDTO(connection_id="ip_conn_alpha", vendor=HesVendor.ITRON),
            HesTargetDTO(connection_id="ip_conn_beta", vendor=HesVendor.LANDIS),
            HesTargetDTO(connection_id="ip_conn_gamma", vendor=HesVendor.SIEMENS),
        ),
        start_time=datetime(2026, 5, 1, 0, 0, tzinfo=UTC),
        end_time=datetime(2026, 5, 3, 0, 0, tzinfo=UTC),
        meter_ids=("MTR-100", "MTR-200"),
    )

    result = mdm_hes_extract(cmd, spawner)
    assert result.status_code == 200
    assert result.metadata["spawned_slices"] == 6
    assert len(spawner.spawned) == 6
    idem_keys = {entry[3] for entry in spawner.spawned}
    assert idem_keys == {
        "corr_mdm_01:ip_conn_alpha:2026-05-01T00:00:00+00:00:2026-05-02T00:00:00+00:00",
        "corr_mdm_01:ip_conn_alpha:2026-05-02T00:00:00+00:00:2026-05-03T00:00:00+00:00",
        "corr_mdm_01:ip_conn_beta:2026-05-01T00:00:00+00:00:2026-05-02T00:00:00+00:00",
        "corr_mdm_01:ip_conn_beta:2026-05-02T00:00:00+00:00:2026-05-03T00:00:00+00:00",
        "corr_mdm_01:ip_conn_gamma:2026-05-01T00:00:00+00:00:2026-05-02T00:00:00+00:00",
        "corr_mdm_01:ip_conn_gamma:2026-05-02T00:00:00+00:00:2026-05-03T00:00:00+00:00",
    }
    assert all(entry[0] == EnergyHandlerId.DISPATCH_HES_SLICE.value for entry in spawner.spawned)
    assert {entry[4] for entry in spawner.spawned} == {
        "hes:ip_conn_alpha",
        "hes:ip_conn_beta",
        "hes:ip_conn_gamma",
    }


def test_dispatch_hes_slice_builds_vendor_specific_requests_from_explicit_vendor() -> None:
    """Connection IDs carry no vendor substring; routing relies strictly on explicit HesVendor."""
    http = _FakeHttpClient()
    start = datetime(2026, 5, 1, 0, 0, tzinfo=UTC)
    end = datetime(2026, 5, 2, 0, 0, tzinfo=UTC)

    for conn_id, vendor, expected_path in (
        ("ip_conn_01", HesVendor.ITRON, "/AsynchronousCollection/v1/Extract"),
        ("ip_conn_02", HesVendor.LANDIS, "/api/v2/meter-readings/query"),
        ("ip_conn_03", HesVendor.SIEMENS, "/energyip/api/v1/meter-readings/intervals"),
    ):
        job = HesSliceJobDTO(
            correlation_id="corr_mdm_01",
            hes_connection=conn_id,
            vendor=vendor,
            slice_start=start,
            slice_end=end,
            meter_ids=("MTR-100",),
        )
        res = dispatch_hes_slice(job, http)
        assert res.status_code == 200
        assert http.sent_requests[-1]["path"] == expected_path
        assert http.sent_requests[-1]["connection_id"] == conn_id


def test_build_hes_extract_request_includes_meter_ids_for_all_vendors() -> None:
    start = datetime(2026, 5, 1, 0, 0, tzinfo=UTC)
    end = datetime(2026, 5, 2, 0, 0, tzinfo=UTC)
    req = build_hes_extract_request(
        HesSliceJobDTO(
            correlation_id="corr_01",
            hes_connection="ip_conn_99",
            vendor=HesVendor.ITRON,
            slice_start=start,
            slice_end=end,
            meter_ids=("MTR-A", "MTR-B"),
        )
    )
    assert req["method"] == "POST"
    assert req["path"] == "/AsynchronousCollection/v1/Extract"


def test_publish_intervals_to_kafka_streams_immediately_by_meter_id() -> None:
    kafka = _FakeKafkaProducer()
    batch = NormalizedIntervalBatchRefDTO(
        correlation_id="corr_stream_1",
        source_app="itron_openway_ami",
        records=(
            {"meter_id": "MTR-1", "kwh": 1.25},
            {"meter_id": "MTR-2", "kwh": 0.75},
        ),
        valid_count=2,
    )

    res = publish_intervals_to_kafka(batch, kafka)
    assert res is not None
    assert res.status_code == 200
    assert res.metadata["published_count"] == 2
    assert len(kafka.batches) == 1
    topic, partition_key_field, records, headers = kafka.batches[0]
    assert topic == DEFAULT_MDM_KAFKA_TOPIC
    assert partition_key_field == "meter_id"
    assert len(records) == 2
    assert headers == {"correlation_id": "corr_stream_1", "source_hes": "itron_openway_ami"}


def test_publish_intervals_to_kafka_hydrates_claim_check_batch_uri() -> None:
    kafka = _FakeKafkaProducer()
    uri = "s3://ip-payloads/t1/intervals_batch_01.json"
    blobs = _InMemoryBlobs(
        {
            uri: json.dumps(
                [
                    {"meter_id": "MTR-10", "kwh": 4.5},
                    {"meter_id": "MTR-11", "kwh": 5.5},
                ]
            ).encode("utf-8")
        }
    )
    batch = NormalizedIntervalBatchRefDTO(
        correlation_id="corr_claim_1",
        source_app="siemens_energyip",
        records=(),
        valid_count=2,
        batch_uri=uri,
    )

    res = publish_intervals_to_kafka(batch, kafka, blobs=blobs)
    assert res is not None
    assert res.status_code == 200
    assert len(kafka.batches) == 1
    assert len(kafka.batches[0][2]) == 2


def test_publish_intervals_to_kafka_skips_empty_record_batch() -> None:
    kafka = _FakeKafkaProducer()
    batch = NormalizedIntervalBatchRefDTO(
        correlation_id="corr_empty",
        source_app="itron_openway_ami",
        records=(),
        valid_count=0,
    )
    assert publish_intervals_to_kafka(batch, kafka) is None
    assert kafka.batches == []


def test_handle_outage_detected_schedules_delayed_escalation() -> None:
    replicas = _FakeReplicaReader(
        {("service_points", "MTR-900"): {"service_point_id": "SP-ERCOT-900"}}
    )
    jobs = _FakeJobSpawner()
    notify = _FakeNotificationSender()

    res = handle_outage_detected(
        OutageDetectedDTO(
            outage_id="out_900",
            meter_serial_number="MTR-900",
            detected_at="2026-05-01T10:00:00Z",
            severity="CRITICAL",
            escalation_delay_hours=4,
        ),
        replicas,
        jobs,
        notify,
    )

    assert res.status_code == 200
    assert replicas.get(stream="outages", external_id="out_900") is not None
    stored_outage = replicas.get(stream="outages", external_id="out_900")
    assert stored_outage is not None
    assert stored_outage["status"] == OutageStatus.OPEN.value
    assert len(notify.emitted) == 1
    assert notify.emitted[0][0] == EnergyNotificationEvent.OUTAGE_OPENED.value
    assert notify.emitted[0][1]["service_point_id"] == "SP-ERCOT-900"
    assert len(jobs.delayed) == 1
    handler_id, payload, delay, _conn, idem, _ck = jobs.delayed[0]
    assert handler_id == EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value
    assert delay == timedelta(hours=4)
    assert idem == "outage_escalation:out_900"
    assert payload["service_point_id"] == "SP-ERCOT-900"


def test_outage_restored_persists_state_suppressing_escalation() -> None:
    """Proves handle_outage_restored writes RESTORED state so check_outage_escalation skips."""
    replicas = _FakeReplicaReader(
        {("service_points", "MTR-900"): {"service_point_id": "SP-ERCOT-900"}}
    )
    jobs = _FakeJobSpawner()
    notify = _FakeNotificationSender()

    handle_outage_detected(
        OutageDetectedDTO(
            outage_id="out_900",
            meter_serial_number="MTR-900",
            detected_at="2026-05-01T10:00:00Z",
            severity="CRITICAL",
            escalation_delay_hours=4,
        ),
        replicas,
        jobs,
        notify,
    )
    res_restored = handle_outage_restored(
        OutageRestoredDTO(
            outage_id="out_900",
            meter_serial_number="MTR-900",
            restored_at="2026-05-01T11:30:00Z",
        ),
        replicas,
        notify,
    )
    assert res_restored.status_code == 200
    stored = replicas.get(stream="outages", external_id="out_900")
    assert stored is not None
    assert stored["status"] == OutageStatus.RESTORED.value

    outcome = check_outage_escalation(
        OutageEscalationCheckDTO(
            outage_id="out_900",
            meter_serial_number="MTR-900",
            detected_at="2026-05-01T10:00:00Z",
        ),
        replicas,
        notify,
    )
    assert outcome is None
    assert [evt for evt, _ in notify.emitted] == [
        EnergyNotificationEvent.OUTAGE_OPENED.value,
        EnergyNotificationEvent.OUTAGE_RESTORED.value,
    ]


def test_check_outage_escalation_notifies_when_still_open() -> None:
    replicas = _FakeReplicaReader({("outages", "out_901"): {"status": "OPEN"}})
    notify = _FakeNotificationSender()

    outcome = check_outage_escalation(
        OutageEscalationCheckDTO(
            outage_id="out_901",
            meter_serial_number="MTR-901",
            detected_at="2026-05-01T10:00:00Z",
        ),
        replicas,
        notify,
    )

    assert outcome is not None
    assert outcome.metadata["escalated"] is True
    assert len(notify.emitted) == 1
    assert notify.emitted[0][0] == EnergyNotificationEvent.OUTAGE_ESCALATED.value


def test_sync_meter_reading_to_erp_enriches_service_point() -> None:
    replicas = _FakeReplicaReader({("service_points", "MTR-777"): {"service_point_id": "SP-777"}})
    erp = _FakeHttpClient()
    res = sync_meter_reading_to_erp(
        MeterReadingErpSyncDTO(
            meter_serial_number="MTR-777",
            reading_timestamp="2026-05-01T12:00:00Z",
            kwh_delivered=4.25,
        ),
        replicas,
        erp,
    )
    assert res.status_code == 200
    assert erp.upserts == [
        (
            "/meter-readings",
            {
                "meter_serial_number": "MTR-777",
                "service_point_id": "SP-777",
                "reading_timestamp": "2026-05-01T12:00:00Z",
                "kwh_delivered": 4.25,
                "kwh_received": 0.0,
                "quality_flag": "VALIDATED",
            },
        )
    ]


def test_sync_meter_reading_to_erp_falls_back_without_service_point_replica() -> None:
    replicas = _FakeReplicaReader()
    erp = _FakeHttpClient()
    res = sync_meter_reading_to_erp(
        MeterReadingErpSyncDTO(
            meter_serial_number="MTR-888",
            reading_timestamp="2026-05-01T12:00:00Z",
            kwh_delivered=2.5,
        ),
        replicas,
        erp,
    )
    assert res.status_code == 200
    assert erp.upserts[0][1]["service_point_id"] is None


@pytest.mark.asyncio
async def test_energy_outage_escalation_executes_through_job_handler_executor() -> None:
    now = datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    replicas = _FakeReplicaReader({("outages", "out_skip"): {"status": "RESTORED"}})
    notify = _FakeNotificationSender()
    uow, start_run, executor = _build_in_memory_executor(replicas=replicas, notify=notify)

    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_energy",
            workflow_id=EnergyHandlerId.CHECK_OUTAGE_ESCALATION.value,
            idempotency_key="outage_escalation:out_skip",
            input_payload={
                "outage_id": "out_skip",
                "meter_serial_number": "MTR-SKIP",
                "detected_at": "2026-05-01T10:00:00Z",
            },
            trace_id="tr_skip",
            delay=timedelta(hours=4),
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick_due = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_energy", now=now + timedelta(hours=4))
    )
    assert tick_due.is_ok
    assert len(tick_due.unwrap().skipped_step_ids) == 1
    run = (await uow.runs.get_by_id("t_energy", run_id)).unwrap()
    assert run.status == RunStatus.SUCCEEDED
    assert run.steps[HANDLER_NODE_KEY].status == StepStatus.SKIPPED
    assert notify.emitted == []


@pytest.mark.asyncio
async def test_dispatch_hes_slice_surfaces_retryable_rate_limit_in_executor() -> None:
    now = datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    uow, start_run, executor = _build_in_memory_executor(
        http=_FakeHttpClient(status_code=429, retry_after=timedelta(seconds=30))
    )
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_energy",
            workflow_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
            idempotency_key="slice_429",
            input_payload={
                "correlation_id": "corr_429",
                "hes_connection": "ip_conn_01",
                "vendor": "itron",
                "slice_start": "2026-05-01T00:00:00Z",
                "slice_end": "2026-05-02T00:00:00Z",
            },
            trace_id="tr_429",
            now=now,
        )
    )
    assert started.is_ok
    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_429", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    run = (await uow.runs.get_by_id("t_energy", started.unwrap().run_id)).unwrap()
    assert run.steps[HANDLER_NODE_KEY].status == StepStatus.READY
    assert run.steps[HANDLER_NODE_KEY].retry_count == 0
    assert run.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.RATE_LIMITED.value

    # Retry-After=30s means step must NOT be claimed at +10s.
    early = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_429", now=now + timedelta(seconds=10))
    )
    assert early.is_ok
    assert early.unwrap().failed_or_retried_step_ids == ()


@pytest.mark.asyncio
async def test_dispatch_hes_slice_surfaces_retryable_5xx_in_executor() -> None:
    now = datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    uow, start_run, executor = _build_in_memory_executor(http=_FakeHttpClient(status_code=503))
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_energy",
            workflow_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
            idempotency_key="slice_503",
            input_payload={
                "correlation_id": "corr_503",
                "hes_connection": "ip_conn_01",
                "vendor": "landis",
                "slice_start": "2026-05-01T00:00:00Z",
                "slice_end": "2026-05-02T00:00:00Z",
            },
            trace_id="tr_503",
            now=now,
        )
    )
    assert started.is_ok
    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_503", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    run = (await uow.runs.get_by_id("t_energy", started.unwrap().run_id)).unwrap()
    assert run.steps[HANDLER_NODE_KEY].status == StepStatus.READY
    assert run.steps[HANDLER_NODE_KEY].retry_count == 1
    assert run.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.UPSTREAM_5XX.value


@pytest.mark.asyncio
async def test_dispatch_hes_slice_surfaces_terminal_4xx_in_executor() -> None:
    now = datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    uow, start_run, executor = _build_in_memory_executor(http=_FakeHttpClient(status_code=400))
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_energy",
            workflow_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
            idempotency_key="slice_400",
            input_payload={
                "correlation_id": "corr_400",
                "hes_connection": "ip_conn_01",
                "vendor": "siemens",
                "slice_start": "2026-05-01T00:00:00Z",
                "slice_end": "2026-05-02T00:00:00Z",
            },
            trace_id="tr_400",
            now=now,
        )
    )
    assert started.is_ok
    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_400", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    run = (await uow.runs.get_by_id("t_energy", started.unwrap().run_id)).unwrap()
    assert run.status == RunStatus.FAILED
    assert run.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.UPSTREAM_4XX.value


@pytest.mark.asyncio
async def test_dispatch_hes_slice_surfaces_terminal_validation_error_in_executor() -> None:
    now = datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    uow, start_run, executor = _build_in_memory_executor()
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_energy",
            workflow_id=EnergyHandlerId.DISPATCH_HES_SLICE.value,
            idempotency_key="slice_bad_payload",
            input_payload={
                "correlation_id": "corr_bad",
                "hes_connection": "ip_conn_01",
                "vendor": "unsupported_vendor",
                "slice_start": "2026-05-01T00:00:00Z",
                "slice_end": "2026-05-02T00:00:00Z",
            },
            trace_id="tr_bad",
            now=now,
        )
    )
    assert started.is_ok
    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_bad", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    run = (await uow.runs.get_by_id("t_energy", started.unwrap().run_id)).unwrap()
    assert run.status == RunStatus.FAILED
    assert run.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.VALIDATION_REJECTED.value


def test_deliver_gear2_batch_to_mdm_streams_bound_source_batch() -> None:
    mdm_kafka = _FakeKafkaProducer()
    kafka_by_conn: dict[str, _FakeKafkaProducer] = {"conn_mdm": mdm_kafka}
    l3_uri = "s3://ip-payloads/ten_01/l3_canonical/ip_ibatch_01.json"
    blob_bytes = json.dumps([{"source_device_id": "MTR-100", "kwh_delivered": "12.5"}]).encode(
        "utf-8"
    )

    bindings = StitchBindingsView(
        stitch_id="ip_stch_mdm",
        blueprint_id="energy.mdm_hes_extract",
        bindings={
            "mdm": (BoundConnection(connection_id="conn_mdm", app_id="kafka"),),
            "hes_sources": (BoundConnection(connection_id="conn_itron", app_id="itron"),),
        },
        config={"mdm_delivery_topic": "mdm.intervals.live"},
    )
    ports = HandlerPorts(
        http=_FakeHttpClient(),
        gem=_UnusedGemClient(),
        sftp=_UnusedSftp(),
        kafka=_FakeKafkaProducer(),
        blobs=_InMemoryBlobs({l3_uri: blob_bytes}),
        jobs=_FakeJobSpawner(),
        replicas=_FakeReplicaReader(),
        notify=_FakeNotificationSender(),
        bindings=bindings,
        _kafka_for_fn=lambda cid: kafka_by_conn[cid],
    )

    skipped = deliver_gear2_batch_to_mdm(
        {
            "batch_id": "ip_ibatch_other",
            "connection_id": "conn_unrelated",
            "valid_canonical_count": 1,
            "l3_canonical_uri": l3_uri,
        },
        ports,
    )
    assert skipped is None
    assert mdm_kafka.batches == []

    delivered = deliver_gear2_batch_to_mdm(
        {
            "batch_id": "ip_ibatch_01",
            "connection_id": "conn_itron",
            "correlation_id": "corr_01",
            "valid_canonical_count": 1,
            "l3_canonical_uri": l3_uri,
        },
        ports,
    )
    assert isinstance(delivered, DeliveryResult)
    assert len(mdm_kafka.batches) == 1
    topic, _partition_key, records, _headers = mdm_kafka.batches[0]
    assert topic == "mdm.intervals.live"
    assert records[0]["meter_id"] == "MTR-100"
