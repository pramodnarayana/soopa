"""Zero-AWS, SAVEPOINT-isolated integration tests for EDI Queue-Free HTTPS Dynamic Watch."""

from __future__ import annotations

from contextlib import aclosing
from datetime import UTC, datetime

import httpx
import pytest
from config_sync.adapters.inbound.fastapi_watch_router import create_config_sync_router
from config_sync.domain.enums import ConfigChangeAction
from config_sync.provider import ConfigSyncProvider
from database.models.identity import Tenant
from database.router import DatabaseRouterPort
from edi.adapters.outbound.config_sync.edi_config_catalog_provider import (
    EdiConfigCatalogProvider,
)
from edi.adapters.outbound.config_sync.edi_config_sink import EdiConfigSink
from edi.adapters.outbound.database.models import control_plane, data_plane
from edi.adapters.outbound.database.replication_registry import REPLICATION_GRAPH
from edi.adapters.outbound.database.tenant_resolver import SqlAlchemyTenantResolver
from edi.domain.constants import EdiIdPrefix
from edi.domain.enums import EDI_CONFIG_APP_ID
from fastapi import FastAPI
from identity.domain.identity_context import PLATFORM_TENANT_ID
from seedwork import generate_id
from seedwork.domain.types import JsonDict
from sqlalchemy import select
from ucp.domain.constants import LifecycleStatus
from ucp_models.sharding import DatabaseShard, ShardRegistry
from ucp_models.subscriptions import App

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.mark.integration
async def test_edi_dynamic_watch_syncs_topological_v1_entities_to_shard(
    test_db_router: DatabaseRouterPort,
) -> None:
    """Proves EDI Control Plane -> SSE Watch -> EdiConfigSink replicates V1 topological rows."""
    tenant_id = f"ten_edi_dw_{generate_id('t')}"
    local_profile_id = generate_id(EdiIdPrefix.EDI_LOCAL_AS2_PROFILE.value)
    trading_partner_id = generate_id(EdiIdPrefix.EDI_TRADING_PARTNER.value)
    as2_connection_id = generate_id(EdiIdPrefix.EDI_AS2_CONNECTION.value)

    # 1. Seed Tenant, EDI Shard Registration, LocalAs2Profile, TradingPartner, and child As2Connection
    async with test_db_router.global_session_scope() as session:
        edi_app = (await session.execute(select(App).where(App.slug == "edi"))).scalar_one_or_none()
        if edi_app is None:
            edi_app = App(
                id="app_edi_core",
                slug="edi",
                name="EDI",
                description="EDI Gateway",
            )
            session.add(edi_app)
            await session.flush()

        shard = (await session.execute(select(DatabaseShard).limit(1))).scalar_one_or_none()
        if shard is None:
            shard = DatabaseShard(
                id=generate_id(DatabaseShard.ID_PREFIX),
                name=f"test_edi_shard_{generate_id('s')}",
                dsn="postgresql+asyncpg://test-shard/edi",
            )
            session.add(shard)
            await session.flush()

        session.add(
            Tenant(
                id=tenant_id,
                name="EDI Watch Tenant",
                slug=f"edi-watch-{tenant_id}",
                status=LifecycleStatus.ACTIVE.value,
            )
        )
        await session.flush()
        session.add(
            ShardRegistry(
                tenant_id=tenant_id,
                app_id=edi_app.id,
                shard_id=shard.id,
            )
        )

        now = datetime.now(UTC)
        session.add(
            control_plane.LocalAs2Profile(
                id=local_profile_id,
                tenant_id=tenant_id,
                name="Production Station",
                as2_id=f"SOOPA_HUB_{local_profile_id}",
                environment="PROD",
                is_default=True,
                public_cert_pem="-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----",
                private_key_vault_ref="vault://test/local-as2-key",
                active=True,
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            control_plane.TradingPartner(
                id=trading_partner_id,
                tenant_id=tenant_id,
                name="Acme Partner",
                status="ACTIVE",
                created_at=now,
                updated_at=now,
            )
        )
        await session.flush()
        session.add(
            control_plane.As2Connection(
                id=as2_connection_id,
                tenant_id=tenant_id,
                trading_partner_id=trading_partner_id,
                local_profile_id=local_profile_id,
                name="Acme Primary AS2",
                environment="PROD",
                remote_as2_id=f"ACME_{as2_connection_id}",
                remote_url="https://as2.acme.example/receive",
                active=True,
                created_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    # 2. Wire Universal Watch Gateway
    shared_tenants: tuple[str, ...] = (PLATFORM_TENANT_ID,)
    changelog_repo = ConfigSyncProvider.create_changelog_repository(
        session_factory=test_db_router.global_session_scope,
        shared_tenant_ids=shared_tenants,
    )
    edi_provider = EdiConfigCatalogProvider(
        session_factory=test_db_router.global_session_scope,
        changelog_repo=changelog_repo,
        replication_graph=REPLICATION_GRAPH,
    )
    broadcaster = ConfigSyncProvider.create_broadcaster(
        broadcast_tenant_ids=shared_tenants,
    )
    stream_uc = ConfigSyncProvider.create_stream_use_case(
        providers=[edi_provider],
        broadcaster=broadcaster,
    )
    app = FastAPI()
    app.include_router(
        create_config_sync_router(
            use_case_provider=lambda: stream_uc,
            internal_bearer_token="edi-watch-test-token",
        )
    )
    transport = httpx.ASGITransport(app=app)
    watch_client = ConfigSyncProvider.create_sse_watch_client(
        base_url="http://edi-watch.internal",
        bearer_token="edi-watch-test-token",
        http_transport=transport,
    )
    tenant_resolver = SqlAlchemyTenantResolver(test_db_router)
    sink = EdiConfigSink(
        db_router=test_db_router,
        tenant_port=tenant_resolver,
        tenant_id=tenant_id,
        replication_graph=REPLICATION_GRAPH,
    )

    # 3. Cold-start snapshot fetch & topological upsert into real EDI Tenant Shard DB
    snap_res = await watch_client.fetch_snapshot(app_id=EDI_CONFIG_APP_ID, tenant_id=tenant_id)
    assert snap_res.is_ok
    await sink.apply_snapshot(snap_res.unwrap())

    shard_name, shard_dsn = await tenant_resolver.resolve_shard(tenant_id)
    async with aclosing(test_db_router.get_tenant_session(tenant_id, shard_name, shard_dsn)) as gen:
        dp_session = await gen.__anext__()
        dp_local = await dp_session.get(data_plane.LocalAs2Profile, local_profile_id)
        dp_partner = await dp_session.get(data_plane.TradingPartner, trading_partner_id)
        dp_conn = await dp_session.get(data_plane.As2Connection, as2_connection_id)
        assert dp_local is not None and dp_local.tenant_id == tenant_id
        assert dp_partner is not None and dp_partner.name == "Acme Partner"
        assert dp_conn is not None and dp_conn.trading_partner_id == trading_partner_id

    # 4. Delta mutation propagates via catch-up & updates shard DB
    updated_payload: JsonDict = {
        "id": trading_partner_id,
        "tenant_id": tenant_id,
        "name": "Acme Partner v2",
        "status": "ACTIVE",
        "contact_name": None,
        "contact_email": None,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }
    delta = await changelog_repo.append_change(
        app_id=EDI_CONFIG_APP_ID,
        tenant_id=tenant_id,
        entity_type="trading_partner",
        entity_id=trading_partner_id,
        action=ConfigChangeAction.UPSERT,
        payload=updated_payload,
    )
    tenant_deltas = await edi_provider.get_deltas_since(
        tenant_id=tenant_id,
        since_cursor=snap_res.unwrap().cursor,
    )
    assert any(d.version == delta.version for d in tenant_deltas)

    await sink.apply_delta(delta)

    async with aclosing(test_db_router.get_tenant_session(tenant_id, shard_name, shard_dsn)) as gen:
        dp_session = await gen.__anext__()
        refreshed_partner = await dp_session.get(data_plane.TradingPartner, trading_partner_id)
        assert refreshed_partner is not None
        assert refreshed_partner.name == "Acme Partner v2"
