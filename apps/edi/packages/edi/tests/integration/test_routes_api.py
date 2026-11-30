import pytest
from httpx import AsyncClient
from seedwork import generate_id

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _create_trading_partner(client: AsyncClient) -> str:
    response = await client.post(
        "/api/v1/tenants/1/edi/trading-partners",
        json={"name": f"Routes Test TP {generate_id('id')[:6]}"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def test_create_inbound_route_rejects_unknown_trading_partner(client: AsyncClient) -> None:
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
    assert response.status_code == 404, (
        f"Expected 404 for unknown trading partner, got {response.status_code}: {response.text}"
    )
    assert "not found" in response.json()["detail"].lower()


async def test_create_inbound_route_rejects_unknown_as2_connection(client: AsyncClient) -> None:
    trading_partner_id = await _create_trading_partner(client)
    payload = {
        "trading_partner_id": trading_partner_id,
        "as2_connection_id": generate_id("as2c"),
        "sftp_connection_id": None,
        "transaction_type": "850",
        "name": "Integration Test Inbound Route Missing AS2",
        "isa_sender_id": "SND",
        "isa_receiver_id": "RCV",
    }

    response = await client.post("/api/v1/tenants/1/edi/inbound-routes", json=payload)
    assert response.status_code in (400, 404, 422), (
        f"Expected client error for unknown AS2 connection, got {response.status_code}: {response.text}"
    )


async def test_create_outbound_route_rejects_unknown_trading_partner(client: AsyncClient) -> None:
    payload = {
        "trading_partner_id": generate_id("tp"),
        "as2_connection_id": generate_id("as2c"),
        "name": "Integration Test Outbound Route",
    }

    response = await client.post("/api/v1/tenants/1/edi/outbound-routes", json=payload)
    assert response.status_code == 404, (
        f"Expected 404 for unknown trading partner, got {response.status_code}: {response.text}"
    )
    assert "not found" in response.json()["detail"].lower()


async def test_create_outbound_route_rejects_unknown_as2_connection(client: AsyncClient) -> None:
    trading_partner_id = await _create_trading_partner(client)
    payload = {
        "trading_partner_id": trading_partner_id,
        "as2_connection_id": generate_id("as2c"),
        "name": "Integration Test Outbound Route Missing AS2",
    }

    response = await client.post("/api/v1/tenants/1/edi/outbound-routes", json=payload)
    assert response.status_code in (400, 404, 422), (
        f"Expected client error for unknown AS2 connection, got {response.status_code}: {response.text}"
    )
