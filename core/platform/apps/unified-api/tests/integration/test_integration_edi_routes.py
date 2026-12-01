import json

import httpx
import pytest
from edi.adapters.outbound.database.models.data_plane import (
    PartnerAccount as DpPartnerAccount,
)
from edi.adapters.outbound.database.models.data_plane import (
    TradingPartner as DpTradingPartner,
)
from seedwork.utils import generate_id
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_get_trading_partners(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]
    response = await auth_client.get(f"/api/v1/tenants/{tenant_id}/edi/trading-partners")
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_get_trading_partner_by_id(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]
    response = await auth_client.get(f"/api/v1/tenants/{tenant_id}/edi/trading-partners/tp_123")
    assert response.status_code == 404, response.text


@pytest.mark.asyncio
async def test_get_transactions(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]
    response = await auth_client.get(f"/api/v1/tenants/{tenant_id}/edi/transactions")
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_edi_routes_crud_lifecycle(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]

    # Seed a tenant Trading Partner & SFTP connection for route binding
    tp_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/edi/trading-partners",
        json={
            "name": "Route Target Partner",
        },
    )
    assert tp_res.status_code == 201, tp_res.text
    trading_partner_id = tp_res.json()["id"]

    sftp_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/edi/sftp/connections",
        json={
            "trading_partner_id": trading_partner_id,
            "name": "Route Target SFTP",
            "host": "sftp-route.example.com",
            "port": 22,
            "username": "ediuser",
            "password": "sftp-secret-password",
            "inbound_remote_path": "/in",
            "outbound_remote_path": "/out",
        },
    )
    assert sftp_res.status_code == 201, sftp_res.text
    sftp_connection_id = sftp_res.json()["id"]

    # 1. EDI Envelopes CRUD (X12 + EDIFACT)
    envelopes_url = f"/api/v1/tenants/{tenant_id}/edi/envelopes"
    create_env = await auth_client.post(
        envelopes_url,
        json={
            "name": "Acme Prod X12",
            "trading_partner_id": trading_partner_id,
            "standard": "X12",
            "version": "005010",
            "usage_indicator": "P",
            "interchange_sender_qualifier": "ZZ",
            "interchange_sender_id": "SOOPAISA",
            "interchange_receiver_qualifier": "ZZ",
            "interchange_receiver_id": "ACMEISA",
            "gs_sender_id": "SOOPAGS",
            "gs_receiver_id": "ACMEGS",
        },
    )
    assert create_env.status_code == 201, create_env.text
    envelope_id = create_env.json()["id"]

    create_edifact = await auth_client.post(
        envelopes_url,
        json={
            "name": "Acme EU EDIFACT",
            "trading_partner_id": trading_partner_id,
            "standard": "EDIFACT",
            "version": "D96A",
            "usage_indicator": "T",
            "interchange_sender_qualifier": "14",
            "interchange_sender_id": "5012345678900",
            "interchange_receiver_qualifier": "ZZZ",
            "interchange_receiver_id": "ACME_EU",
            "syntax_identifier": "UNOC:3",
        },
    )
    assert create_edifact.status_code == 201, create_edifact.text
    edifact_envelope_id = create_edifact.json()["id"]

    list_env = await auth_client.get(
        envelopes_url, params={"trading_partner_id": trading_partner_id}
    )
    assert list_env.status_code == 200
    assert any(e["id"] == envelope_id for e in list_env.json())
    assert any(e["id"] == edifact_envelope_id for e in list_env.json())

    patch_env = await auth_client.patch(
        f"{envelopes_url}/{envelope_id}",
        json={"name": "Acme Prod X12 Updated", "usage_indicator": "T"},
    )
    assert patch_env.status_code == 200
    assert patch_env.json()["name"] == "Acme Prod X12 Updated"
    assert patch_env.json()["usage_indicator"] == "T"

    del_edifact = await auth_client.delete(f"{envelopes_url}/{edifact_envelope_id}")
    assert del_edifact.status_code == 204

    del_env_missing = await auth_client.delete(f"{envelopes_url}/edi_env_nonexistent")
    assert del_env_missing.status_code == 404

    # 2. Inbound Routes CRUD
    in_url = f"/api/v1/tenants/{tenant_id}/edi/inbound-routes"
    create_in = await auth_client.post(
        in_url,
        json={
            "name": "Inbound 850 SFTP Bridge",
            "trading_partner_id": trading_partner_id,
            "isa_sender_id": "ACMEISA",
            "isa_receiver_id": "SOOPAISA",
            "gs_sender_id": "ACMEGS",
            "gs_receiver_id": "SOOPAGS",
            "transaction_type": "850",
            "processing_mode": "PASSTHROUGH",
            "sftp_connection_id": sftp_connection_id,
        },
    )
    assert create_in.status_code == 201, create_in.text
    in_route_id = create_in.json()["route_id"]

    list_in = await auth_client.get(in_url)
    assert list_in.status_code == 200
    assert any(r["route_id"] == in_route_id for r in list_in.json())

    patch_in = await auth_client.patch(
        f"{in_url}/{in_route_id}",
        json={"name": "Inbound 850 Updated", "active": False},
    )
    assert patch_in.status_code == 200
    assert patch_in.json() == {"status": "ok"}
    updated_in_routes = (await auth_client.get(in_url)).json()
    updated_in = next(r for r in updated_in_routes if r["route_id"] == in_route_id)
    assert updated_in["name"] == "Inbound 850 Updated"
    assert updated_in["active"] is False

    del_in = await auth_client.delete(f"{in_url}/{in_route_id}")
    assert del_in.status_code == 204

    del_in_missing = await auth_client.delete(f"{in_url}/rt_nonexistent")
    assert del_in_missing.status_code == 404

    # 3. Outbound Routes CRUD + destination validation + envelope linking
    out_url = f"/api/v1/tenants/{tenant_id}/edi/outbound-routes"
    invalid_out = await auth_client.post(
        out_url,
        json={
            "name": "Missing Destination",
            "trading_partner_id": trading_partner_id,
        },
    )
    assert invalid_out.status_code == 422

    create_out = await auth_client.post(
        out_url,
        json={
            "name": "Outbound 856 SFTP Route",
            "trading_partner_id": trading_partner_id,
            "transaction_type": "856",
            "edi_envelope_id": envelope_id,
            "sftp_connection_id": sftp_connection_id,
        },
    )
    assert create_out.status_code == 201, create_out.text
    out_route_id = create_out.json()["route_id"]

    # Deleting an envelope while referenced by an outbound route returns 409 Conflict
    del_in_use = await auth_client.delete(f"{envelopes_url}/{envelope_id}")
    assert del_in_use.status_code == 409

    list_out = await auth_client.get(out_url)
    assert list_out.status_code == 200
    created_out = next(r for r in list_out.json() if r["route_id"] == out_route_id)
    assert created_out["transaction_type"] == "856"
    assert created_out["edi_envelope_id"] == envelope_id

    patch_out = await auth_client.patch(
        f"{out_url}/{out_route_id}",
        json={"name": "Outbound SFTP Route Updated", "active": False},
    )
    assert patch_out.status_code == 200
    assert patch_out.json() == {"status": "ok"}
    updated_out_routes = (await auth_client.get(out_url)).json()
    updated_out = next(r for r in updated_out_routes if r["route_id"] == out_route_id)
    assert updated_out["name"] == "Outbound SFTP Route Updated"
    assert updated_out["active"] is False

    del_out = await auth_client.delete(f"{out_url}/{out_route_id}")
    assert del_out.status_code == 204

    del_out_missing = await auth_client.delete(f"{out_url}/rt_nonexistent")
    assert del_out_missing.status_code == 404

    # Once route is deleted, envelope can be cleanly deleted
    del_env = await auth_client.delete(f"{envelopes_url}/{envelope_id}")
    assert del_env.status_code == 204


