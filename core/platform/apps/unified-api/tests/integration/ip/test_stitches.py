"""Narrow PostgreSQL integration tests for IP Control Plane Stitches & Durable Workflows API routes."""

from __future__ import annotations

import httpx
import pytest

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_stitches_definitions_subscriptions_dispatch_and_run_inspection(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]

    # 1. List registered Stitch WorkflowDefinition DAGs
    defs_res = await auth_client.get(f"/api/v1/tenants/{tenant_id}/ip/stitches/definitions")
    assert defs_res.status_code == 200, defs_res.text
    defs = defs_res.json()
    assert len(defs) >= 3
    workflow_ids = {d["workflow_id"] for d in defs}
    assert "energy.handle_outage_detected" in workflow_ids
    assert "energy.mdm_hes_extract" in workflow_ids
    assert "energy.publish_intervals_kafka" in workflow_ids
    assert "energy.sync_meter_reading_erp" in workflow_ids
    assert "tms.load_tender_erp_sync_stitch" in workflow_ids

    # 2. Get specific Stitch Handler definition
    get_def_res = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/ip/stitches/definitions/energy.handle_outage_detected"
    )
    assert get_def_res.status_code == 200, get_def_res.text
    outage_def = get_def_res.json()
    assert outage_def["workflow_id"] == "energy.handle_outage_detected"
    assert outage_def["version"] == 1
    assert [n["node_key"] for n in outage_def["nodes"]] == ["execute"]

    # 3. Fresh tenant starts with zero tenant-owned Stitches (strict tenant isolation)
    subs_res = await auth_client.get(f"/api/v1/tenants/{tenant_id}/ip/stitches")
    assert subs_res.status_code == 200, subs_res.text
    subs = subs_res.json()
    assert subs == []

    # 4. Register a tenant-specific Stitch
    create_sub_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches",
        json={
            "stitch_id": "sub_tenant_load_tender_v1",
            "target_workflow_id": "tms.load_tender_erp_sync_stitch",
            "canonical_event_type": "canonical.vip_load_tender.normalized",
            "idempotency_key_field": "load_id",
            "concurrency_key_field": "carrier_id",
        },
    )
    assert create_sub_res.status_code == 201, create_sub_res.text
    created_sub = create_sub_res.json()
    assert created_sub["id"] == "sub_tenant_load_tender_v1"
    assert created_sub["tenant_id"] == tenant_id

    # 5. Dispatch canonical event to trigger durable Stitch run on tenant Data Plane shard
    dispatch_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches/dispatch",
        json={
            "canonical_event_type": "canonical.vip_load_tender.normalized",
            "payload": {
                "load_id": "VIP-LD-900",
                "carrier_id": "CAR-VIP-01",
                "rate_usd": 3500.0,
            },
            "correlation_id": "VIP-LD-900",
        },
    )
    assert dispatch_res.status_code == 202, dispatch_res.text
    dispatch_data = dispatch_res.json()
    assert len(dispatch_data["started_run_ids"]) == 1
    run_id = dispatch_data["started_run_ids"][0]
    assert run_id.startswith("wf_run_")

    # 6. Duplicate dispatch with same idempotency key is deduplicated
    dup_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches/dispatch",
        json={
            "canonical_event_type": "canonical.vip_load_tender.normalized",
            "payload": {
                "load_id": "VIP-LD-900",
                "carrier_id": "CAR-VIP-01",
                "rate_usd": 3500.0,
            },
            "correlation_id": "VIP-LD-900",
        },
    )
    assert dup_res.status_code == 202, dup_res.text
    dup_data = dup_res.json()
    assert dup_data["started_run_ids"] == []
    assert dup_data["deduplicated_run_ids"] == [run_id]

    # 7. Inspect the persisted WorkflowRun and StepRuns on the tenant shard
    run_res = await auth_client.get(f"/api/v1/tenants/{tenant_id}/ip/stitches/runs/{run_id}")
    assert run_res.status_code == 200, run_res.text
    run_data = run_res.json()
    assert run_data["run_id"] == run_id
    assert run_data["tenant_id"] == tenant_id
    assert run_data["workflow_id"] == "tms.load_tender_erp_sync_stitch"
    assert run_data["correlation_id"] == "VIP-LD-900"
    assert len(run_data["steps"]) == 1
    step_keys = {s["node_key"] for s in run_data["steps"]}
    assert step_keys == {"execute"}


