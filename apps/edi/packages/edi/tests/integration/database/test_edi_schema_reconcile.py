"""Integration tests verifying pre-GA EDI schema reconciliation and ORM-migration parity."""

from __future__ import annotations

import importlib.util
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol, cast

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.schema import SchemaItem

from edi.adapters.outbound.database.models import (
    control_plane as _cp_models,
)
from edi.adapters.outbound.database.models import (
    edi_settings as _settings_models,
)
from edi.adapters.outbound.database.models.base import EdiGlobalBase
from edi.adapters.outbound.database.models.data_plane import TenantBase

pytestmark = pytest.mark.integration

_ = (_cp_models, _settings_models)

_REPO_ROOT = next(
    p
    for p in Path(__file__).resolve().parents
    if (p / "infra" / "local" / "scripts" / "reconcile_schema_drift.py").is_file()
)
_RECONCILE_SCRIPT_PATH = _REPO_ROOT / "infra" / "local" / "scripts" / "reconcile_schema_drift.py"


class _ReconcileModule(Protocol):
    reconcile: Callable[..., Awaitable[None]]
    _reconcile_edi_ack_mode_columns: Callable[..., Awaitable[None]]
    _reconcile_edi_ack_receipts_table: Callable[[AsyncSession], Awaitable[None]]
    _reconcile_edi_json_and_business_json_tables: Callable[[AsyncSession], Awaitable[None]]