@pytest.mark.asyncio
async def test_edi_tools_transform_variants(auth_client: httpx.AsyncClient) -> None:
    sample_x12 = (
        "ISA*00*          *00*          *ZZ*PARTNER        *ZZ*SOOPAEDI       "
        "*260101*1200*U*00401*000000001*0*P*>~"
        "GS*FA*PARTNER*SOOPAEDI*20260101*1200*1*X*004010~"
        "ST*997*0001~"
        "AK1*PO*1~"
        "AK9*A*1*1*1~"
        "SE*4*0001~"
        "GE*1*1~"
        "IEA*1*000000001~"
    )
    edi_to_json_res = await auth_client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "EDI_TO_JSON", "payload": sample_x12},
    )
    assert edi_to_json_res.status_code == 200
    assert edi_to_json_res.json()["valid"] is True
    envelope_str = edi_to_json_res.json()["result"]
    assert envelope_str is not None

    # Round-trip JSON_TO_EDI with envelope {"meta": ..., "data": ...}
    json_to_edi_res = await auth_client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": envelope_str},
    )
    assert json_to_edi_res.status_code == 200
    assert json_to_edi_res.json()["valid"] is True
    assert "ST*997*0001" in json_to_edi_res.json()["result"]

    # Invalid JSON syntax returns structured invalid_json response
    bad_json_res = await auth_client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": "{not-valid-json"},
    )
    assert bad_json_res.status_code == 200
    assert bad_json_res.json()["valid"] is False
    assert "invalid_json" in bad_json_res.json()["error"]

    # Non-dict/list JSON primitive raises 400
    primitive_res = await auth_client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": json.dumps("plain-string")},
    )
    assert primitive_res.status_code == 400

    # List containing non-dict raises 400
    bad_list_res = await auth_client.post(
        "/api/v1/edi-tools/transform",
        json={"action": "JSON_TO_EDI", "payload": json.dumps([123])},
    )
    assert bad_list_res.status_code == 400


