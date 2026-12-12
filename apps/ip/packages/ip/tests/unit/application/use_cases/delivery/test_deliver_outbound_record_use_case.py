"""Unit tests for DeliverOutboundRecordUseCase (L5)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from helpers.delivery_fakes import (
    FakeBidirectionalConnector,
    FakeCipher,
    FakeControlPlaneUnitOfWork,
    FakeDataPlaneUnitOfWork,
    FakeOAuth2TokenRefresher,
    FakeTieredStorage,
    build_test_delivery_ledger,
    seed_oauth2_connection,
)
from ip.engine.adapters.outbound.auth.token_refresh_lock import InMemoryTokenRefreshLockAdapter
from ip.engine.application.use_cases.connections.token_manager_service import TokenManagerService
from ip.engine.application.use_cases.delivery.deliver_outbound_record_use_case import (
    DeliverOutboundBatchCommand,
    DeliverOutboundRecordCommand,
    DeliverOutboundRecordUseCase,
)
from ip.engine.domain.constants import REDACTED_SECRET_VALUE
from ip.engine.domain.dispatch.enums import (
    OutboundConflictStrategy,
    OutboundDispatchStatus,
    OutboundFailureCategory,
)
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.dispatch.response_envelope import ResponseEventEnvelope
from ip.engine.domain.exceptions import UpstreamHttpError
from ip.engine.domain.replication.enums import IngestionMode
from ip.engine.domain.replication.events import InboundRecordCreatedEvent
from ip.engine.ports.outbound.connector_port import WriteRecordCommand, WriteResultDTO
from orchestration.ports.inbound.step_handler_port import StepContext
from seedwork.domain.types import JsonDict


def _make_step_context() -> StepContext:
    return StepContext(
        tenant_id="ten_alpha_1",
        run_id="wfr_1",
        step_run_id="wsr_1",
        node_key="push_to_globex",
        retry_count=0,
        app_retry_count=0,
        internal_retry_count=0,
        idempotency_key="wfr_1:push_to_globex",
        trace_id="ip_trc_stitch_1",
        correlation_id="REC-777",
        deadline=datetime.now(UTC),
    )


def _make_step_input(connection_id: str) -> JsonDict:
    return {
        "connection_id": connection_id,
        "stream_name": "records_alpha",
        "operation": "UPSERT",
        "record_id": "REC-777",
        "payload": {"record_id": "REC-777", "amount": 88.4},
        "conflict_strategy": OutboundConflictStrategy.IDEMPOTENT_SUCCESS.value,
    }


@pytest.mark.asyncio
async def test_l5_delivery_recovers_from_reactive_401_with_s3_payload_offload() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    storage = FakeTieredStorage(threshold_bytes=128)
    refresher = FakeOAuth2TokenRefresher(
        next_access_tok="recovered_after_401_token",
        next_refresh_tok="rotated_refresh_after_401",
    )
    conn = seed_oauth2_connection(
        cp_uow,
        cipher,
        initial_access_tok="revoked_early_token",
        expires_offset_seconds=3600.0,
    )
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=refresher,
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    large_resp_body: JsonDict = {"id": "SAP-DOC-99", "padding": "X" * 200}
    large_resp_bytes = json.dumps(large_resp_body).encode("utf-8")

    connector.queued_write_results = [
        WriteResultDTO.from_error(
            UpstreamHttpError(status_code=401, message="HTTP 401 Token revoked"),
            response_status_code=401,
            failure_category=OutboundFailureCategory.AUTH_EXPIRED.value,
        ),
        WriteResultDTO(
            success=True,
            record_id="REC-101",
            destination_id="SAP-DOC-99",
            target_url="https://globex.local/api/records_alpha",
            http_method="POST",
            request_headers={
                "Authorization": "Bearer recovered_after_401_token",
                "Idempotency-Key": "idem-rec-101",
            },
            response_status_code=201,
            response_headers={"Set-Cookie": "sap_sess=secret"},
            response_body=large_resp_body,
            raw_response_bytes=large_resp_bytes,
            duration_ms=42,
        ),
    ]

    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow, storage),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
    )

    large_req_payload: JsonDict = {"record_id": "REC-101", "entries": ["R" * 150]}
    cmd = DeliverOutboundRecordCommand(
        tenant_id="ten_alpha_1",
        connection_id=conn.id,
        stream_name="records_alpha",
        operation="CREATE",
        payload=large_req_payload,
        record_id="REC-101",
        idempotency_key="idem-rec-101",
        correlation_id="REC-101",
    )

    res = await use_case.execute(cmd)
    assert res.is_ok
    assert res.value is not None
    outcome = res.value
    assert outcome.status is OutboundDispatchStatus.DELIVERED
    assert outcome.was_token_refreshed is True
    assert outcome.was_deduplicated is False
    assert outcome.destination_id == "SAP-DOC-99"
    assert outcome.response_s3_key is not None
    assert len(connector.write_calls) == 2
    assert connector.write_calls[0][1]["access_token"] == "revoked_early_token"
    assert connector.write_calls[1][1]["access_token"] == "recovered_after_401_token"

    saved_record = dp_uow.outbound_records.records[outcome.outbound_record_id]
    assert saved_record.request_s3_key is not None
    assert saved_record.request_body is None
    assert saved_record.response_s3_key is not None
    assert saved_record.response_body is None
    assert saved_record.request_headers["Authorization"] == REDACTED_SECRET_VALUE
    assert saved_record.response_headers is not None
    assert saved_record.response_headers["Set-Cookie"] == REDACTED_SECRET_VALUE


@pytest.mark.asyncio
async def test_l5_delivery_deduplicates_repeated_idempotency_key_without_network_calls() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
    )

    cmd = DeliverOutboundRecordCommand(
        tenant_id="ten_alpha_1",
        connection_id=conn.id,
        stream_name="records_alpha",
        operation="CREATE",
        payload={"record_id": "REC-101"},
        record_id="REC-101",
        idempotency_key="idem-rec-101",
    )
    first_res = await use_case.execute(cmd)
    assert first_res.is_ok
    assert first_res.value is not None

    dedup_res = await use_case.execute(cmd)
    assert dedup_res.is_ok
    assert dedup_res.value is not None
    assert dedup_res.value.was_deduplicated is True
    assert dedup_res.value.outbound_record_id == first_res.value.outbound_record_id
    assert len(connector.write_calls) == 1


@pytest.mark.asyncio
async def test_l5_batch_delivery_skips_already_delivered_items_on_retry() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO(
            success=True,
            record_id="REC-1",
            destination_id="SAP-1",
            response_status_code=201,
        ),
        WriteResultDTO(
            success=True,
            record_id="REC-2",
            destination_id="SAP-2",
            response_status_code=201,
        ),
        WriteResultDTO.from_error(
            UpstreamHttpError(status_code=429, message="HTTP 429 Rate limit"),
            record_id="REC-3",
            response_status_code=429,
            response_headers={"Retry-After": "15"},
            retry_after_seconds=15,
            failure_category=OutboundFailureCategory.RATE_LIMITED.value,
        ),
    ]

    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
    )

    batch_cmd = DeliverOutboundBatchCommand(
        tenant_id="ten_alpha_1",
        connection_id=conn.id,
        stream_name="records_alpha",
        batch_idempotency_prefix="batch_run_100",
        items=[
            DeliverOutboundRecordCommand(
                tenant_id="ten_alpha_1",
                connection_id=conn.id,
                stream_name="records_alpha",
                record_id="REC-1",
                payload={"id": "REC-1"},
            ),
            DeliverOutboundRecordCommand(
                tenant_id="ten_alpha_1",
                connection_id=conn.id,
                stream_name="records_alpha",
                record_id="REC-2",
                payload={"id": "REC-2"},
            ),
            DeliverOutboundRecordCommand(
                tenant_id="ten_alpha_1",
                connection_id=conn.id,
                stream_name="records_alpha",
                record_id="REC-3",
                payload={"id": "REC-3"},
            ),
        ],
    )

    first_batch_res = await use_case.execute_batch(batch_cmd)
    assert first_batch_res.is_ok
    assert first_batch_res.value is not None
    assert first_batch_res.value.delivered_count == 2
    assert first_batch_res.value.retry_scheduled_count == 1
    assert first_batch_res.value.results[2].retry_after_seconds == 15
    assert len(connector.write_calls) == 3

    connector.queued_write_results = [
        WriteResultDTO(
            success=True,
            record_id="REC-3",
            destination_id="SAP-3",
            response_status_code=201,
        )
    ]
    second_batch_res = await use_case.execute_batch(batch_cmd)
    assert second_batch_res.is_ok
    assert second_batch_res.value is not None
    assert second_batch_res.value.delivered_count == 3
    assert second_batch_res.value.deduplicated_count == 2
    assert second_batch_res.value.retry_scheduled_count == 0
    assert len(connector.write_calls) == 4


@pytest.mark.asyncio
async def test_deliver_outbound_record_preserves_retry_after_on_429_rate_limit() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO.from_error(
            UpstreamHttpError(status_code=429, message="Rate limit exceeded"),
            record_id="REC-777",
            response_status_code=429,
            response_headers={"Retry-After": "25"},
            retry_after_seconds=25,
            failure_category=OutboundFailureCategory.RATE_LIMITED.value,
        )
    ]
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
    )

    rate_limit_res = await use_case.execute(
        DeliverOutboundRecordCommand(
            tenant_id="ten_alpha_1",
            connection_id=conn.id,
            stream_name="records_alpha",
            operation="UPSERT",
            payload={"record_id": "REC-777", "amount": 88.4},
            record_id="REC-777",
        )
    )
    assert rate_limit_res.is_ok
    outcome_429 = rate_limit_res.unwrap()
    assert outcome_429.status is OutboundDispatchStatus.RATE_LIMITED
    assert outcome_429.failure_category is OutboundFailureCategory.RATE_LIMITED
    assert outcome_429.retry_after_seconds == 25
    saved_429 = dp_uow.outbound_records.records[outcome_429.outbound_record_id]
    assert saved_429.attempt_number == 1
    assert len(dp_uow.quarantine_records.records) == 0


@pytest.mark.asyncio
async def test_deliver_outbound_record_marks_422_validation_error_as_terminal() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO.from_error(
            UpstreamHttpError(status_code=422, message="Invalid record schema"),
            record_id="REC-777",
            response_status_code=422,
            failure_category=OutboundFailureCategory.VALIDATION_ERROR.value,
        )
    ]
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
    )

    val_res = await use_case.execute(
        DeliverOutboundRecordCommand(
            tenant_id="ten_alpha_1",
            connection_id=conn.id,
            stream_name="records_alpha",
            operation="UPSERT",
            payload={"record_id": "REC-777", "amount": 88.4},
            record_id="REC-777",
        )
    )
    assert val_res.is_ok
    outcome_422 = val_res.unwrap()
    assert outcome_422.status is OutboundDispatchStatus.FAILED
    assert outcome_422.failure_category is OutboundFailureCategory.VALIDATION_ERROR
    assert outcome_422.was_quarantined is True
    assert len(dp_uow.quarantine_records.records) == 1


@pytest.mark.asyncio
async def test_deliver_outbound_record_quarantines_exhausted_5xx_retries() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO.from_error(
            UpstreamHttpError(status_code=503, message="Service Unavailable"),
            record_id="REC-503",
            response_status_code=503,
            failure_category=OutboundFailureCategory.TRANSIENT.value,
        )
    ]
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
        max_delivery_attempts=3,
    )

    exhausted_res = await use_case.execute(
        DeliverOutboundRecordCommand(
            tenant_id="ten_alpha_1",
            connection_id=conn.id,
            stream_name="records_alpha",
            operation="UPSERT",
            payload={"record_id": "REC-503", "amount": 50.0},
            record_id="REC-503",
            attempt_number=3,
        )
    )
    assert exhausted_res.is_ok
    outcome_503 = exhausted_res.unwrap()
    assert outcome_503.status is OutboundDispatchStatus.FAILED
    assert outcome_503.was_quarantined is True
    assert len(dp_uow.quarantine_records.records) == 1


@pytest.mark.asyncio
async def test_deliver_outbound_record_redacts_caller_supplied_headers_in_ledger() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
    )

    cmd = DeliverOutboundRecordCommand(
        tenant_id="ten_alpha_1",
        connection_id=conn.id,
        stream_name="records_alpha",
        operation="CREATE",
        payload={"reading": 450},
        record_id="REC-999",
        idempotency_key="idem-secret-headers-1",
        headers={
            "X-Client-Secret": "super_secret_caller_value",
            "Authorization": "Bearer caller_raw_token",
            "X-Trace-Tag": "visible_tag",
        },
    )

    connector.queued_write_results = [
        WriteResultDTO(
            success=True,
            record_id="REC-999",
            destination_id="EXT-999",
            response_status_code=200,
        )
    ]

    res = await use_case.execute(cmd)
    assert res.is_ok

    assert len(connector.write_calls) == 1
    write_cmd, _ = connector.write_calls[0]
    assert write_cmd.headers["X-Client-Secret"] == "super_secret_caller_value"
    assert write_cmd.headers["Authorization"] == "Bearer caller_raw_token"

    assert res.value is not None
    saved = dp_uow.outbound_records.records[res.value.outbound_record_id]
    assert saved.request_headers["X-Client-Secret"] == REDACTED_SECRET_VALUE
    assert saved.request_headers["Authorization"] == REDACTED_SECRET_VALUE
    assert saved.request_headers["Idempotency-Key"] == "idem-secret-headers-1"


@pytest.mark.asyncio
async def test_deliver_outbound_record_emits_return_leg_inbound_record_for_destination_id() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO(
            success=True,
            record_id="REC-808",
            destination_id="NETSUITE-9981",
            response_status_code=201,
            response_body={"external_id": "NETSUITE-9981"},
            duration_ms=19,
        )
    ]
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
        max_causation_depth=3,
    )

    res = await use_case.execute(
        DeliverOutboundRecordCommand(
            tenant_id="ten_alpha_1",
            connection_id=conn.id,
            stream_name="records_alpha",
            operation="CREATE",
            payload={"record_id": "REC-808", "amount": 120.0},
            record_id="REC-808",
            trace_id="ip_trc_egress_808",
            original_trace_id="ip_trc_origin_001",
            correlation_id="REC-808",
            causation_depth=0,
        )
    )
    assert res.is_ok
    outcome = res.unwrap()
    assert outcome.status is OutboundDispatchStatus.DELIVERED
    assert outcome.return_leg_inbound_record_id is not None

    return_leg = dp_uow.inbound_records.records[outcome.return_leg_inbound_record_id]
    assert return_leg.ingestion_mode is IngestionMode.RETURN_LEG_CALLBACK
    assert return_leg.stream_name == "records_alpha__return_leg"
    assert return_leg.causation_depth == 1
    assert return_leg.parent_trace_id == "ip_trc_egress_808"
    assert return_leg.original_trace_id == "ip_trc_origin_001"
    assert return_leg.request_body is not None
    assert return_leg.request_body["destination_id"] == "NETSUITE-9981"
    assert return_leg.request_body["source_record_id"] == "REC-808"
    assert return_leg.request_body["originating_trace_id"] == "ip_trc_origin_001"

    envelope_vo = ResponseEventEnvelope(
        outbound_record_id=outcome.outbound_record_id,
        source_record_id="REC-808",
        destination_id="NETSUITE-9981",
        connection_id=conn.id,
        app_id="globex_dest",
        stream_name="records_alpha",
        operation="CREATE",
        status_code=201,
        originating_trace_id="ip_trc_origin_001",
        causation_depth=1,
        correlation_id="REC-808",
        response_body={"external_id": "NETSUITE-9981"},
    )
    assert return_leg.request_body == envelope_vo.to_payload()

    created_events = [
        evt for evt in dp_uow.inbound_records.events if isinstance(evt, InboundRecordCreatedEvent)
    ]
    assert len(created_events) == 1
    assert created_events[0].causation_depth == 1
    assert created_events[0].count == 1
    assert created_events[0].ingestion_mode == IngestionMode.RETURN_LEG_CALLBACK.value


@pytest.mark.asyncio
async def test_deliver_outbound_record_suppresses_return_leg_at_max_causation_depth() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO(
            success=True,
            record_id="REC-809",
            destination_id="NETSUITE-9982",
            response_status_code=201,
            response_body={"external_id": "NETSUITE-9982"},
        )
    ]
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
        max_causation_depth=3,
    )

    res = await use_case.execute(
        DeliverOutboundRecordCommand(
            tenant_id="ten_alpha_1",
            connection_id=conn.id,
            stream_name="records_alpha",
            operation="CREATE",
            payload={"record_id": "REC-809", "amount": 95.0},
            record_id="REC-809",
            causation_depth=3,
        )
    )
    assert res.is_ok
    outcome = res.unwrap()
    assert outcome.status is OutboundDispatchStatus.DELIVERED
    assert outcome.return_leg_inbound_record_id is None
    assert len(dp_uow.inbound_records.records) == 0


class _CrashingOnceConnector(FakeBidirectionalConnector):
    def __init__(self, app_id: str) -> None:
        super().__init__(app_id=app_id)
        self.attempts = 0

    async def write_record(
        self,
        stream_name: str,
        command: WriteRecordCommand,
        public_config: JsonDict,
        credentials: JsonDict,
        *,
        tenant_id: str = "",
        connection_id: str = "",
    ) -> WriteResultDTO:
        self.attempts += 1
        if self.attempts == 1:
            raise TimeoutError("transient socket timeout")
        return await super().write_record(
            stream_name=stream_name,
            command=command,
            public_config=public_config,
            credentials=credentials,
            tenant_id=tenant_id,
            connection_id=connection_id,
        )


@pytest.mark.asyncio
async def test_transient_connector_exception_schedules_retry_without_poisoning_idempotency() -> (
    None
):
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = _CrashingOnceConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO(
            success=True,
            record_id="REC-RETRY-1",
            destination_id="ERP-RETRY-1",
            response_status_code=201,
            response_body={"id": "ERP-RETRY-1"},
        )
    ]
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
        max_delivery_attempts=3,
    )
    cmd = DeliverOutboundRecordCommand(
        tenant_id="ten_alpha_1",
        connection_id=conn.id,
        stream_name="records_alpha",
        operation="CREATE",
        payload={"record_id": "REC-RETRY-1"},
        record_id="REC-RETRY-1",
        idempotency_key="idem_transient_retry_1",
        attempt_number=1,
    )

    with pytest.raises(TimeoutError):
        await use_case.execute(cmd)

    persisted = next(iter(dp_uow.outbound_records.records.values()))
    assert persisted.status is OutboundDispatchStatus.RETRY_SCHEDULED
    assert persisted.attempt_number == 2

    retry_res = await use_case.execute(
        DeliverOutboundRecordCommand(
            tenant_id="ten_alpha_1",
            connection_id=conn.id,
            stream_name="records_alpha",
            operation="CREATE",
            payload={"record_id": "REC-RETRY-1"},
            record_id="REC-RETRY-1",
            idempotency_key="idem_transient_retry_1",
            attempt_number=2,
        )
    )
    assert retry_res.is_ok
    outcome = retry_res.unwrap()
    assert outcome.status is OutboundDispatchStatus.DELIVERED
    assert outcome.was_deduplicated is False
    assert outcome.destination_id == "ERP-RETRY-1"


@pytest.mark.asyncio
async def test_http_200_application_error_does_not_mark_delivered() -> None:
    cp_uow = FakeControlPlaneUnitOfWork()
    dp_uow = FakeDataPlaneUnitOfWork()
    cipher = FakeCipher()
    conn = seed_oauth2_connection(cp_uow, cipher, expires_offset_seconds=3600.0)
    token_manager = TokenManagerService(
        control_plane_uow=cp_uow,
        cipher=cipher,
        lock_port=InMemoryTokenRefreshLockAdapter(),
        token_refresher=FakeOAuth2TokenRefresher(),
    )
    connector = FakeBidirectionalConnector(app_id="globex_dest")
    connector.queued_write_results = [
        WriteResultDTO(
            success=False,
            record_id="REC-SOAP-FAULT",
            response_status_code=200,
            response_body={"errors": [{"message": "SOAP fault"}]},
            error_code="SOAP_FAULT",
            error_message="SOAP fault in HTTP 200 envelope",
        )
    ]
    use_case = DeliverOutboundRecordUseCase(
        ledger=build_test_delivery_ledger(dp_uow),
        token_manager=token_manager,
        connectors={"globex_dest": connector},
    )

    res = await use_case.execute(
        DeliverOutboundRecordCommand(
            tenant_id="ten_alpha_1",
            connection_id=conn.id,
            stream_name="records_alpha",
            operation="CREATE",
            payload={"record_id": "REC-SOAP-FAULT"},
            record_id="REC-SOAP-FAULT",
        )
    )
    assert res.is_ok
    outcome = res.unwrap()
    assert outcome.status is OutboundDispatchStatus.FAILED
    assert outcome.was_quarantined is True


@pytest.mark.asyncio
async def test_phase_c_fenced_save_prevents_stale_worker_overwriting_delivered() -> None:
    dp_uow = FakeDataPlaneUnitOfWork()
    ledger = build_test_delivery_ledger(dp_uow)

    record = OutboundRecord.create_pending(
        tenant_id="ten_alpha_1",
        connection_id="conn_dest_1",
        app_id="globex_dest",
        stream_name="records_alpha",
        target_url="https://dest.example/v1/records",
        http_method="POST",
        payload_bytes=b'{"id":"1"}',
        is_inlined=True,
        trace_id="trc_fence_01",
        idempotency_key="idem_fence_01",
        request_body={"id": "1"},
    )
    record.mark_in_flight_attempt(attempt_number=1)
    assert record.in_flight_started_at is not None

    # Simulate a second worker taking over attempt 2 and delivering successfully.
    winner = OutboundRecord.create_pending(
        tenant_id="ten_alpha_1",
        connection_id="conn_dest_1",
        app_id="globex_dest",
        stream_name="records_alpha",
        target_url="https://dest.example/v1/records",
        http_method="POST",
        payload_bytes=b'{"id":"1"}',
        is_inlined=True,
        trace_id="trc_fence_01",
        idempotency_key="idem_fence_01",
        request_body={"id": "1"},
    )
    winner.id = record.id
    winner.sent_at = record.sent_at
    winner.mark_in_flight_attempt(attempt_number=2)
    winner.mark_delivered(response_status_code=201, duration_ms=12)
    await dp_uow.outbound_records.save(winner)

    # Stale worker from attempt 1 attempts to commit a failure via fenced save_and_commit.
    record.mark_failed(error_message="stale timeout", response_status_code=504)
    save_res = await ledger.save_and_commit(
        record,
        shard_info=("shard_01", "in-memory://shard-01"),
        expected_attempt_number=1,
    )
    assert save_res.is_ok
    assert save_res.unwrap() is False
    assert record.trace_events == []
    assert record.domain_events == []
    persisted = await dp_uow.outbound_records.get_by_id(record.id, "ten_alpha_1")
    assert persisted is not None
    assert persisted.status == OutboundDispatchStatus.DELIVERED
    assert persisted.attempt_number == 2
