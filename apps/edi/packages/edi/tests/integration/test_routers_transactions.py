import pytest

pytestmark = pytest.mark.integration

import json
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from seedwork.utils import generate_id
from sqlalchemy.ext.asyncio import AsyncSession

from edi.adapters.outbound.database.models.data_plane import (
    BusinessJson as OrmBusinessJson,
)
from edi.adapters.outbound.database.models.data_plane import EdiJson
from edi.adapters.outbound.database.models.data_plane import EdiMessage as OrmEdiMessage
from edi.domain.routing.enums import Direction
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import RecordStatus, ReplayCheckpoint


@pytest.mark.asyncio
async def test_list_transactions(
    client: AsyncClient, db_session: AsyncSession, tenant_db_session: AsyncSession
) -> None:
    # Insert a dummy message via ORM
    tenant_id = "1"
    trace_id = generate_id("trace")

    msg = EdiMessage(
        id=generate_id("msg"),
        tenant_id=tenant_id,
        trace_id=trace_id,
        direction=Direction.INBOUND,
        status=RecordStatus.SUCCESS,
        connection_type="AS2",
    )

    # We use the tenant_db_session to persist the model manually since it's a tenant data plane record

    db_msg = OrmEdiMessage(
        id=msg.id,
        tenant_id=msg.tenant_id,
        trace_id=msg.trace_id,
        direction=msg.direction.value,
        status=msg.status.value,
        edi_data="test_data",
        connection_type=msg.connection_type,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    tenant_db_session.add(db_msg)
    await tenant_db_session.flush()

    response = await client.get("/api/v1/tenants/1/edi/transactions")
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) >= 1
    # Check our inserted trace_id is returned
    found = any(i["trace_id"] == trace_id for i in data["items"])
    assert found