@pytest.mark.asyncio
async def test_edi_dashboard_summary_contract(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]

    dash_res = await auth_client.get(f"/api/v1/tenants/{tenant_id}/edi/dashboard")
    assert dash_res.status_code == 200, dash_res.text
    body = dash_res.json()
    assert body["window"] == "24h"
    assert body["granularity"] == "hour"
    assert body["stalled_threshold_minutes"] == 5
    assert "stage_health" not in body
    assert "stalled_count" in body["kpis"]
    assert isinstance(body["volume_series"], list)
    assert len(body["volume_series"]) == 24
    assert "bucket_end" in body["volume_series"][0]
    assert "by_document_type" in body["volume_series"][0]

    dash_6h = await auth_client.get(f"/api/v1/tenants/{tenant_id}/edi/dashboard?window=6h")
    assert dash_6h.status_code == 200, dash_6h.text
    body_6h = dash_6h.json()
    assert body_6h["window"] == "6h"
    assert body_6h["granularity"] == "15m"
    assert len(body_6h["volume_series"]) == 24


async def _seed_partner_account(
    db_session_factory: async_sessionmaker[AsyncSession],
    tenant_id: str,
) -> str:
    partner_id = generate_id("tp")
    account_code = f"acme_{generate_id('id')[:6]}"
    async with db_session_factory() as session:
        session.add(
            DpTradingPartner(
                id=partner_id,
                tenant_id=tenant_id,
                name="Acme ERP Partner",
                status="ACTIVE",
            )
        )
        await session.flush()
        session.add(
            DpPartnerAccount(
                id=generate_id("edi_acct"),
                tenant_id=tenant_id,
                trading_partner_id=partner_id,
                account_id=account_code,
                name="Acme ERP Account",
                status="ACTIVE",
            )
        )
        await session.commit()
    return account_code


