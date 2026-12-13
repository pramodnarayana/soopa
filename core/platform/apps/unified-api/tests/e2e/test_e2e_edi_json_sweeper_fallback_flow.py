import httpx
import pytest
from edi.adapters.outbound.database.models.data_plane import (
    DataPlaneOutbox,
    EdiJson,
    PartnerAccount,
    TradingPartner,
)
from outbox.domain.constants import OutboxStatus
from seedwork.utils import generate_id
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_e2e_unified_api_ingress_to_outbox(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """
    E2E flow:
    1. Seed tenant TradingPartner & active PartnerAccount in Data Plane.
    2. HTTP POST to /api/v1/edi_json using agreed account_id.
    3. Assert EdiJson and DataPlaneOutbox (PENDING) records exist.
    """
    tenant_id = seeded_api_token["tenant_id"]

    partner_id = generate_id("tp")
    account_code = f"e2e_acct_{generate_id('id')[:6]}"
    async with db_session_factory() as session:
        session.add(
            TradingPartner(
                id=partner_id,
                tenant_id=tenant_id,
                name="E2E Partner",
                status="ACTIVE",
            )
        )
        await session.flush()
        session.add(
            PartnerAccount(
                id=generate_id("edi_acct"),
                tenant_id=tenant_id,
                trading_partner_id=partner_id,
                account_id=account_code,
                name="E2E Account",
                status="ACTIVE",
            )
        )
        await session.commit()

    # 1. HTTP Ingress (Unified API)
    payload = {
        "account_id": account_code,
        "transaction_type": "850",
        "payload": {"key": "value"},
    }

    response = await auth_client.post("/api/v1/edi_json", json=payload)

    assert response.status_code == 202, response.text
    response_data = response.json()
    assert "trace_id" in response_data
    trace_id = response_data["trace_id"]

    # 2. Persistence Assertion (Read directly from database)
    async with db_session_factory() as session:
        edi_json_result = await session.execute(select(EdiJson).where(EdiJson.trace_id == trace_id))
        edi_json_record = edi_json_result.scalar_one_or_none()
        assert edi_json_record is not None
        assert edi_json_record.account_id == account_code

        outbox_result = await session.execute(
            select(DataPlaneOutbox).where(DataPlaneOutbox.tenant_id == tenant_id)
        )
        outbox_events = outbox_result.scalars().all()
        assert len(outbox_events) == 1

        outbox_event = outbox_events[0]
        assert outbox_event.status == OutboxStatus.PENDING.value