@pytest.mark.asyncio
async def test_handlers_catalog_endpoint_lists_registered_handlers(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]

    list_res = await auth_client.get(f"/api/v1/tenants/{tenant_id}/ip/handlers")
    assert list_res.status_code == 200, list_res.text
    handlers = list_res.json()
    by_id = {h["id"]: h for h in handlers}
    assert "energy.mdm_hes_extract" in by_id
    assert "energy.handle_outage_detected" in by_id
    assert "workflow.shopify_orders_to_sap" in by_id
    assert by_id["energy.mdm_hes_extract"]["priority"] == "BULK"
    assert by_id["energy.handle_outage_detected"]["priority"] == "REALTIME"
    assert by_id["energy.handle_outage_detected"]["timeout_seconds"] > 0

    get_res = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/ip/handlers/workflow.shopify_orders_to_sap"
    )
    assert get_res.status_code == 200, get_res.text
    detail = get_res.json()
    assert detail["id"] == "workflow.shopify_orders_to_sap"
    assert "ip.gem" in detail["tags"]

    missing_res = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/ip/handlers/nonexistent.handler"
    )
    assert missing_res.status_code == 404
    assert missing_res.json()["code"] == "HANDLER_NOT_FOUND"

    bad_handler_stitch_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches",
        json={
            "name": "Unknown Handler",
            "target_workflow_id": "nonexistent.handler",
            "canonical_event_type": "canonical.phase4_order.v1",
            "idempotency_key_field": "order_id",
        },
    )
    assert bad_handler_stitch_res.status_code == 404
    assert bad_handler_stitch_res.json()["code"] == "HANDLER_NOT_FOUND"

    bad_cond_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches",
        json={
            "name": "Bad Condition",
            "target_workflow_id": "workflow.sync_alpha_to_sink",
            "canonical_event_type": "canonical.phase4_order.v1",
            "condition": {"field": "status", "op": "NOT_A_REAL_OP", "value": "X"},
            "idempotency_key_field": "order_id",
        },
    )
    assert bad_cond_res.status_code == 422, bad_cond_res.text


@pytest.mark.asyncio
async def test_stitch_crud_persists_recursive_condition_with_connection_delete_guard(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]

    conn_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/connections",
        json={
            "app_id": "http",
            "name": "Phase 4 Target ERP",
            "auth_type": "NO_AUTH",
            "public_config": {"base_url": "https://erp.phase4.example.com"},
            "raw_credentials": {},
        },
    )
    assert conn_res.status_code == 201, conn_res.text
    conn_id = conn_res.json()["id"]

    recursive_condition = {
        "all": [
            {"field": "status", "op": "EQ", "value": "APPROVED"},
            {
                "any": [
                    {"field": "currency", "op": "EQ", "value": "USD"},
                    {"field": "amount", "op": "GT", "value": 1000},
                ]
            },
        ]
    }
    create_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches",
        json={
            "name": "Phase 4 Conditional ERP Sync",
            "target_workflow_id": "workflow.sync_alpha_to_sink",
            "canonical_event_type": "canonical.phase4_order.v1",
            "target_connection_id": conn_id,
            "condition": recursive_condition,
            "idempotency_key_field": "order_id",
        },
    )
    assert create_res.status_code == 201, create_res.text
    stitch = create_res.json()
    stitch_id = stitch["id"]
    assert stitch["target_connection_id"] == conn_id
    assert stitch["condition"] == recursive_condition

    # Permanent delete of a connection referenced by a Stitch MUST fail with 409 Conflict.
    conflict_res = await auth_client.delete(
        f"/api/v1/tenants/{tenant_id}/ip/connections/{conn_id}?permanent=true"
    )
    assert conflict_res.status_code == 409, conflict_res.text

    # Clearing target_connection_id and condition via PATCH succeeds and unblocks deletion.
    patch_res = await auth_client.patch(
        f"/api/v1/tenants/{tenant_id}/ip/stitches/{stitch_id}",
        json={"target_connection_id": None, "condition": None},
    )
    assert patch_res.status_code == 200, patch_res.text
    patched = patch_res.json()
    assert patched["target_connection_id"] is None
    assert patched["condition"] is None

    delete_conn_res = await auth_client.delete(
        f"/api/v1/tenants/{tenant_id}/ip/connections/{conn_id}?permanent=true"
    )
    assert delete_conn_res.status_code == 204, delete_conn_res.text

    # Binding a deactivated connection MUST fail with 422 Validation Failed.
    inactive_conn_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/connections",
        json={
            "app_id": "http",
            "name": "Deactivated ERP Target",
            "auth_type": "NO_AUTH",
            "public_config": {"base_url": "https://inactive.phase4.example.com"},
            "raw_credentials": {},
        },
    )
    assert inactive_conn_res.status_code == 201, inactive_conn_res.text
    inactive_conn_id = inactive_conn_res.json()["id"]
    deact_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/connections/{inactive_conn_id}/deactivate"
    )
    assert deact_res.status_code == 200, deact_res.text
    bind_inactive_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches",
        json={
            "name": "Should Reject Inactive Connection",
            "target_workflow_id": "workflow.sync_alpha_to_sink",
            "canonical_event_type": "canonical.phase4_inactive.v1",
            "target_connection_id": inactive_conn_id,
            "idempotency_key_field": "order_id",
        },
    )
    assert bind_inactive_res.status_code == 422, bind_inactive_res.text


