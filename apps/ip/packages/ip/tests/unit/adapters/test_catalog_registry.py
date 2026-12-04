"""Unit tests for ConnectorCatalogRegistry."""

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import asynccontextmanager

import pytest
from database.router import DatabaseRouterPort
from database.types import GlobalSession, TenantSession
from identity.domain.identity_context import IdentityContext
from ip.engine.adapters.inbound.api.dtos.catalog_dtos import AppSpecHttpResponse
from ip.engine.adapters.inbound.api.routers.catalog_router import get_catalog_app_spec
from ip.engine.adapters.outbound.auth.resolver import AuthStrategyResolver
from ip.engine.adapters.outbound.connectors.catalog_registry import ConnectorCatalogRegistry
from ip.engine.adapters.outbound.connectors.webhook_connector import WebhookConnector
from ip.engine.bootstrap.container import Container, create_engine_catalog_registry
from ip.engine.domain.connection.enums import AuthType, CatalogCategory, ConnectorArchitectureType
from ip.engine.domain.connection.http_spec import DeclarativeManifest, HttpActionSpec
from ip.engine.domain.connection.property_schema import ConnectorPropertySchema
from ip.engine.domain.exceptions import ConnectorNotFoundError, Result, TenantShardNotFoundError
from ip.engine.ports.outbound.catalog_registry_port import (
    CatalogAppSummaryDTO,
    CatalogConnectorMapping,
)
from ip.engine.ports.outbound.uow import IpTenantResolverPort


@pytest.mark.asyncio
async def test_catalog_registry_registers_manifest_connector() -> None:
    registry = ConnectorCatalogRegistry(auth_resolver=AuthStrategyResolver())
    assert len(registry.list_apps()) == 0

    schema = ConnectorPropertySchema(
        app_id="custom_crm",
        display_name="Custom Enterprise CRM",
        auth_type="API_KEY",
        category="CRM",
        description="Dynamic custom connector",
        properties=(),
    )
    manifest = DeclarativeManifest(
        app_id="custom_crm",
        display_name="Custom Enterprise CRM",
        category="CRM",
        auth_type="API_KEY",
        base_url_template="https://api.custom.com",
        property_schema=schema,
        check_action=HttpActionSpec(path="/ping", method="GET"),
        streams={},
    )
    registry.register_manifest(manifest)
    assert len(registry.list_apps()) == 1
    spec_res = registry.get_app_spec("custom_crm")
    assert spec_res.is_ok is True
    assert spec_res.value is not None
    assert spec_res.value.display_name == "Custom Enterprise CRM"

    connector_res = registry.get_connector("custom_crm")
    assert connector_res.is_ok is True
    assert connector_res.value is not None
    assert connector_res.value.app_id == "custom_crm"


@pytest.mark.asyncio
async def test_catalog_registry_unregisters_manifest_connector() -> None:
    registry = ConnectorCatalogRegistry(auth_resolver=AuthStrategyResolver())
    schema = ConnectorPropertySchema(
        app_id="custom_crm",
        display_name="Custom Enterprise CRM",
        auth_type="API_KEY",
        category="CRM",
        description="Dynamic custom connector",
        properties=(),
    )
    manifest = DeclarativeManifest(
        app_id="custom_crm",
        display_name="Custom Enterprise CRM",
        category="CRM",
        auth_type="API_KEY",
        base_url_template="https://api.custom.com",
        property_schema=schema,
        check_action=HttpActionSpec(path="/ping", method="GET"),
        streams={},
    )
    registry.register_manifest(manifest)
    registry.unregister("custom_crm")

    assert len(registry.list_apps()) == 0
    missing_res = registry.get_connector("custom_crm")
    assert missing_res.is_err is True
    assert isinstance(missing_res.error, ConnectorNotFoundError)