@pytest.mark.asyncio
async def test_get_transaction_trace(client: AsyncClient, tenant_db_session: AsyncSession) -> None:
    tenant_id = "1"
    trace_id = generate_id("trace")

    db_msg = OrmEdiMessage(
        id=generate_id("msg"),
        tenant_id=tenant_id,
        trace_id=trace_id,
        direction=Direction.INBOUND.value,
        status=RecordStatus.SUCCESS.value,
        edi_data="test_data",
        connection_type="AS2",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    tenant_db_session.add(db_msg)
    await tenant_db_session.flush()

    response = await client.get(f"/api/v1/tenants/1/edi/transactions/{trace_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["edi_message"]["trace_id"] == trace_id


@pytest.mark.asyncio
async def test_get_transaction_trace_not_found(client: AsyncClient) -> None:
    response = await client.get("/api/v1/tenants/1/edi/transactions/nonexistent")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_list_transaction_json(client: AsyncClient, tenant_db_session: AsyncSession) -> None:
    tenant_id = "1"
    trace_id = generate_id("trace")

    db_json = EdiJson(
        id=generate_id("json"),
        tenant_id=tenant_id,
        trace_id=trace_id,
        transaction_type="850",
        direction=Direction.INBOUND.value,
        payload='{"doc": "val"}',
        status=RecordStatus.SUCCESS.value,
        business_metadata={"invoice_id": "INV-123"},
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    tenant_db_session.add(db_json)
    await tenant_db_session.flush()

    response = await client.get("/api/v1/tenants/1/edi/transactions?search=INV-123")
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) >= 1
    found = any(i["trace_id"] == trace_id for i in data["items"])
    assert found


@pytest.mark.asyncio
async def test_replay_transaction(client: AsyncClient, tenant_db_session: AsyncSession) -> None:
    tenant_id = "1"
    trace_id = generate_id("trace")

    db_msg = OrmEdiMessage(
        id=generate_id("msg"),
        tenant_id=tenant_id,
        trace_id=trace_id,
        direction=Direction.INBOUND.value,
        status=RecordStatus.SUCCESS.value,
        edi_data="test_data",
        connection_type="AS2",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    tenant_db_session.add(db_msg)
    await tenant_db_session.flush()

    response = await client.post(
        f"/api/v1/tenants/1/edi/transactions/{trace_id}/replay",
        json={"checkpoint": ReplayCheckpoint.TRANSFORM.value},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"
    assert response.json()["original_trace_id"] == trace_id
    assert response.json()["stage"] == ReplayCheckpoint.TRANSFORM.value
    assert response.json()["new_trace_id"] != trace_id


@pytest.mark.asyncio
async def test_bulk_replay_transactions(
    client: AsyncClient, tenant_db_session: AsyncSession
) -> None:
    tenant_id = "1"
    trace_id_1 = generate_id("trace1")
    trace_id_2 = generate_id("trace2")

    tenant_db_session.add(
        OrmEdiMessage(
            id=generate_id("msg"),
            tenant_id=tenant_id,
            trace_id=trace_id_1,
            direction=Direction.INBOUND.value,
            status=RecordStatus.SUCCESS.value,
            edi_data="test_data",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    tenant_db_session.add(
        OrmEdiMessage(
            id=generate_id("msg"),
            tenant_id=tenant_id,
            trace_id=trace_id_2,
            direction=Direction.INBOUND.value,
            status=RecordStatus.SUCCESS.value,
            edi_data="test_data",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await tenant_db_session.flush()

    response = await client.post(
        "/api/v1/tenants/1/edi/transactions/bulk-replay",
        json={
            "trace_ids": [trace_id_1, trace_id_2],
            "checkpoint": ReplayCheckpoint.TRANSFORM.value,
        },
    )
    assert response.status_code == 202
    assert response.json()["status"] == "accepted"
    assert response.json()["replayed_count"] == 2
    assert set(response.json()["succeeded_trace_ids"]) == {trace_id_1, trace_id_2}


@pytest.mark.asyncio
async def test_get_transaction_trace_lineage_and_modify_and_replay(
    client: AsyncClient, tenant_db_session: AsyncSession
) -> None:
    tenant_id = "1"
    trace_id = generate_id("trace")

    tenant_db_session.add(
        OrmEdiMessage(
            id=generate_id("msg"),
            tenant_id=tenant_id,
            trace_id=trace_id,
            original_trace_id=trace_id,
            direction=Direction.INBOUND.value,
            status=RecordStatus.FAILED.value,
            edi_data="ISA*00*BROKEN~",
            connection_type="AS2",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await tenant_db_session.flush()

    mod_resp = await client.post(
        f"/api/v1/tenants/1/edi/transactions/{trace_id}/modify-and-replay",
        json={"modified_payload": "ISA*00*FIXED~"},
    )
    assert mod_resp.status_code == 202
    mod_data = mod_resp.json()
    assert mod_data["status"] == "accepted"
    assert mod_data["original_trace_id"] == trace_id
    new_trace_id = mod_data["new_trace_id"]

    lineage_resp = await client.get(f"/api/v1/tenants/1/edi/transactions/{new_trace_id}/lineage")
    assert lineage_resp.status_code == 200
    lineage_items = lineage_resp.json()
    assert len(lineage_items) == 2
    assert {item["trace_id"] for item in lineage_items} == {trace_id, new_trace_id}

    not_found_mod = await client.post(
        "/api/v1/tenants/1/edi/transactions/nonexistent-trace/modify-and-replay",
        json={"modified_payload": "ISA*00*FIXED~"},
    )
    assert not_found_mod.status_code == 404

    # Test 400 Bad Request on invalid JSON when modifying an outbound EdiJson trace
    json_trace_id = generate_id("trace")
    tenant_db_session.add(
        EdiJson(
            id=generate_id("json"),
            tenant_id=tenant_id,
            trace_id=json_trace_id,
            original_trace_id=json_trace_id,
            direction=Direction.OUTBOUND.value,
            status=RecordStatus.FAILED.value,
            payload={"po": "123"},
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await tenant_db_session.flush()

    bad_json_resp = await client.post(
        f"/api/v1/tenants/1/edi/transactions/{json_trace_id}/modify-and-replay",
        json={"modified_payload": "{invalid-json", "payload_format": "EDI_JSON"},
    )
    assert bad_json_resp.status_code == 400

    # Test TRANSFORM checkpoint replay + 404 Not Found on replay and bulk-replay
    transform_replay_resp = await client.post(
        f"/api/v1/tenants/1/edi/transactions/{json_trace_id}/replay",
        json={"checkpoint": ReplayCheckpoint.TRANSFORM.value},
    )
    assert transform_replay_resp.status_code == 202

    replay_404 = await client.post(
        "/api/v1/tenants/1/edi/transactions/nonexistent-trace/replay",
        json={"checkpoint": ReplayCheckpoint.DELIVERY.value},
    )
    assert replay_404.status_code == 404

    bulk_deliver_resp = await client.post(
        "/api/v1/tenants/1/edi/transactions/bulk-replay",
        json={
            "trace_ids": [trace_id],
            "checkpoint": ReplayCheckpoint.DELIVERY.value,
        },
    )
    assert bulk_deliver_resp.status_code == 202

    bulk_404 = await client.post(
        "/api/v1/tenants/1/edi/transactions/bulk-replay",
        json={
            "trace_ids": ["nonexistent-trace"],
            "checkpoint": ReplayCheckpoint.DELIVERY.value,
        },
    )
    assert bulk_404.status_code == 404


_VALID_BUSINESS_204_DOC: dict[str, object] = {
    "schema_version": "1.0",
    "document_type": "load_tender",
    "standard": "x12",
    "transaction_type": "204",
    "shipment_id": "SHIP-INT-204",
    "stops": [{"sequence": 1, "stop_type": "Load"}],
}


async def _seed_outbound_business_json(
    tenant_db_session: AsyncSession,
    *,
    tenant_id: str = "1",
) -> str:
    trace_id = generate_id("trace")
    tenant_db_session.add(
        OrmBusinessJson(
            id=generate_id("edi_biz_json"),
            tenant_id=tenant_id,
            trace_id=trace_id,
            original_trace_id=trace_id,
            direction=Direction.OUTBOUND.value,
            doc_index=0,
            document_type="load_tender",
            schema_version="1.0",
            transaction_type="204",
            standard="x12",
            status=RecordStatus.DELIVERED.value,
            business_metadata={"load_number": "SHIP-INT-204", "business_reference": "SHIP-INT-204"},
            payload=dict(_VALID_BUSINESS_204_DOC),
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await tenant_db_session.flush()
    return trace_id


@pytest.mark.asyncio
async def test_list_transactions_finds_business_json_by_search(
    client: AsyncClient, tenant_db_session: AsyncSession
) -> None:
    trace_id = await _seed_outbound_business_json(tenant_db_session)

    list_resp = await client.get("/api/v1/tenants/1/edi/transactions?search=SHIP-INT-204")
    assert list_resp.status_code == 200
    assert any(item["trace_id"] == trace_id for item in list_resp.json()["items"])


@pytest.mark.asyncio
async def test_get_transaction_detail_returns_business_json_documents(
    client: AsyncClient, tenant_db_session: AsyncSession
) -> None:
    trace_id = await _seed_outbound_business_json(tenant_db_session)

    detail_resp = await client.get(f"/api/v1/tenants/1/edi/transactions/{trace_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert len(detail["business_json"]) == 1
    assert detail["business_json"][0]["payload"]["shipment_id"] == "SHIP-INT-204"


@pytest.mark.asyncio
async def test_modify_and_replay_rejects_invalid_business_json_with_422(
    client: AsyncClient, tenant_db_session: AsyncSession
) -> None:
    trace_id = await _seed_outbound_business_json(tenant_db_session)

    bad_mod = await client.post(
        f"/api/v1/tenants/1/edi/transactions/{trace_id}/modify-and-replay",
        json={
            "modified_payload": '{"schema_version":"1.0","document_type":"load_tender"}',
            "payload_format": "BUSINESS_JSON",
            "doc_index": 0,
        },
    )
    assert bad_mod.status_code == 422


@pytest.mark.asyncio
async def test_modify_and_replay_accepts_valid_business_json_edit(
    client: AsyncClient, tenant_db_session: AsyncSession
) -> None:
    trace_id = await _seed_outbound_business_json(tenant_db_session)
    edited_doc = {**_VALID_BUSINESS_204_DOC, "shipment_id": "SHIP-INT-FIXED"}

    ok_mod = await client.post(
        f"/api/v1/tenants/1/edi/transactions/{trace_id}/modify-and-replay",
        json={
            "modified_payload": json.dumps(edited_doc),
            "payload_format": "BUSINESS_JSON",
            "doc_index": 0,
        },
    )
    assert ok_mod.status_code == 202
    assert ok_mod.json()["original_trace_id"] == trace_id
