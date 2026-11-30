"""Unit tests verifying EDI Config Sync datetime coercion and soft-delete snapshot filtering."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import cast

import pytest
from config_sync.domain.dtos import ConfigEntityRecord, ConfigSnapshot
from database.router import DatabaseRouterPort

from edi.adapters.outbound.config_sync.edi_config_catalog_provider import _build_snapshot_select
from edi.adapters.outbound.config_sync.edi_config_sink import (
    EdiConfigSink,
    _coerce_row_values,
)
from edi.adapters.outbound.database.models import data_plane
from edi.adapters.outbound.database.replication_registry import REPLICATION_GRAPH
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.ports.outbound.tenant_port import TenantPort


def test_coerce_row_values_parses_all_local_as2_profile_datetime_columns() -> None:
    iso = "2027-01-15T12:30:00+00:00"
    coerced = _coerce_row_values(
        data_plane.LocalAs2Profile,
        {
            "id": "lap_1",
            "tenant_id": "ten_1",
            "as2_id": "GREATLAKES_AS2",
            "cert_not_before": iso,
            "cert_not_after": iso,
            "prev_cert_not_after": iso,
            "created_at": iso,
            "updated_at": iso,
        },
    )

    expected = datetime(2027, 1, 15, 12, 30, tzinfo=UTC)
    assert coerced["cert_not_before"] == expected
    assert coerced["cert_not_after"] == expected
    assert coerced["prev_cert_not_after"] == expected
    assert coerced["created_at"] == expected
    assert coerced["updated_at"] == expected
    assert coerced["as2_id"] == "GREATLAKES_AS2"


def test_coerce_row_values_parses_all_as2_connection_datetime_columns() -> None:
    iso = "2027-06-01T00:00:00+00:00"
    coerced = _coerce_row_values(
        data_plane.As2Connection,
        {
            "id": "as2c_1",
            "tenant_id": "ten_1",
            "remote_as2_id": "WALMART_AS2",
            "signing_cert_not_after": iso,
            "encryption_cert_not_after": None,
            "created_at": iso,
            "updated_at": iso,
        },
    )

    expected = datetime(2027, 6, 1, 0, 0, tzinfo=UTC)
    assert coerced["signing_cert_not_after"] == expected
    assert coerced["encryption_cert_not_after"] is None
    assert coerced["created_at"] == expected
    assert coerced["updated_at"] == expected


def test_snapshot_select_excludes_soft_deleted_records_for_all_replicated_entities() -> None:
    for entity_key, spec in REPLICATION_GRAPH.items():
        assert spec.soft_deletable is True, f"{entity_key} should be marked soft_deletable"
        stmt = _build_snapshot_select(spec, "ten_1")
        sql = str(stmt.compile())
        assert "deleted_at IS NULL" in sql, (
            f"Snapshot query for {entity_key} must exclude soft-deleted rows: {sql}"
        )


class _RecordingSession:
    def __init__(self) -> None:
        self.executed_sql: list[str] = []
        self.committed = False
        self.rolled_back = False

    async def execute(self, stmt: object) -> None:
        self.executed_sql.append(str(stmt))

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


class _StubRouter:
    def __init__(self, session: _RecordingSession) -> None:
        self._session = session

    async def get_tenant_session(
        self, tenant_id: str, shard_name: str, shard_dsn: str
    ) -> AsyncGenerator[_RecordingSession, None]:
        del tenant_id, shard_name, shard_dsn
        yield self._session


class _StubTenantPort:
    async def resolve_shard(self, tenant_id: str) -> tuple[str, str]:
        del tenant_id
        return ("shard_1", "postgresql+asyncpg://localhost/shard_1")


@pytest.mark.asyncio
async def test_apply_snapshot_executes_three_phase_outbound_route_sync() -> None:
    session = _RecordingSession()
    sink = EdiConfigSink(
        db_router=cast(DatabaseRouterPort, _StubRouter(session)),
        tenant_port=cast(TenantPort, _StubTenantPort()),
        tenant_id="ten_1",
        replication_graph=REPLICATION_GRAPH,
    )
    now = datetime.now(UTC).isoformat()
    snapshot = ConfigSnapshot(
        app_id=EDI_CONFIG_APP_ID,
        tenant_id="ten_1",
        version=5,
        txid=10,
        checksum="abc",
        entities=(
            ConfigEntityRecord(
                entity_type="trading_partner",
                entity_id="tp_1",
                tenant_id="ten_1",
                checksum="c1",
                payload={
                    "id": "tp_1",
                    "tenant_id": "ten_1",
                    "name": "Walmart",
                    "status": "ACTIVE",
                    "created_at": now,
                    "updated_at": now,
                },
            ),
            ConfigEntityRecord(
                entity_type="outbound_route",
                entity_id="or_2",
                tenant_id="ten_1",
                checksum="c2",
                payload={
                    "id": "or_2",
                    "tenant_id": "ten_1",
                    "trading_partner_id": "tp_1",
                    "name": "Replacement 856",
                    "transaction_type": "856",
                    "connection_type": "AS2",
                    "active": True,
                    "created_at": now,
                    "updated_at": now,
                },
            ),
        ),
    )

    await sink.apply_snapshot(snapshot)

    assert session.committed is True
    assert session.rolled_back is False
    # Phase 1: First SQL statement MUST deactivate existing active outbound_routes
    assert "UPDATE outbound_routes SET active=" in session.executed_sql[0]
    first_insert_idx = next(
        i for i, sql in enumerate(session.executed_sql) if sql.startswith("INSERT INTO")
    )
    first_delete_idx = next(
        i for i, sql in enumerate(session.executed_sql) if sql.startswith("DELETE FROM")
    )
    # Phase 1 (idx 0) < Phase 2 (inserts) < Phase 3 (deletes)
    assert 0 < first_insert_idx < first_delete_idx