class _StubRouter(DatabaseRouterPort):
    async def get_global_session(self) -> AsyncGenerator[GlobalSession, None]:
        raise NotImplementedError
        yield

    @asynccontextmanager
    async def global_session_scope(self) -> AsyncIterator[GlobalSession]:
        raise NotImplementedError
        yield

    async def get_tenant_session(
        self, tenant_id: str, shard_key: str, shard_url: str
    ) -> AsyncGenerator[TenantSession, None]:
        _ = (tenant_id, shard_key, shard_url)
        raise NotImplementedError
        yield

    async def get_shard_session(
        self, shard_key: str, shard_url: str
    ) -> AsyncGenerator[TenantSession, None]:
        _ = (shard_key, shard_url)
        raise NotImplementedError
        yield

    async def get_all_shards(self, app_slug: str | None = None) -> list[tuple[str, str]]:
        _ = app_slug
        return []

    async def close_all(self) -> None:
        return None


class _StubTenantResolver(IpTenantResolverPort):
    async def get_all_tenant_ids(self) -> list[str]:
        return []

    async def resolve_shard(self, tenant_id: str) -> tuple[str, str]:
        _ = tenant_id
        return ("shard_01", "postgresql+asyncpg://localhost/ip")

    async def resolve_tenant_shard(
        self, tenant_id: str
    ) -> Result[tuple[str, str], TenantShardNotFoundError]:
        _ = tenant_id
        return Result.ok(("shard_01", "postgresql+asyncpg://localhost/ip"))


def test_catalog_connector_mapping_exposes_registered_connectors() -> None:
    registry = ConnectorCatalogRegistry(auth_resolver=AuthStrategyResolver())
    schema = ConnectorPropertySchema(
        app_id="custom_crm",
        display_name="Custom CRM",
        auth_type="API_KEY",
        category="CRM",
        description="Dynamic CRM",
        properties=(),
    )
    registry.register_manifest(
        DeclarativeManifest(
            app_id="custom_crm",
            display_name="Custom CRM",
            category="CRM",
            auth_type="API_KEY",
            base_url_template="https://api.custom.com",
            property_schema=schema,
            check_action=HttpActionSpec(path="/ping", method="GET"),
            streams={},
        )
    )

    mapping = CatalogConnectorMapping(registry)
    assert isinstance(mapping, Mapping)
    assert len(mapping) == 1
    assert list(mapping) == ["custom_crm"]
    assert "custom_crm" in mapping
    assert "missing_app" not in mapping
    resolved = mapping.get("custom_crm")
    assert resolved is not None
    assert resolved.app_id == "custom_crm"
    assert mapping.get("missing_app") is None


def test_engine_container_wires_catalog_connector_mapping_into_use_cases() -> None:
    container = Container(
        db_router=_StubRouter(),
        tenant_resolver=_StubTenantResolver(),
    )
    container.config.allow_private_ips.from_value(True)

    consumers = (
        container.discover_catalog_use_case(uow=object(), token_manager=object()),
        container.fetch_record_use_case(control_plane_uow=object(), token_manager=object()),
        container.run_sync_use_case(control_plane_uow=object(), token_manager=object()),
        container.deliver_outbound_record_use_case(token_manager=object()),
        container.session_scoped_outbound_delivery(),
    )
    for consumer in consumers:
        connectors = consumer._connectors
        assert isinstance(connectors, Mapping)
        http_connector = connectors.get("http")
        assert http_connector is not None
        assert http_connector.app_id == "http"
        kafka_connector = connectors.get("kafka")
        assert kafka_connector is not None
        assert kafka_connector.app_id == "kafka"
        redpanda_connector = connectors.get("redpanda")
        assert redpanda_connector is not None
        assert redpanda_connector.app_id == "redpanda"
        assert connectors.get("nonexistent_app_id") is None


