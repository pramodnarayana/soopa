"""HTTP contract and AuthZ unit tests for the Tenant EDI Dashboard router."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.transaction.summary import (
    TransactionOverallStatus,
    TransactionStageName,
    TransactionStageState,
    TransactionSummary,
)
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from identity.domain.authorization import Capability

from unified_api.adapters.inbound.http.dependencies.edi.auth import get_current_tenant_id
from unified_api.adapters.inbound.http.dependencies.edi.database import get_data_plane_uow
from unified_api.adapters.inbound.http.edi.routers.tenant import dashboard as dashboard_router
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

TENANT_ID = "ten_edi_dashboard_test"


def _build_dashboard_app(uow: FakeDataPlaneUnitOfWork) -> FastAPI:
    app = FastAPI()
    app.include_router(dashboard_router.router)

    async def _noop_guard() -> None:
        return None

    for route in dashboard_router.router.routes:
        if isinstance(route, APIRoute):
            for dep in route.dependencies:
                if isinstance(dep.dependency, RequireCapability):
                    app.dependency_overrides[dep.dependency] = _noop_guard

    app.dependency_overrides[get_current_tenant_id] = lambda: TENANT_ID
    app.dependency_overrides[get_data_plane_uow] = lambda: uow
    return app


def test_dashboard_route_requires_edi_transactions_read_capability() -> None:
    guards: list[RequireCapability] = []
    for route in dashboard_router.router.routes:
        if isinstance(route, APIRoute):
            for dep in route.dependencies:
                if isinstance(dep.dependency, RequireCapability):
                    guards.append(dep.dependency)

    assert len(guards) == 1
    assert guards[0].required_capability == Capability.EDI_TRANSACTIONS_READ.value
    assert guards[0].app_slug == EDI_CONFIG_APP_ID


def test_get_edi_dashboard_summary_serializes_typed_metrics_response() -> None:
    uow = FakeDataPlaneUnitOfWork()
    now = datetime.now(UTC)
    uow.transactions.items = [
        TransactionSummary(
            trace_id="trace_ok_1",
            direction="INBOUND",
            overall_status=TransactionOverallStatus.DELIVERED,
            ingest_status=TransactionStageState.COMPLETED,
            transform_status=TransactionStageState.COMPLETED,
            delivery_status=TransactionStageState.COMPLETED,
            transaction_type="204",
            created_at=now,
            updated_at=now,
        ),
        TransactionSummary(
            trace_id="trace_fail_1",
            direction="OUTBOUND",
            overall_status=TransactionOverallStatus.FAILED,
            ingest_status=TransactionStageState.COMPLETED,
            transform_status=TransactionStageState.COMPLETED,
            delivery_status=TransactionStageState.FAILED,
            failed_stage=TransactionStageName.DELIVERY,
            transaction_type="214",
            error_code="AS2_MDN_REJECTED",
            created_at=now,
            updated_at=now,
        ),
        TransactionSummary(
            trace_id="trace_stalled_1",
            direction="INBOUND",
            overall_status=TransactionOverallStatus.IN_PROGRESS,
            ingest_status=TransactionStageState.COMPLETED,
            transform_status=TransactionStageState.COMPLETED,
            delivery_status=TransactionStageState.PENDING,
            transaction_type="204",
            created_at=now - timedelta(minutes=10),
            updated_at=now - timedelta(minutes=10),
        ),
    ]
    client = TestClient(_build_dashboard_app(uow))

    resp = client.get(f"/api/v1/tenants/{TENANT_ID}/edi/dashboard?window=6h")
    assert resp.status_code == 200
    body = resp.json()

    assert body["window"] == "6h"
    assert body["granularity"] == "15m"
    assert body["stalled_threshold_minutes"] == 5
    assert "stage_health" not in body
    assert len(body["volume_series"]) == 24
    assert "bucket_end" in body["volume_series"][0]
    assert "by_document_type" in body["volume_series"][0]
    assert body["kpis"]["total_transactions"] == 3
    assert body["kpis"]["delivered_count"] == 1
    assert body["kpis"]["failed_count"] == 1
    assert body["kpis"]["stalled_count"] == 1
    assert body["kpis"]["success_rate_pct"] == 50.0
    assert body["kpis"]["failed_by_stage"] == {"ingest": 0, "transform": 0, "delivery": 1}
    assert len(body["document_types"]) == 2
    assert [t["trace_id"] for t in body["attention_transactions"]] == [
        "trace_fail_1",
        "trace_stalled_1",
    ]
    assert len(body["recent_transactions"]) == 3


def test_get_edi_dashboard_summary_rejects_invalid_window_with_422() -> None:
    client = TestClient(_build_dashboard_app(FakeDataPlaneUnitOfWork()))

    resp = client.get(f"/api/v1/tenants/{TENANT_ID}/edi/dashboard?window=999d")
    assert resp.status_code == 422