@pytest.mark.asyncio
async def test_edi_outbound_submission_appears_in_transactions_list(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]
    account_code = await _seed_partner_account(db_session_factory, tenant_id)

    submit_res = await auth_client.post(
        "/api/v1/edi_json",
        headers={"Idempotency-Key": "idem-edi-json-001"},
        json={
            "account_id": account_code,
            "transaction_type": "850",
            "payload": {
                "BEG": {"BEG03": "PO-777", "BEG05": "20261130"},
                "items": [{"sku": "SKU-1", "qty": 5}],
            },
        },
    )
    assert submit_res.status_code == 202, submit_res.text
    trace_id = submit_res.json()["trace_id"]

    # Unified Transactions list endpoint
    list_res = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/edi/transactions",
        params={"direction": "OUTBOUND", "search": "PO-777"},
    )
    assert list_res.status_code == 200, list_res.text
    list_body = list_res.json()
    assert list_body["total_count"] >= 1
    assert any(item["trace_id"] == trace_id for item in list_body["items"])

    # Live PostgreSQL 15-minute date_bin + per-bucket document-type aggregation
    dash_6h = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/edi/dashboard",
        params={"window": "6h"},
    )
    assert dash_6h.status_code == 200, dash_6h.text
    dash_body = dash_6h.json()
    assert dash_body["granularity"] == "15m"
    assert dash_body["kpis"]["total_transactions"] >= 1
    assert dash_body["kpis"]["stalled_count"] == 0
    assert any(
        any(doc["transaction_type"] == "850" for doc in bucket["by_document_type"])
        for bucket in dash_body["volume_series"]
    )

    bad_status_res = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/edi/transactions",
        params={"status": "INVALID_STATUS"},
    )
    assert bad_status_res.status_code == 422

    trace_res = await auth_client.get(f"/api/v1/tenants/{tenant_id}/edi/transactions/{trace_id}")
    assert trace_res.status_code == 200
    assert len(trace_res.json()["edi_json"]) == 1
    assert isinstance(trace_res.json()["trace_events"], list)

    missing_trace = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/edi/transactions/trc_nonexistent"
    )
    assert missing_trace.status_code == 404

    lineage_res = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/edi/transactions/{trace_id}/lineage"
    )
    assert lineage_res.status_code == 200


@pytest.mark.asyncio
async def test_edi_transaction_replay_endpoints(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]
    account_code = await _seed_partner_account(db_session_factory, tenant_id)

    submit_res = await auth_client.post(
        "/api/v1/edi_json",
        headers={"Idempotency-Key": "idem-edi-json-replay-001"},
        json={
            "account_id": account_code,
            "transaction_type": "850",
            "payload": {"po_number": "PO-888", "items": [{"sku": "SKU-2", "qty": 3}]},
        },
    )
    assert submit_res.status_code == 202, submit_res.text
    trace_id = submit_res.json()["trace_id"]

    replay_missing = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/edi/transactions/trc_nonexistent/replay",
        json={"checkpoint": "TRANSFORM"},
    )
    assert replay_missing.status_code == 404

    mod_replay_missing = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/edi/transactions/trc_nonexistent/modify-and-replay",
        json={"modified_payload": "ISA*00*..."},
    )
    assert mod_replay_missing.status_code == 404

    replay_ok = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/edi/transactions/{trace_id}/replay",
        json={"checkpoint": "TRANSFORM"},
    )
    assert replay_ok.status_code == 202
    replay_body = replay_ok.json()
    assert replay_body["status"] == "accepted"
    assert replay_body["original_trace_id"] == trace_id
    assert replay_body["new_trace_id"] != trace_id
    assert replay_body["stage"] == "TRANSFORM"

    bulk_replay_transform_missing = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/edi/transactions/bulk-replay",
        json={"trace_ids": [trace_id], "checkpoint": "TRANSFORM"},
    )
    assert bulk_replay_transform_missing.status_code == 404

    bulk_replay_delivery = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/edi/transactions/bulk-replay",
        json={"trace_ids": [trace_id], "checkpoint": "DELIVERY"},
    )
    assert bulk_replay_delivery.status_code == 404
