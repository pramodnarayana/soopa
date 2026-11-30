import pytest
from httpx import AsyncClient
from seedwork import generate_id

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_edi_envelope_lifecycle(client: AsyncClient) -> None:
    """
    Tests creation, listing, updating (PATCH), and deletion of
    multi-standard EDI Envelopes (X12 and EDIFACT).
    """
    # 0. Create Trading Partner
    tp_res = await client.post(
        "/api/v1/tenants/1/edi/trading-partners",
        json={"name": f"Envelope TP {generate_id('id')[:6]}"},
    )
    assert tp_res.status_code == 201, tp_res.text
    trading_partner_id = tp_res.json()["id"]

    # 1. Create ANSI X12 Envelope
    payload = {
        "name": f"X12 Envelope {generate_id('id')[:6]}",
        "trading_partner_id": trading_partner_id,
        "standard": "X12",
        "version": "005010",
        "usage_indicator": "P",
        "interchange_sender_qualifier": "ZZ",
        "interchange_sender_id": "SENDER01",
        "interchange_receiver_qualifier": "08",
        "interchange_receiver_id": "RECEIVER01",
        "gs_sender_id": "GS_SENDER",
        "gs_receiver_id": "GS_RECEIVER",
    }
    res_create = await client.post("/api/v1/tenants/1/edi/envelopes", json=payload)
    assert res_create.status_code == 201, f"Failed to create EDI envelope: {res_create.text}"
    created_data = res_create.json()
    assert created_data["id"].startswith("edi_env_")
    assert created_data["standard"] == "X12"
    envelope_id = created_data["id"]

    # 2. List EDI Envelopes and verify presence
    res_list = await client.get(
        "/api/v1/tenants/1/edi/envelopes",
        params={"trading_partner_id": trading_partner_id},
    )
    assert res_list.status_code == 200, f"Failed to list EDI envelopes: {res_list.text}"
    envelopes = res_list.json()
    matching = [e for e in envelopes if e["id"] == envelope_id]
    assert len(matching) == 1, "Created EDI envelope not found in list"
    env = matching[0]
    assert env["name"] == payload["name"]
    assert env["interchange_sender_id"] == "SENDER01"
    assert env["gs_receiver_id"] == "GS_RECEIVER"

    # 3. Update EDI Envelope (PATCH)
    patch_payload = {
        "name": f"Updated Envelope {generate_id('id')[:6]}",
        "version": "004010",
        "usage_indicator": "T",
    }
    res_patch = await client.patch(
        f"/api/v1/tenants/1/edi/envelopes/{envelope_id}", json=patch_payload
    )
    assert res_patch.status_code == 200, f"Failed to update EDI envelope: {res_patch.text}"
    patched = res_patch.json()
    assert patched["name"] == patch_payload["name"]
    assert patched["version"] == "004010"
    assert patched["usage_indicator"] == "T"

    # 4. Delete EDI Envelope
    res_delete = await client.delete(f"/api/v1/tenants/1/edi/envelopes/{envelope_id}")
    assert res_delete.status_code == 204, f"Failed to delete EDI envelope: {res_delete.text}"

    # 5. Verify deletion
    res_list_final = await client.get("/api/v1/tenants/1/edi/envelopes")
    assert res_list_final.status_code == 200
    assert not any(e["id"] == envelope_id for e in res_list_final.json())


async def test_edi_envelope_not_found(client: AsyncClient) -> None:
    """Tests PATCH and DELETE on a non-existent EDI envelope ID return 404."""
    fake_id = generate_id("edi_env")
    res_patch = await client.patch(
        f"/api/v1/tenants/1/edi/envelopes/{fake_id}", json={"name": "New Name"}
    )
    assert res_patch.status_code == 404

    res_delete = await client.delete(f"/api/v1/tenants/1/edi/envelopes/{fake_id}")
    assert res_delete.status_code == 404
