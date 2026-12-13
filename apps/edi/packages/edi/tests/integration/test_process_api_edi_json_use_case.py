import json
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from seedwork.utils import generate_id
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from edi.adapters.outbound.database.models.data_plane import (
    PartnerAccount as OrmPartnerAccount,
)
from edi.adapters.outbound.database.models.data_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.application.use_cases.process_api_edi_json_use_case import (
    ProcessApiEdiJsonCommand,
    ProcessApiEdiJsonUseCase,
)
from edi.bootstrap.container import create_edi_data_plane_uow
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import OutboundPayloadFormat
from edi.testing.fakes.pipeline_fakes import FakeOutboxPublisher, InMemoryStorageAdapter

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def tenant_session(tenant_db_connection):
    SessionLocal = async_sessionmaker(
        bind=tenant_db_connection,
        expire_on_commit=False,
        class_=AsyncSession,
        info={"session_type": "tenant"},
        join_transaction_mode="create_savepoint",
    )
    async with SessionLocal() as session:
        yield session


async def _seed_account(session: AsyncSession, *, tenant_id: str, account_id: str = "saia") -> str:
    now = datetime.now(UTC)
    partner_id = generate_id(DomainIdPrefix.EDI_TRADING_PARTNER)
    session.add(
        OrmTradingPartner(
            id=partner_id,
            tenant_id=tenant_id,
            name="Cleo Saia",
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
    )
    await session.flush()
    session.add(
        OrmPartnerAccount(
            id=generate_id(DomainIdPrefix.EDI_PARTNER_ACCOUNT),
            tenant_id=tenant_id,
            trading_partner_id=partner_id,
            account_id=account_id,
            name="Saia",
            status="ACTIVE",
            created_at=now,
            updated_at=now,
        )
    )
    await session.flush()
    return partner_id


@pytest.mark.asyncio
async def test_process_api_edi_json_success(tenant_session):
    uow = create_edi_data_plane_uow(tenant_session, InMemoryStorageAdapter())
    svc = ProcessApiEdiJsonUseCase(uow, publisher=FakeOutboxPublisher())

    tenant_id = generate_id(DomainIdPrefix.TENANT)
    await _seed_account(tenant_session, tenant_id=tenant_id, account_id="saia")
    trace_id = (
        await svc.process_api_edi_json(
            ProcessApiEdiJsonCommand(
                tenant_id=tenant_id,
                account_id="saia",
                payload={"transaction_type": "204", "shipment_id": "SHP001"},
            )
        )
    ).unwrap()

    assert trace_id is not None

    result = await tenant_session.execute(
        text(
            "SELECT transaction_type, payload, account_id FROM edi_json WHERE trace_id = :trace_id"
        ),
        {"trace_id": trace_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "204"
    assert row[1]["transaction_type"] == "204"
    assert row[2] == "saia"

    outbox_result = await tenant_session.execute(
        text(
            "SELECT event_type, payload FROM outbox WHERE event_type = 'TRANSFORMATION_REQUESTED' AND payload->>'trace_id' = :trace_id"
        ),
        {"trace_id": trace_id},
    )
    outbox_row = outbox_result.fetchone()
    assert outbox_row is not None
    assert outbox_row[0] == "TRANSFORMATION_REQUESTED"

    outbox_payload = outbox_row[1]
    if isinstance(outbox_payload, str):
        outbox_payload = json.loads(outbox_payload)
    assert outbox_payload["trace_id"] == trace_id


@pytest.mark.asyncio
async def test_process_api_edi_json_heading(tenant_session):
    uow = create_edi_data_plane_uow(tenant_session, InMemoryStorageAdapter())
    svc = ProcessApiEdiJsonUseCase(uow, publisher=FakeOutboxPublisher())

    tenant_id = generate_id(DomainIdPrefix.TENANT)
    await _seed_account(tenant_session, tenant_id=tenant_id, account_id="saia")
    trace_id = (
        await svc.process_api_edi_json(
            ProcessApiEdiJsonCommand(
                tenant_id=tenant_id,
                account_id="saia",
                payload=[
                    {
                        "heading": {
                            "transaction_set_header_ST": {"transaction_set_identifier_code": "850"}
                        }
                    }
                ],
            )
        )
    ).unwrap()
    assert trace_id is not None

    result = await tenant_session.execute(
        text("SELECT transaction_type FROM edi_json WHERE trace_id = :trace_id"),
        {"trace_id": trace_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "850"


@pytest.mark.asyncio
async def test_process_api_edi_json_st_segment(tenant_session):
    uow = create_edi_data_plane_uow(tenant_session, InMemoryStorageAdapter())
    svc = ProcessApiEdiJsonUseCase(uow, publisher=FakeOutboxPublisher())

    tenant_id = generate_id(DomainIdPrefix.TENANT)
    await _seed_account(tenant_session, tenant_id=tenant_id, account_id="saia")
    trace_id = (
        await svc.process_api_edi_json(
            ProcessApiEdiJsonCommand(
                tenant_id=tenant_id,
                account_id="saia",
                payload=[{"ST": {"ST01": "855"}}],
            )
        )
    ).unwrap()
    assert trace_id is not None

    result = await tenant_session.execute(
        text("SELECT transaction_type FROM edi_json WHERE trace_id = :trace_id"),
        {"trace_id": trace_id},
    )
    row = result.fetchone()
    assert row is not None
    assert row[0] == "855"


@pytest.mark.asyncio
async def test_process_api_edi_json_list_fans_out_rows(tenant_session):
    uow = create_edi_data_plane_uow(tenant_session, InMemoryStorageAdapter())
    svc = ProcessApiEdiJsonUseCase(uow, publisher=FakeOutboxPublisher())

    tenant_id = generate_id(DomainIdPrefix.TENANT)
    p_id = await _seed_account(tenant_session, tenant_id=tenant_id, account_id="saia")
    payload = [
        {"ST": {"ST01": "850"}, "BEG": {"BEG03": "123"}, "foo": "bar"},
        {"ST": {"ST01": "850"}, "BEG": {"BEG03": "456"}, "foo": "baz"},
    ]
    trace_id = (
        await svc.process_api_edi_json(
            ProcessApiEdiJsonCommand(
                tenant_id=tenant_id,
                account_id="saia",
                payload=payload,
            )
        )
    ).unwrap()
    assert trace_id is not None

    result = await tenant_session.execute(
        text(
            "SELECT doc_index, business_metadata FROM edi_json WHERE trace_id = :trace_id ORDER BY doc_index"
        ),
        {"trace_id": trace_id},
    )
    rows = result.fetchall()
    assert len(rows) == 2
    assert rows[0][0] == 0
    assert rows[1][0] == 1
    meta_0 = json.loads(rows[0][1]) if isinstance(rows[0][1], str) else rows[0][1]
    meta_1 = json.loads(rows[1][1]) if isinstance(rows[1][1], str) else rows[1][1]
    assert meta_0 == {
        "po_number": "123",
        "business_reference": "123",
        "_routing": {"trading_partner_id": p_id},
    }
    assert meta_1 == {
        "po_number": "456",
        "business_reference": "456",
        "_routing": {"trading_partner_id": p_id},
    }


@pytest.mark.asyncio
async def test_process_api_business_json_rejects_invalid_schema(tenant_session) -> None:
    uow = create_edi_data_plane_uow(tenant_session, InMemoryStorageAdapter())
    svc = ProcessApiEdiJsonUseCase(uow, publisher=FakeOutboxPublisher())

    tenant_id = generate_id(DomainIdPrefix.TENANT)
    await _seed_account(tenant_session, tenant_id=tenant_id, account_id="saia")

    invalid_res = await svc.process_api_edi_json(
        ProcessApiEdiJsonCommand(
            tenant_id=tenant_id,
            account_id="saia",
            payload={"schema_version": "1.0", "document_type": "load_tender"},
        )
    )
    assert invalid_res.is_err
    assert invalid_res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


@pytest.mark.asyncio
async def test_process_api_business_json_persists_batch(tenant_session) -> None:
    uow = create_edi_data_plane_uow(tenant_session, InMemoryStorageAdapter())
    svc = ProcessApiEdiJsonUseCase(uow, publisher=FakeOutboxPublisher())

    tenant_id = generate_id(DomainIdPrefix.TENANT)
    await _seed_account(tenant_session, tenant_id=tenant_id, account_id="saia")

    valid_doc_0 = {
        "schema_version": "1.0",
        "document_type": "load_tender",
        "standard": "x12",
        "transaction_type": "204",
        "shipment_id": "SHIP-PG-0",
        "stops": [{"sequence": 1, "stop_type": "Load"}],
    }
    valid_doc_1 = {**valid_doc_0, "shipment_id": "SHIP-PG-1"}
    ok_res = await svc.process_api_edi_json(
        ProcessApiEdiJsonCommand(
            tenant_id=tenant_id,
            account_id="saia",
            payload=[valid_doc_0, valid_doc_1],
            idempotency_key="idem-biz-pg-1",
        )
    )
    assert ok_res.is_ok
    trace_id = ok_res.unwrap()

    biz_rows = (
        await tenant_session.execute(
            text(
                "SELECT doc_index, document_type, transaction_type FROM business_json "
                "WHERE trace_id = :trace_id ORDER BY doc_index"
            ),
            {"trace_id": trace_id},
        )
    ).fetchall()
    assert [(r[0], r[1], r[2]) for r in biz_rows] == [
        (0, "load_tender", "204"),
        (1, "load_tender", "204"),
    ]

    edi_rows = (
        await tenant_session.execute(
            text("SELECT id FROM edi_json WHERE trace_id = :trace_id"),
            {"trace_id": trace_id},
        )
    ).fetchall()
    assert edi_rows == []

    replay_res = await svc.process_api_edi_json(
        ProcessApiEdiJsonCommand(
            tenant_id=tenant_id,
            account_id="saia",
            payload=[valid_doc_0, valid_doc_1],
            idempotency_key="idem-biz-pg-1",
        )
    )
    assert replay_res.is_ok
    assert replay_res.unwrap() == trace_id

    outbox_row = (
        await tenant_session.execute(
            text(
                "SELECT payload FROM outbox WHERE event_type = 'TRANSFORMATION_REQUESTED' "
                "AND payload->>'trace_id' = :trace_id"
            ),
            {"trace_id": trace_id},
        )
    ).fetchone()
    assert outbox_row is not None
    ob_payload = json.loads(outbox_row[0]) if isinstance(outbox_row[0], str) else outbox_row[0]
    assert ob_payload["source_format"] == OutboundPayloadFormat.BUSINESS_JSON.value
