"""Narrow PostgreSQL integration tests for SqlAlchemyBusinessJsonRepository and summary error scoping."""

from __future__ import annotations

import pytest
from database.types import TenantSession
from seedwork.utils import generate_id
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from edi.adapters.outbound.database.data_plane.business_json_repository import (
    SqlAlchemyBusinessJsonRepository,
)
from edi.adapters.outbound.database.data_plane.edi_json_repository import (
    SqlAlchemyEdiJsonRepository,
)
from edi.adapters.outbound.database.data_plane.transaction_query_repository import (
    SqlAlchemyTransactionQueryRepository,
)
from edi.domain.canonical import LoadTender204
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.enums import MessageStatus, OutboundPayloadFormat
from edi.domain.transaction.summary import TransactionListCriteria, TransactionOverallStatus
from edi.testing.fakes.pipeline_fakes import InMemoryStorageAdapter

pytestmark = pytest.mark.integration


async def _bind_tenant_rls(session: AsyncSession, tenant_id: str) -> None:
    """Scope PostgreSQL transaction-local RLS GUC to the isolated test tenant."""
    await session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": tenant_id},
    )


def _sample_business_json(
    *,
    tenant_id: str,
    trace_id: str,
    doc_index: int = 0,
    status: MessageStatus = MessageStatus.RECEIVED,
    idempotency_key: str | None = None,
    error_code: str | None = None,
    status_message: str | None = None,
) -> BusinessJson:
    metadata: dict[str, object] = {"load_number": "LOAD-500"}
    if idempotency_key is not None:
        metadata["_idempotency_key"] = idempotency_key
    return BusinessJson(
        id=generate_id("edi_biz_json"),
        tenant_id=tenant_id,
        trace_id=trace_id,
        original_trace_id=trace_id,
        direction=EdiDirection.OUTBOUND,
        doc_index=doc_index,
        document_type=LoadTender204.DOCUMENT_TYPE,
        schema_version=LoadTender204.SCHEMA_VERSION,
        transaction_type="204",
        standard="x12",
        status=status,
        error_code=error_code,
        status_message=status_message,
        business_metadata=metadata,
        payload={
            "schema_version": "1.0",
            "document_type": "load_tender",
            "shipment_id": f"SHIP-{doc_index}",
            "stops": [{"sequence": 1, "stop_type": "LOAD"}],
        },
    )