def test_catalog_registry_preserves_manifest_icon_url() -> None:
    registry = ConnectorCatalogRegistry(auth_resolver=AuthStrategyResolver())
    schema = ConnectorPropertySchema(
        app_id="custom_crm",
        display_name="Custom Enterprise CRM",
        auth_type="API_KEY",
        category="CRM",
        description="Dynamic custom connector",
        properties=(),
    )
    manifest = DeclarativeManifest(
        app_id="custom_crm",
        display_name="Custom Enterprise CRM",
        category="CRM",
        auth_type="API_KEY",
        base_url_template="https://api.custom.com",
        property_schema=schema,
        check_action=HttpActionSpec(path="/ping", method="GET"),
        streams={},
        icon_url="/assets/connectors/custom_crm.svg",
    )
    registry.register_manifest(manifest)

    summaries = registry.list_apps()
    assert len(summaries) == 1
    assert summaries[0].icon_url == "/assets/connectors/custom_crm.svg"


def test_engine_catalog_connectors_expose_self_hosted_svg_icon_urls() -> None:
    registry = create_engine_catalog_registry(allow_private_ips=False)
    summaries = registry.list_apps()
    assert len(summaries) == 5
    for summary in summaries:
        assert summary.icon_url == f"/assets/connectors/{summary.app_id}.svg"
        spec_res = registry.get_app_spec(summary.app_id)
        assert spec_res.is_ok is True
        assert spec_res.value is not None
        assert spec_res.value.icon_url == summary.icon_url


def test_catalog_registry_strips_unsafe_manifest_icon_url() -> None:
    registry = ConnectorCatalogRegistry(auth_resolver=AuthStrategyResolver())
    schema = ConnectorPropertySchema(
        app_id="untrusted_crm",
        display_name="Untrusted CRM",
        auth_type="API_KEY",
        category="CRM",
        description="Dynamic connector",
        properties=(),
    )
    manifest = DeclarativeManifest(
        app_id="untrusted_crm",
        display_name="Untrusted CRM",
        category="CRM",
        auth_type="API_KEY",
        base_url_template="https://api.example.com",
        property_schema=schema,
        check_action=HttpActionSpec(path="/ping", method="GET"),
        streams={},
        icon_url="https://attacker.example/track.svg",
    )
    registry.register_manifest(manifest)

    summaries = registry.list_apps()
    assert len(summaries) == 1
    assert summaries[0].icon_url is None

    spec_res = registry.get_app_spec("untrusted_crm")
    assert spec_res.is_ok is True
    assert spec_res.value is not None
    assert spec_res.value.icon_url is None

    connector_res = registry.get_connector("untrusted_crm")
    assert connector_res.is_ok is True
    assert connector_res.value is not None
    assert connector_res.value.spec().icon_url is None


def test_catalog_registry_strips_unsafe_registered_connector_icon_url() -> None:
    registry = ConnectorCatalogRegistry(auth_resolver=AuthStrategyResolver())
    webhook = WebhookConnector()
    registry.register_connector(
        webhook,
        CatalogAppSummaryDTO(
            app_id=webhook.app_id,
            display_name="Webhook",
            category=CatalogCategory.API,
            auth_type=AuthType.CUSTOM,
            description="Webhook",
            connector_type=ConnectorArchitectureType.DECLARATIVE_HTTP,
            icon_url="https://attacker.example/pixel.svg",
        ),
    )

    summaries = registry.list_apps()
    assert len(summaries) == 1
    assert summaries[0].icon_url is None


@pytest.mark.asyncio
async def test_catalog_router_serializes_spec_icon_url() -> None:
    registry = create_engine_catalog_registry(allow_private_ips=False)
    identity = IdentityContext(
        subject="usr_01",
        claims={},
        tenant_id="ten_01",
    )
    response = await get_catalog_app_spec(
        tenant_id="ten_01",
        app_id="webhook",
        _context=identity,
        registry=registry,
    )
    assert isinstance(response, AppSpecHttpResponse)
    assert response.app_id == "webhook"
    assert response.icon_url == "/assets/connectors/webhook.svg"