def _load_reconcile_module() -> _ReconcileModule:
    spec = importlib.util.spec_from_file_location("reconcile_schema_drift", _RECONCILE_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast(_ReconcileModule, module)


def _compare_edi_global_metadata(sync_conn: Connection) -> list[tuple[object, ...]]:
    def _include_name(
        name: str | None,
        type_: str,
        _parent_names: dict[str, object],
    ) -> bool:
        return name == "edi" if type_ == "schema" else True

    def _include_object(
        obj: SchemaItem,
        name: str | None,
        type_: str,
        _reflected: bool,
        _compare_to: SchemaItem | None,
    ) -> bool:
        if type_ == "table":
            # Legacy EdiSettings still binds IdentityBase (schema='identity') while migration lives in schema='edi'.
            if name == "edi_settings":
                return False
            return getattr(obj, "schema", None) == "edi"
        return True

    ctx = MigrationContext.configure(
        sync_conn,
        opts={
            "include_schemas": True,
            "include_name": _include_name,
            "include_object": _include_object,
            "compare_type": True,
            "version_table_schema": "edi",
        },
    )
    return list(compare_metadata(ctx, EdiGlobalBase.registry.metadata))


def _compare_edi_tenant_metadata(sync_conn: Connection) -> list[tuple[object, ...]]:
    edi_tenant_tables = frozenset(TenantBase.metadata.tables.keys())

    def _include_object(
        _obj: SchemaItem,
        name: str | None,
        type_: str,
        _reflected: bool,
        _compare_to: SchemaItem | None,
    ) -> bool:
        if type_ == "table":
            return name in edi_tenant_tables
        return True

    ctx = MigrationContext.configure(
        sync_conn,
        opts={
            "include_schemas": False,
            "include_object": _include_object,
            "compare_type": True,
        },
    )
    return list(compare_metadata(ctx, TenantBase.metadata))


async def test_reconcile_edi_global_restores_ack_mode_columns(
    db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await db_session.execute(
        text("ALTER TABLE edi.trading_partners DROP COLUMN IF EXISTS functional_ack_mode;")
    )
    await db_session.execute(
        text("ALTER TABLE edi.inbound_routes DROP COLUMN IF EXISTS functional_ack_mode;")
    )

    await module._reconcile_edi_ack_mode_columns(db_session, schema_name="edi")

    res = await db_session.execute(
        text(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'edi'
              AND table_name IN ('trading_partners', 'inbound_routes')
              AND column_name = 'functional_ack_mode'
            ORDER BY table_name;
            """
        )
    )
    assert [(row[0], row[1]) for row in res.fetchall()] == [
        ("inbound_routes", "functional_ack_mode"),
        ("trading_partners", "functional_ack_mode"),
    ]


async def test_reconcile_edi_global_restores_ack_mode_constraints(
    db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await db_session.execute(
        text(
            "ALTER TABLE edi.trading_partners DROP CONSTRAINT IF EXISTS chk_trading_partners_ack_mode;"
        )
    )
    await db_session.execute(
        text(
            "ALTER TABLE edi.inbound_routes DROP CONSTRAINT IF EXISTS chk_inbound_routes_ack_mode;"
        )
    )

    await module._reconcile_edi_ack_mode_columns(db_session, schema_name="edi")

    res = await db_session.execute(
        text(
            """
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_namespace n ON n.oid = c.connamespace
            WHERE n.nspname = 'edi'
              AND c.conname IN ('chk_trading_partners_ack_mode', 'chk_inbound_routes_ack_mode')
            ORDER BY c.conname;
            """
        )
    )
    assert [row[0] for row in res.fetchall()] == [
        "chk_inbound_routes_ack_mode",
        "chk_trading_partners_ack_mode",
    ]


async def test_reconcile_edi_global_restores_webhook_payload_format(
    db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await db_session.execute(
        text("ALTER TABLE edi.inbound_routes DROP COLUMN IF EXISTS webhook_payload_format;")
    )

    await module._reconcile_edi_ack_mode_columns(db_session, schema_name="edi")

    res = await db_session.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'edi'
              AND table_name = 'inbound_routes'
              AND column_name = 'webhook_payload_format';
            """
        )
    )
    assert res.scalar_one() == "webhook_payload_format"


async def test_reconcile_edi_tenant_restores_ack_mode_columns(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await tenant_db_session.execute(
        text("ALTER TABLE public.trading_partners DROP COLUMN IF EXISTS functional_ack_mode;")
    )
    await tenant_db_session.execute(
        text("ALTER TABLE public.inbound_routes DROP COLUMN IF EXISTS functional_ack_mode;")
    )

    await module._reconcile_edi_ack_mode_columns(tenant_db_session, schema_name="public")

    res = await tenant_db_session.execute(
        text(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name IN ('trading_partners', 'inbound_routes')
              AND column_name = 'functional_ack_mode'
            ORDER BY table_name;
            """
        )
    )
    assert [(row[0], row[1]) for row in res.fetchall()] == [
        ("inbound_routes", "functional_ack_mode"),
        ("trading_partners", "functional_ack_mode"),
    ]


async def test_reconcile_edi_tenant_restores_ack_mode_constraints(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await tenant_db_session.execute(
        text(
            "ALTER TABLE public.trading_partners DROP CONSTRAINT IF EXISTS chk_trading_partners_ack_mode;"
        )
    )
    await tenant_db_session.execute(
        text(
            "ALTER TABLE public.inbound_routes DROP CONSTRAINT IF EXISTS chk_inbound_routes_ack_mode;"
        )
    )

    await module._reconcile_edi_ack_mode_columns(tenant_db_session, schema_name="public")

    res = await tenant_db_session.execute(
        text(
            """
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_namespace n ON n.oid = c.connamespace
            WHERE n.nspname = 'public'
              AND c.conname IN ('chk_trading_partners_ack_mode', 'chk_inbound_routes_ack_mode')
            ORDER BY c.conname;
            """
        )
    )
    assert [row[0] for row in res.fetchall()] == [
        "chk_inbound_routes_ack_mode",
        "chk_trading_partners_ack_mode",
    ]


async def test_reconcile_edi_shard_repairs_ack_receipts_columns(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    for col in ("ack_trace_id", "direction", "control_number", "updated_at"):
        await tenant_db_session.execute(
            text(f"ALTER TABLE public.ack_receipts DROP COLUMN IF EXISTS {col};")
        )

    await module._reconcile_edi_ack_receipts_table(tenant_db_session)

    res = await tenant_db_session.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ack_receipts'
              AND column_name IN ('ack_trace_id', 'direction', 'control_number', 'updated_at')
            ORDER BY column_name;
            """
        )
    )
    assert [row[0] for row in res.fetchall()] == [
        "ack_trace_id",
        "control_number",
        "direction",
        "updated_at",
    ]


async def test_reconcile_edi_shard_recreates_outbound_ack_partial_index(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await tenant_db_session.execute(
        text("DROP INDEX IF EXISTS public.uq_ack_receipts_outbound_trace_type;")
    )
    await tenant_db_session.execute(
        text(
            "CREATE UNIQUE INDEX uq_ack_receipts_outbound_trace_type "
            "ON public.ack_receipts (tenant_id, trace_id, type);"
        )
    )

    await module._reconcile_edi_ack_receipts_table(tenant_db_session)

    idx_def_res = await tenant_db_session.execute(
        text(
            """
            SELECT pg_get_indexdef(c.oid)
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND c.relname = 'uq_ack_receipts_outbound_trace_type';
            """
        )
    )
    idx_def = idx_def_res.scalar_one()
    assert "WHERE" in idx_def
    assert "OUTBOUND" in idx_def


async def test_reconcile_edi_shard_restores_ack_receipts_rls_policy(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await tenant_db_session.execute(
        text("DROP POLICY IF EXISTS tenant_isolation_ack_receipts ON public.ack_receipts;")
    )

    await module._reconcile_edi_ack_receipts_table(tenant_db_session)

    policy_res = await tenant_db_session.execute(
        text(
            """
            SELECT policyname
            FROM pg_policies
            WHERE schemaname = 'public'
              AND tablename = 'ack_receipts'
              AND policyname = 'tenant_isolation_ack_receipts';
            """
        )
    )
    assert policy_res.scalar_one() == "tenant_isolation_ack_receipts"


async def test_reconcile_domain_edi_executes_idempotently() -> None:
    module = _load_reconcile_module()
    await module.reconcile(domain="edi", skip_dotenv=True)


async def test_reconcile_edi_tenant_restores_webhook_payload_format(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await tenant_db_session.execute(
        text("ALTER TABLE public.inbound_routes DROP COLUMN IF EXISTS webhook_payload_format;")
    )

    await module._reconcile_edi_ack_mode_columns(tenant_db_session, schema_name="public")

    res = await tenant_db_session.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'inbound_routes'
              AND column_name = 'webhook_payload_format';
            """
        )
    )
    assert res.scalar_one() == "webhook_payload_format"


async def test_reconcile_edi_shard_restores_business_json_table(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await tenant_db_session.execute(text("DROP TABLE IF EXISTS public.business_json;"))

    await module._reconcile_edi_json_and_business_json_tables(tenant_db_session)

    policy_res = await tenant_db_session.execute(
        text(
            """
            SELECT policyname
            FROM pg_policies
            WHERE schemaname = 'public'
              AND tablename = 'business_json'
              AND policyname = 'tenant_isolation_business_json';
            """
        )
    )
    assert policy_res.scalar_one() == "tenant_isolation_business_json"


async def test_reconcile_edi_shard_restores_edi_json_doc_index(
    tenant_db_session: AsyncSession,
) -> None:
    module = _load_reconcile_module()
    await tenant_db_session.execute(
        text("ALTER TABLE public.edi_json DROP COLUMN IF EXISTS doc_index;")
    )

    await module._reconcile_edi_json_and_business_json_tables(tenant_db_session)

    col_res = await tenant_db_session.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'edi_json'
              AND column_name = 'doc_index';
            """
        )
    )
    assert col_res.scalar_one() == "doc_index"


async def test_edi_global_orm_matches_migrated_schema(db_session: AsyncSession) -> None:
    conn = await db_session.connection()
    diffs = await conn.run_sync(_compare_edi_global_metadata)
    structural_diffs = [
        d for d in diffs if isinstance(d, tuple) and str(d[0]).startswith(("add_", "remove_"))
    ]
    assert structural_diffs == [], (
        f"Unexpected Global EDI ORM vs migration drift: {structural_diffs}"
    )


async def test_edi_tenant_orm_matches_migrated_schema(tenant_db_session: AsyncSession) -> None:
    conn = await tenant_db_session.connection()
    diffs = await conn.run_sync(_compare_edi_tenant_metadata)
    structural_diffs = [
        d for d in diffs if isinstance(d, tuple) and str(d[0]).startswith(("add_", "remove_"))
    ]
    assert structural_diffs == [], (
        f"Unexpected Tenant EDI ORM vs migration drift: {structural_diffs}"
    )