async def test_save_inserts_business_json_and_drains_events(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyBusinessJsonRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    record = _sample_business_json(tenant_id=tenant_id, trace_id=trace_id)
    record.request_transformation(
        trading_partner_id="tp_1",
        source_format=OutboundPayloadFormat.BUSINESS_JSON,
    )
    record.record_received()

    envelopes = await repo.save(record)
    loaded = await repo.get_by_id(tenant_id, record.id)

    assert len(envelopes) == 1
    assert loaded is not None
    assert loaded.id == record.id
    assert loaded.trace_id == trace_id
    assert loaded.document_type == LoadTender204.DOCUMENT_TYPE
    assert loaded.payload is not None
    assert loaded.payload["shipment_id"] == "SHIP-0"


async def test_save_upserts_existing_business_json_by_composite_key(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyBusinessJsonRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    first = _sample_business_json(tenant_id=tenant_id, trace_id=trace_id, doc_index=0)
    await repo.save(first)

    replacement = _sample_business_json(
        tenant_id=tenant_id,
        trace_id=trace_id,
        doc_index=0,
        status=MessageStatus.DELIVERED,
    )
    await repo.save(replacement)

    rows = await repo.get_by_trace_id(trace_id, tenant_id=tenant_id)
    assert len(rows) == 1
    assert rows[0].status == MessageStatus.DELIVERED


async def test_get_by_trace_id_orders_by_doc_index_ascending(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyBusinessJsonRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    await repo.save(_sample_business_json(tenant_id=tenant_id, trace_id=trace_id, doc_index=1))
    await repo.save(_sample_business_json(tenant_id=tenant_id, trace_id=trace_id, doc_index=0))

    rows = await repo.get_by_trace_id(trace_id, tenant_id=tenant_id)
    assert [row.doc_index for row in rows] == [0, 1]


async def test_get_by_idempotency_key_returns_matching_record(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyBusinessJsonRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    record = _sample_business_json(
        tenant_id=tenant_id, trace_id=trace_id, idempotency_key="idem-biz-999"
    )
    await repo.save(record)

    found = await repo.get_by_idempotency_key(tenant_id, "idem-biz-999")
    assert found is not None
    assert found.id == record.id


async def test_update_status_clears_stale_error_fields_on_non_failed_status(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyBusinessJsonRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    record = _sample_business_json(
        tenant_id=tenant_id,
        trace_id=trace_id,
        status=MessageStatus.FAILED,
        error_code="CANONICAL_MAPPING_FAILED",
        status_message="Stale error",
    )
    await repo.save(record)

    await repo.update_status(trace_id, MessageStatus.PARSED)

    rows = await repo.get_by_trace_id(trace_id, tenant_id=tenant_id)
    assert len(rows) == 1
    assert rows[0].status == MessageStatus.PARSED
    assert rows[0].error_code is None
    assert rows[0].status_message is None
    assert rows[0].error_details is None


async def test_update_non_failed_status_preserves_failed_and_error_rows(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    failed_trace = generate_id("test_trace")
    error_trace = generate_id("test_trace")
    pending_trace = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyBusinessJsonRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    await repo.save(
        _sample_business_json(
            tenant_id=tenant_id, trace_id=failed_trace, status=MessageStatus.FAILED
        )
    )
    await repo.save(
        _sample_business_json(tenant_id=tenant_id, trace_id=error_trace, status=MessageStatus.ERROR)
    )
    await repo.save(
        _sample_business_json(
            tenant_id=tenant_id, trace_id=pending_trace, status=MessageStatus.TRANSFORMED
        )
    )

    await repo.update_non_failed_status(failed_trace, MessageStatus.DELIVERED)
    await repo.update_non_failed_status(error_trace, MessageStatus.DELIVERED)
    await repo.update_non_failed_status(pending_trace, MessageStatus.DELIVERED)

    assert (await repo.get_by_trace_id(failed_trace, tenant_id=tenant_id))[
        0
    ].status == MessageStatus.FAILED
    assert (await repo.get_by_trace_id(error_trace, tenant_id=tenant_id))[
        0
    ].status == MessageStatus.ERROR
    assert (await repo.get_by_trace_id(pending_trace, tenant_id=tenant_id))[
        0
    ].status == MessageStatus.DELIVERED


async def test_increment_replay_count_updates_only_matching_tenant_traces(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_a = generate_id("test_trace")
    trace_b = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    repo = SqlAlchemyBusinessJsonRepository(
        TenantSession(tenant_db_session), InMemoryStorageAdapter()
    )
    await repo.save(_sample_business_json(tenant_id=tenant_id, trace_id=trace_a))
    await repo.save(_sample_business_json(tenant_id=tenant_id, trace_id=trace_b))

    await repo.increment_replay_count(tenant_id, [trace_a])

    assert (await repo.get_by_trace_id(trace_a, tenant_id=tenant_id))[0].replay_count == 1
    assert (await repo.get_by_trace_id(trace_b, tenant_id=tenant_id))[0].replay_count == 0


async def test_transaction_query_suppresses_business_json_errors_when_edi_json_present(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    storage = InMemoryStorageAdapter()
    biz_repo = SqlAlchemyBusinessJsonRepository(TenantSession(tenant_db_session), storage)
    json_repo = SqlAlchemyEdiJsonRepository(TenantSession(tenant_db_session), storage)
    query_repo = SqlAlchemyTransactionQueryRepository(TenantSession(tenant_db_session))

    await biz_repo.save(
        _sample_business_json(
            tenant_id=tenant_id,
            trace_id=trace_id,
            status=MessageStatus.FAILED,
            error_code="CANONICAL_SCHEMA_INVALID",
            status_message="Stale canonical error",
        )
    )
    await json_repo.save(
        EdiJson(
            id=generate_id("edi_json"),
            trace_id=trace_id,
            tenant_id=tenant_id,
            direction=EdiDirection.OUTBOUND,
            status=MessageStatus.FAILED,
            transaction_type="204",
            standard="x12",
            error_code=None,
            status_message=None,
            payload={"B2": {"B204": "SHIP-0"}},
        )
    )

    page = await query_repo.list_transactions(TransactionListCriteria(tenant_id=tenant_id))
    assert len(page.items) == 1
    assert page.items[0].overall_status == TransactionOverallStatus.FAILED
    assert page.items[0].error_code is None
    assert page.items[0].status_message is None


async def test_transaction_query_suppresses_error_fields_when_overall_status_succeeded(
    tenant_db_session: AsyncSession,
) -> None:
    tenant_id = generate_id("test_ten")
    trace_id = generate_id("test_trace")
    await _bind_tenant_rls(tenant_db_session, tenant_id)

    storage = InMemoryStorageAdapter()
    biz_repo = SqlAlchemyBusinessJsonRepository(TenantSession(tenant_db_session), storage)
    query_repo = SqlAlchemyTransactionQueryRepository(TenantSession(tenant_db_session))

    await biz_repo.save(
        _sample_business_json(
            tenant_id=tenant_id,
            trace_id=trace_id,
            status=MessageStatus.TRANSFORMED,
            error_code="STALE_ERR",
            status_message="Stale warning",
        )
    )

    page = await query_repo.list_transactions(TransactionListCriteria(tenant_id=tenant_id))
    assert len(page.items) == 1
    assert page.items[0].overall_status == TransactionOverallStatus.IN_PROGRESS
    assert page.items[0].error_code is None
    assert page.items[0].status_message is None
