"""Unit tests for the outer IP Solution IoC composition root (`ip.solutions.bootstrap` & `ip.module`)."""

from __future__ import annotations

from fastapi import FastAPI
from identity.domain.identity_context import PLATFORM_TENANT_ID
from ip.engine.adapters.inbound.api.dependencies import (
    get_blueprint_registry,
    get_catalog_registry,
    get_connectors,
    get_normalizer_registry,
    get_stitch_catalog_registry,
    get_workflow_definition_registry,
)
from ip.engine.bootstrap.container import Container
from ip.engine.domain.constants import is_safe_connector_icon_url
from ip.module import IpApiModule
from ip.solutions.bootstrap import (
    configure_solution_container,
    create_solution_api_provider,
)
from starlette.requests import Request


def _make_request(app: FastAPI) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/tenants/ten_01/ip/connections",
            "headers": [],
            "app": app,
        }
    )


def test_solution_bootstrap_injects_vertical_plugins_into_container() -> None:
    container = Container()
    container.config.allow_private_ips.from_value(False)
    configure_solution_container(container)

    catalog = container.catalog_registry()
    app_ids = {summary.app_id for summary in catalog.list_apps()}
    assert {
        "http",
        "sftp",
        "salesforce",
        "universal_simulator",
    }.issubset(app_ids)
    assert len(container.normalizer_registry().list_normalizers()) >= 6
    assert len(container.workflow_definition_registry().list_definitions()) >= 3
    assert len(container.blueprint_registry().list_public()) >= 5
    assert container.stitch_catalog().list_stitches(tenant_id=PLATFORM_TENANT_ID) == ()


def test_solution_api_provider_wires_builtin_solution_registries() -> None:
    provider = create_solution_api_provider()
    app_ids = {s.app_id for s in provider.get_catalog_registry().list_apps()}
    assert {
        "http",
        "sftp",
        "salesforce",
        "universal_simulator",
    }.issubset(app_ids)
    assert len(provider.create_normalizer_registry().list_normalizers()) >= 6


def test_outer_ip_api_module_exposes_registered_solution_plugins() -> None:
    app = FastAPI()
    IpApiModule().register_routes(app)
    req = _make_request(app)

    connectors = get_connectors(get_catalog_registry(req))
    assert len(connectors) >= 6
    assert "http" in list(connectors)
    assert len(get_normalizer_registry(req).list_normalizers()) >= 6
    assert len(get_workflow_definition_registry(req).list_definitions()) >= 3
    assert len(get_blueprint_registry(req).list_public()) >= 5
    assert get_stitch_catalog_registry(req).list_stitches(tenant_id=PLATFORM_TENANT_ID) == ()


def test_builtin_solution_connectors_expose_safe_icon_urls() -> None:
    provider = create_solution_api_provider()
    summaries = provider.get_catalog_registry().list_apps()
    assert len(summaries) >= 10

    for summary in summaries:
        assert summary.icon_url is not None, f"Missing icon_url for {summary.app_id}"
        assert is_safe_connector_icon_url(summary.icon_url) is True
        assert summary.icon_url == f"/assets/connectors/{summary.app_id}.svg"


def test_builtin_solution_connector_specs_match_catalog_icon_urls() -> None:
    provider = create_solution_api_provider()
    registry = provider.get_catalog_registry()

    for summary in registry.list_apps():
        spec_res = registry.get_app_spec(summary.app_id)
        assert spec_res.is_ok is True
        assert spec_res.value is not None
        assert spec_res.value.icon_url == summary.icon_url