@pytest.mark.asyncio
async def test_trace_detail_returns_stitch_routing_decisions_for_matched_filtered_routes(
    auth_client: httpx.AsyncClient,
    seeded_api_token: dict[str, str],
) -> None:
    tenant_id = seeded_api_token["tenant_id"]
    event_type = "canonical.phase4_routing_audit.v1"
    trace_id = "ip_trc_phase4_routing_audit_01"

    matched_create = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches",
        json={
            "name": "Approved Route",
            "target_workflow_id": "workflow.sync_alpha_to_sink",
            "canonical_event_type": event_type,
            "condition": {"field": "status", "op": "EQ", "value": "APPROVED"},
            "idempotency_key_field": "order_id",
        },
    )
    assert matched_create.status_code == 201, matched_create.text
    matched_stitch_id = matched_create.json()["id"]

    filtered_create = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches",
        json={
            "name": "Attachment Archive Route",
            "target_workflow_id": "workflow.shopify_orders_to_sap",
            "canonical_event_type": event_type,
            "condition": {"field": "attachments.length", "op": "GT", "value": 0},
            "idempotency_key_field": "order_id",
        },
    )
    assert filtered_create.status_code == 201, filtered_create.text
    filtered_stitch_id = filtered_create.json()["id"]

    dispatch_res = await auth_client.post(
        f"/api/v1/tenants/{tenant_id}/ip/stitches/dispatch",
        json={
            "canonical_event_type": event_type,
            "trace_id": trace_id,
            "correlation_id": "ORD-P4-001",
            "payload": {
                "order_id": "ORD-P4-001",
                "status": "APPROVED",
                "attachments": [],
            },
        },
    )
    assert dispatch_res.status_code == 202, dispatch_res.text
    started_run_ids = dispatch_res.json()["started_run_ids"]
    assert len(started_run_ids) == 1

    trace_res = await auth_client.get(
        f"/api/v1/tenants/{tenant_id}/ip/traces/{trace_id}?hydrate_payloads=false"
    )
    assert trace_res.status_code == 200, trace_res.text
    trace_body = trace_res.json()
    decisions = trace_body["stitch_routing_decisions"]
    by_stitch = {d["stitch_id"]: d for d in decisions}
    assert by_stitch[matched_stitch_id]["outcome"] == "MATCHED"
    assert by_stitch[matched_stitch_id]["workflow_run_id"] == started_run_ids[0]
    assert by_stitch[filtered_stitch_id]["outcome"] == "FILTERED"
    assert by_stitch[filtered_stitch_id]["workflow_run_id"] is None
    assert by_stitch[filtered_stitch_id]["reason"]
