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
async def test_process_api_edi_json_list_extraction(tenant_session):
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
        text("SELECT business_metadata FROM edi_json WHERE trace_id = :trace_id"),
        {"trace_id": trace_id},
    )
    row = result.fetchone()
    assert row is not None

    business_metadata = row[0]
    if isinstance(business_metadata, str):
        business_metadata = json.loads(business_metadata)

    assert business_metadata == {
        "po_number": ["123", "456"],
        "business_reference": ["123", "456"],
        "_routing": {"trading_partner_id": p_id},
    }
