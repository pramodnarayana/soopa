import pytest
from httpx import AsyncClient
from seedwork import generate_id

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_create_inbound_route_rejects_unknown_foreign_keys(client: AsyncClient) -> None:
    payload = {
        "trading_partner_id": generate_id("tp"),
        "as2_connection_id": generate_id("as2c"),
        "sftp_connection_id": None,
        "transaction_type": "850",
        "name": "Integration Test Inbound Route",
        "isa_sender_id": "SND",
        "isa_receiver_id": "RCV",
    }

    response = await client.post("/api/v1/tenants/1/edi/inbound-routes", json=payload)
    assert response.status_code in (400, 422), (
        f"Expected FK constraint error, got {response.status_code}: {response.text}"
    )


async def test_create_outbound_route_rejects_unknown_foreign_keys(client: AsyncClient) -> None:
    payload = {
        "trading_partner_id": generate_id("tp"),
        "as2_connection_id": generate_id("as2c"),
        "name": "Integration Test Outbound Route",
    }

    response = await client.post("/api/v1/tenants/1/edi/outbound-routes", json=payload)
    # FK constraint error should return 400 or 422 (client error), not 500
    assert response.status_code in (400, 422), (
        f"Expected FK constraint error, got {response.status_code}: {response.text}"
    )
