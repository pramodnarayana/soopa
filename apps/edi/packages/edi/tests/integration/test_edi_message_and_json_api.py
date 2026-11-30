import pytest
from httpx import AsyncClient
from seedwork import generate_id
from sqlalchemy.ext.asyncio import AsyncSession

from edi.adapters.outbound.database.models.data_plane import (
    PartnerAccount as DpPartnerAccount,
)
from edi.adapters.outbound.database.models.data_plane import (
    TradingPartner as DpTradingPartner,
)
from edi.bootstrap.container import create_edi_data_plane_uow
from edi.domain.routing.enums import ConnectionType, EdiDirection
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus
from edi.domain.transaction.gateway_receipt import ApiGatewayReceipt
from edi.testing.fakes.pipeline_fakes import InMemoryStorageAdapter

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_edi_json_submission_visible_in_transactions_list(
    client: AsyncClient,
    tenant_db_session: AsyncSession,
) -> None:
    """Submits an outbound EDI JSON message and verifies it appears in the transactions list."""
    partner_id = generate_id("tp")
    account_code = f"walmart_{generate_id('id')[:6]}"
    tenant_db_session.add(
        DpTradingPartner(
            id=partner_id,
            tenant_id="1",
            name="Walmart Test Partner",
            status="ACTIVE",
        )
    )
    await tenant_db_session.flush()
    tenant_db_session.add(
        DpPartnerAccount(
            id=generate_id("edi_acct"),
            tenant_id="1",
            trading_partner_id=partner_id,
            account_id=account_code,
            name="Walmart Test Account",
            status="ACTIVE",
        )
    )
    await tenant_db_session.flush()

    po_num = f"PO-{generate_id('id')[:8]}"
    payload = {
        "account_id": account_code,
        "transaction_type": "850",
        "payload": {
            "transaction_type": "850",
            "BEG": {"BEG03": po_num, "BEG05": "20260725"},
            "items": [{"sku": "ITEM01", "qty": 10}],
        },
    }

    res_post = await client.post("/api/v1/edi_json", json=payload)
    assert res_post.status_code == 202, f"Failed to submit outbound EDI JSON: {res_post.text}"
    response_data = res_post.json()
    assert response_data["status"] == "ACCEPTED"
    trace_id = response_data["trace_id"]
    assert trace_id is not None

    res_list = await client.get(
        f"/api/v1/tenants/1/edi/transactions?search={po_num}&direction=OUTBOUND"
    )
    assert res_list.status_code == 200, f"Failed to list transactions: {res_list.text}"
    body = res_list.json()
    assert body["total_count"] >= 1
    assert any(item["trace_id"] == trace_id for item in body["items"])


async def _seed_inbound_trace(tenant_db_session: AsyncSession) -> tuple[str, str]:
    tenant_id = "1"
    trace_id = generate_id("id")
    sender_id = f"SENDER_{generate_id('id')[:6]}"
    receiver_id = f"RECV_{generate_id('id')[:6]}"
    msg_id_val = f"MSG_{generate_id('id')[:6]}"

    uow = create_edi_data_plane_uow(
        tenant_session=tenant_db_session, storage=InMemoryStorageAdapter()
    )
    async with uow:
        await uow.edi_messages.save(
            EdiMessage(
                id=generate_id("id"),
                trace_id=trace_id,
                tenant_id=tenant_id,
                direction=EdiDirection.INBOUND,
                connection_type=ConnectionType.AS2,
                sender_id=sender_id,
                receiver_id=receiver_id,
                message_id=msg_id_val,
                transaction_type="850",
                format_standard="X12",
                edi_data="ISA*00*...~GS*PO*...~ST*850*0001~SE*1*0001~GE*1*1~IEA*1*1~",
                status=MessageStatus.RECEIVED,
            )
        )
        await uow.edi_jsons.save(
            EdiJson(
                id=generate_id("id"),
                trace_id=trace_id,
                tenant_id=tenant_id,
                direction=EdiDirection.INBOUND,
                transaction_type="850",
                payload={"po_number": "PO-999"},
                status=MessageStatus.TRANSFORMED,
            )
        )
        await uow.api_gateway_receipts.save(
            ApiGatewayReceipt(
                id=generate_id("id"),
                trace_id=trace_id,
                tenant_id=tenant_id,
                direction=EdiDirection.INBOUND,
                http_status_code=200,
                payload={"po_number": "PO-999"},
                status=MessageStatus.SUCCESS,
            )
        )
        await uow.commit()
    return trace_id, sender_id


async def test_seeded_edi_message_visible_in_transactions_list(
    client: AsyncClient,
    tenant_db_session: AsyncSession,
) -> None:
    """Verifies a seeded delivered inbound trace appears in the unified transactions list."""
    trace_id, sender_id = await _seed_inbound_trace(tenant_db_session)

    res_list = await client.get(
        f"/api/v1/tenants/1/edi/transactions?search={sender_id}&status=DELIVERED"
    )
    assert res_list.status_code == 200, f"Failed to list transactions: {res_list.text}"
    list_payload = res_list.json()
    assert list_payload["total_count"] >= 1
    assert any(
        tx["trace_id"] == str(trace_id) and tx["overall_status"] == "DELIVERED"
        for tx in list_payload["items"]
    )


async def test_seeded_edi_message_returns_transaction_detail(
    client: AsyncClient,
    tenant_db_session: AsyncSession,
) -> None:
    """Verifies transaction detail aggregates EdiMessage, EdiJson, and ApiGateway records."""
    trace_id, sender_id = await _seed_inbound_trace(tenant_db_session)

    res_detail = await client.get(f"/api/v1/tenants/1/edi/transactions/{trace_id}")
    assert res_detail.status_code == 200, f"Failed to get transaction detail: {res_detail.text}"
    detail = res_detail.json()
    assert detail["edi_message"]["trace_id"] == str(trace_id)
    assert detail["edi_message"]["sender_id"] == sender_id
    assert len(detail["edi_json"]) == 1
    assert detail["edi_json"][0]["transaction_type"] == "850"
    assert detail["edi_json"][0]["status"] == MessageStatus.TRANSFORMED
    assert len(detail["api_gateway"]) == 1
    assert detail["api_gateway"][0]["http_status_code"] == 200
    assert detail["api_gateway"][0]["status"] == MessageStatus.SUCCESS
    assert isinstance(detail["trace_events"], list)
