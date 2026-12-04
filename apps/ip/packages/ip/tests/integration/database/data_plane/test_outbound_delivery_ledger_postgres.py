"""Narrow Integration Tests for OutboundDeliveryLedgerService against real PostgreSQL."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from database.types import TenantSession
from ip.engine.application.use_cases.delivery.outbound_delivery_ledger_service import (
    OutboundDeliveryLedgerService,
    RecordHttpDeliveryOutcomeCommand,
    StageOutboundIntentCommand,
)
from ip.engine.bootstrap.container import create_ip_data_plane_uow
from ip.engine.domain.constants import REDACTED_SECRET_VALUE
from ip.engine.domain.dispatch.enums import HttpWriteOperation, OutboundDispatchStatus
from ip.engine.domain.exceptions import Result, TenantShardNotFoundError
from ip.engine.domain.trace.enums import IpTraceEventType
from ip.engine.ports.outbound.uow import (
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

pytestmark = pytest.mark.integration


class _SessionScopedDataPlaneUowProvider(IpDataPlaneUnitOfWorkProviderPort):
    """Test-only UoW provider binding OutboundDeliveryLedgerService to a SAVEPOINT TenantSession."""

    def __init__(self, tenant_session: TenantSession) -> None:
        self._tenant_session = tenant_session

    async def resolve_shard_info(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        _ = tenant_id
        return Result.ok(("shard_local", "postgresql+asyncpg://local/savepoint"))

    @contextlib.asynccontextmanager
    async def get_data_plane_uow(
        self,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        _ = (tenant_id, shard_id, shard_dsn)
        uow = create_ip_data_plane_uow(self._tenant_session)
        yield uow


@pytest.mark.asyncio
async def test_outbound_delivery_ledger_merges_composite_pk_row_in_postgres(
    tenant_session: TenantSession,
) -> None:
    tenant_id = "ten_dp_outbound_ledger_01"
    trace_id = "ip_trc_outbound_ledger_01"
    fixed_time = datetime(2026, 7, 1, 10, 30, 0, tzinfo=UTC)

    provider = _SessionScopedDataPlaneUowProvider(tenant_session)
    ledger = OutboundDeliveryLedgerService(
        dp_uow_provider=provider,
        clock=lambda: fixed_time,
    )

    staged_res = await ledger.stage_in_flight(
        StageOutboundIntentCommand(
            tenant_id=tenant_id,
            connection_id="conn_dest_pg_01",
            app_id="http",
            stream_name="records",
            target_url="https://dest.example.com/api/records",
            http_method="POST",
            operation=HttpWriteOperation.CREATE.value,
            trace_id=trace_id,
            correlation_id="REC-PG-01",
            idempotency_key="idem_pg_01",
            attempt_number=1,
            request_headers={"Authorization": "Bearer secret", "Content-Type": "application/json"},
            request_bytes=b'{"record_id":"REC-PG-01"}',
            parsed_request_body={"record_id": "REC-PG-01"},
        )
    )
    assert staged_res.is_ok
    staged = staged_res.unwrap()
    assert staged.short_circuited_delivery is None
    assert staged.record.status is OutboundDispatchStatus.IN_FLIGHT

    delivery_result = await ledger.record_http_outcome(
        RecordHttpDeliveryOutcomeCommand(
            record=staged.record,
            target_url="https://dest.example.com/api/records",
            status_code=200,
            response_headers={"X-Request-Id": "req_pg_01", "Set-Cookie": "session=secret"},
            response_bytes=b'{"id":"EXT-PG-99","status":"POSTED"}',
            parsed_response_body={"id": "EXT-PG-99", "status": "POSTED"},
            duration_ms=85,
            external_record_id="EXT-PG-99",
            request_id="req_pg_01",
        )
    )
    assert delivery_result.status_code == 200
    assert delivery_result.external_id == "EXT-PG-99"

    # Verify PostgreSQL contains exactly ONE merged row with both request + response captured.
    uow = create_ip_data_plane_uow(tenant_session)
    persisted = await uow.outbound_records.get_by_trace_id(trace_id=trace_id, tenant_id=tenant_id)
    assert len(persisted) == 1
    row = persisted[0]
    assert row.id == staged.record.id
    assert row.sent_at == fixed_time
    assert row.status is OutboundDispatchStatus.DELIVERED
    assert row.request_headers["Authorization"] == REDACTED_SECRET_VALUE
    assert row.request_body == {"record_id": "REC-PG-01"}
    assert row.response_status_code == 200
    assert row.response_body == {"id": "EXT-PG-99", "status": "POSTED"}
    assert row.response_headers is not None
    assert row.response_headers["Set-Cookie"] == REDACTED_SECRET_VALUE
    assert row.external_record_id == "EXT-PG-99"
    assert row.duration_ms == 85

    trace_events = await uow.traces.list_trace_events(tenant_id, trace_id)
    event_types = [ev.event_type for ev in trace_events]
    assert IpTraceEventType.DISPATCH_PENDING.value in event_types
    assert IpTraceEventType.DISPATCH_DELIVERED.value in event_types

    # Verify idempotency short-circuit against the persisted PostgreSQL row.
    dedup_res = await ledger.stage_in_flight(
        StageOutboundIntentCommand(
            tenant_id=tenant_id,
            connection_id="conn_dest_pg_01",
            app_id="http",
            stream_name="records",
            target_url="https://dest.example.com/api/records",
            http_method="POST",
            operation=HttpWriteOperation.CREATE.value,
            trace_id=trace_id,
            correlation_id="REC-PG-01",
            idempotency_key="idem_pg_01",
            attempt_number=2,
            request_headers={},
            request_bytes=b'{"record_id":"REC-PG-01"}',
            parsed_request_body={"record_id": "REC-PG-01"},
        )
    )
    assert dedup_res.is_ok
    dedup = dedup_res.unwrap()
    assert dedup.was_deduplicated is True
    assert dedup.short_circuited_delivery is not None
    assert dedup.short_circuited_delivery.external_id == "EXT-PG-99"
