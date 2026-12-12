"""Narrow Integration Tests for SqlAlchemyConnectionEntityRepository against real PostgreSQL."""

from __future__ import annotations

import pytest
from database.types import GlobalSession
from ip.engine.adapters.outbound.database.control_plane.connection_entity_repository import (
    SqlAlchemyConnectionEntityRepository,
)
from ip.engine.adapters.outbound.database.control_plane.connection_repository import (
    SqlAlchemyConnectionRepository,
)
from ip.engine.adapters.outbound.database.models.control_plane import IpOutboxRecord
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import AuthType
from ip.engine.domain.connection.stream_schema import StreamField
from ip.engine.domain.enums import IpEventType
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import EntitySyncSchedule, SyncMode
from sqlalchemy import select

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_connection_entity_repository_persists_subscription_config_with_outbox_events(
    global_session: GlobalSession,
    seeded_ip_tenant: str,
) -> None:
    conn_repo = SqlAlchemyConnectionRepository(global_session)
    entity_repo = SqlAlchemyConnectionEntityRepository(global_session)

    conn = Connection.create(
        tenant_id=seeded_ip_tenant,
        app_id="acme_source",
        name="Subscribed Entities Connection",
        auth_type=AuthType.API_KEY,
        public_config={"endpoint_url": "https://entities.partner.example.com"},
        encrypted_credentials=b"secret",
        endpoint_for_fingerprint="https://entities.partner.example.com",
    )
    await conn_repo.save(conn)

    entity_res = ConnectionEntity.try_create(
        tenant_id=seeded_ip_tenant,
        connection_id=conn.id,
        stream_name="interval_events",
        sync_mode=SyncMode.INCREMENTAL,
        schedule=EntitySyncSchedule.HOURLY,
        primary_key=["event_id"],
        fields=[StreamField(name="event_id", data_type="string", nullable=False)],
        cursor_field="event_timestamp",
    )
    assert entity_res.is_ok and entity_res.value is not None
    entity = entity_res.value
    await entity_repo.save(entity)

    fetched = await entity_repo.get_by_stream(seeded_ip_tenant, conn.id, "interval_events")
    assert fetched is not None
    assert fetched.schedule == EntitySyncSchedule.HOURLY
    assert fetched.primary_key == ("event_id",)
    assert fetched.fields[0].name == "event_id"
    assert fetched.cursor_field == "event_timestamp"
    assert fetched.is_enabled is True

    config_res = fetched.update_configuration(schedule=EntitySyncSchedule.EVERY_15M)
    assert config_res.is_ok
    await entity_repo.save(fetched)

    updated = await entity_repo.get_by_stream(seeded_ip_tenant, conn.id, "interval_events")
    assert updated is not None
    assert updated.schedule == EntitySyncSchedule.EVERY_15M

    all_entities = await entity_repo.list_by_connection(seeded_ip_tenant, conn.id)
    assert len(all_entities) == 1

    updated.mark_unsubscribed()
    await entity_repo.delete(updated)
    after_delete = await entity_repo.list_by_connection(seeded_ip_tenant, conn.id)
    assert len(after_delete) == 0

    outbox_stmt = select(IpOutboxRecord).where(
        IpOutboxRecord.tenant_id == seeded_ip_tenant,
    )
    outbox_rows = (await global_session.execute(outbox_stmt)).scalars().all()
    recorded_types = [row.event_type for row in outbox_rows]
    assert IpEventType.CONNECTION_ENTITY_SUBSCRIBED.value in recorded_types
    assert IpEventType.CONNECTION_ENTITY_CONFIGURATION_UPDATED.value in recorded_types
    assert IpEventType.CONNECTION_ENTITY_UNSUBSCRIBED.value in recorded_types
