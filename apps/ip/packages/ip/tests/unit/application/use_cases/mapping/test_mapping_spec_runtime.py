"""Unit tests for MappingSpec GEM_LOOKUP projection, preview, Config Sync, and L4 mapped delivery."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

import pytest
from config_sync.domain.checksum import compute_payload_checksum, compute_snapshot_checksum
from config_sync.domain.dtos import (
    ConfigDeltaEvent,
    ConfigEntityRecord,
    ConfigSnapshot,
)
from config_sync.domain.enums import ConfigChangeAction
from config_sync.provider import ConfigSyncProvider
from ip.engine.adapters.outbound.config_sync.ip_stitch_catalog_sink import IpStitchCatalogSink
from ip.engine.adapters.outbound.config_sync.runtime_config_registry import (
    InMemoryIpRuntimeConfigRegistry,
)
from ip.engine.adapters.outbound.stitches.mapped_delivery_handler import (
    sync_entity_to_destination,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.application.use_cases.mapping.mapping_spec_use_cases import (
    MappingRuleDTO,
    PreviewMappingSpecCommand,
    PreviewMappingSpecUseCase,
)
from ip.engine.domain.enums import IP_CONFIG_APP_ID, IpConfigEntityType
from ip.engine.domain.mapping.enums import MappingRuleType
from ip.engine.domain.mapping.mapping_spec import MappingRule, MappingSpec
from ip.engine.ports.outbound.handler_ports import (
    BlobStorage,
    BoundConnection,
    DeliveryResult,
    GemClient,
    HandlerPorts,
    HttpClient,
    JobSpawner,
    KafkaProducer,
    MappingSpecReader,
    NotificationSender,
    ReplicaReader,
    SftpClient,
    StitchBindingsView,
    WaitForGem,
)
from seedwork.domain.types import JsonDict


class _RecordingHttpClient(HttpClient):
    def __init__(self) -> None:
        self.upserts: list[tuple[str, JsonDict]] = []

    def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult:
        _ = response_id_path
        self.upserts.append((path, dict(body)))
        return DeliveryResult(external_id="EXT-9001", status_code=200)

    def send(self, request: JsonDict) -> DeliveryResult:
        _ = request
        return DeliveryResult(external_id="EXT-9001", status_code=200)


class _StubGemClient(GemClient):
    def __init__(self, mappings: dict[tuple[str, str], str]) -> None:
        self._mappings = mappings

    def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
    ) -> str | None:
        _ = (source_connection_id, dest_connection_id)
        return self._mappings.get((entity, source_id))

    def link(
        self,
        entity: str,
        source_id: str,
        dest_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
        natural_key: str | None = None,
        canonical_id: str | None = None,
    ) -> str:
        _ = (source_connection_id, dest_connection_id, natural_key, canonical_id)
        self._mappings[(entity, source_id)] = dest_id
        return f"gem_{entity}_{source_id}"


class _StubSftp(SftpClient):
    def upload(self, bundle: JsonDict) -> DeliveryResult:
        _ = bundle
        return DeliveryResult(status_code=200)

    def download(self, path: str) -> bytes:
        _ = path
        return b""


class _StubKafka(KafkaProducer):
    def publish_batch(
        self,
        *,
        topic: str,
        partition_key_field: str,
        records: Sequence[JsonDict],
        headers: JsonDict | None = None,
    ) -> DeliveryResult:
        _ = (topic, partition_key_field, records, headers)
        return DeliveryResult(status_code=200)


class _StubBlobs(BlobStorage):
    def merge_pdfs(self, *, urls: Sequence[str], filename: str) -> JsonDict:
        _ = (urls, filename)
        return {}

    def get_bytes(self, uri: str) -> bytes:
        _ = uri
        return b""

    def put_bytes(
        self,
        key: str,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> str:
        _ = (key, data, content_type)
        return ""


class _StubJobs(JobSpawner):
    def spawn(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        _ = (handler_id, payload, connection_id, idempotency_key, concurrency_key)
        return "run_1"

    def schedule_delayed(
        self,
        handler_id: str,
        payload: JsonDict,
        *,
        delay: timedelta,
        connection_id: str | None = None,
        idempotency_key: str = "",
        concurrency_key: str | None = None,
    ) -> str:
        _ = (handler_id, payload, delay, connection_id, idempotency_key, concurrency_key)
        return "run_1"


class _StubReplicas(ReplicaReader):
    def get(
        self,
        *,
        stream: str,
        external_id: str,
        connection_id: str | None = None,
    ) -> JsonDict | None:
        _ = (stream, external_id, connection_id)
        return None

    def upsert(
        self,
        *,
        stream: str,
        external_id: str,
        data: JsonDict,
        connection_id: str | None = None,
    ) -> None:
        _ = (stream, external_id, data, connection_id)


class _StubNotify(NotificationSender):
    def emit(self, *, event_type: str, payload: JsonDict) -> None:
        _ = (event_type, payload)


class _StubMappingSpecReader(MappingSpecReader):
    def __init__(self, specs: dict[str, MappingSpec]) -> None:
        self._specs = specs

    def get_active_spec(self, mapping_spec_id: str) -> MappingSpec | None:
        spec = self._specs.get(mapping_spec_id)
        if spec is None or not spec.is_active:
            return None
        return spec


def _make_ports(
    *,
    http: HttpClient,
    gem_mappings: dict[tuple[str, str], str],
    specs: dict[str, MappingSpec],
    mapping_spec_id: str | None = None,
    dest_connection_id: str = "ip_conn_erp",
    config: JsonDict | None = None,
) -> HandlerPorts:
    bindings = StitchBindingsView(
        stitch_id="ip_stch_test",
        blueprint_id="platform.entity_destination_sync",
        bindings={
            "destination": (BoundConnection(connection_id=dest_connection_id, app_id="http"),)
        },
        config=dict(config or {}),
        mapping_spec_id=mapping_spec_id,
    )
    return HandlerPorts(
        http=http,
        gem=_StubGemClient(gem_mappings),
        sftp=_StubSftp(),
        kafka=_StubKafka(),
        blobs=_StubBlobs(),
        jobs=_StubJobs(),
        replicas=_StubReplicas(),
        notify=_StubNotify(),
        mapping_specs=_StubMappingSpecReader(specs),
        bindings=bindings,
        _http_for_fn=lambda _cid: http,
    )


def test_mapping_spec_gem_lookup_resolves_destination_id() -> None:
    spec = MappingSpec(
        id="ip_fmap_01",
        tenant_id="ten_01",
        name="ERP Invoice Mapping",
        source_type="canonical.invoice",
        target_connection_id="ip_conn_erp",
        target_entity_name="erp_invoices",
        rules=(
            MappingRule(
                target_field="erp_account_id",
                rule_type=MappingRuleType.GEM_LOOKUP,
                source_field="account_id",
                gem_entity_domain="canonical.account",
            ),
            MappingRule(
                target_field="amount_total",
                rule_type=MappingRuleType.DIRECT,
                source_field="total",
            ),
        ),
    )

    projection = spec.project_with_gem(
        {"account_id": "ACC-100", "total": 250.5},
        gem_lookup=lambda domain, src: (
            "ERP-ACC-999" if (domain, src) == ("canonical.account", "ACC-100") else None
        ),
    )

    assert not projection.has_unresolved_gem_refs
    assert projection.payload == {"erp_account_id": "ERP-ACC-999", "amount_total": 250.5}


def test_mapping_spec_gem_lookup_reports_unresolved_reference() -> None:
    spec = MappingSpec(
        id="ip_fmap_02",
        tenant_id="ten_01",
        name="ERP Invoice Mapping",
        source_type="canonical.invoice",
        target_connection_id="ip_conn_erp",
        target_entity_name="erp_invoices",
        rules=(
            MappingRule(
                target_field="erp_account_id",
                rule_type=MappingRuleType.GEM_LOOKUP,
                source_field="account_id",
                gem_entity_domain="canonical.account",
            ),
        ),
    )

    projection = spec.project_with_gem(
        {"account_id": "ACC-MISSING"}, gem_lookup=lambda _d, _s: None
    )

    assert projection.has_unresolved_gem_refs
    assert len(projection.unresolved_gem_refs) == 1
    assert projection.unresolved_gem_refs[0].entity_domain == "canonical.account"
    assert projection.unresolved_gem_refs[0].source_value == "ACC-MISSING"


@pytest.mark.asyncio
async def test_preview_mapping_spec_use_case_projects_sample_with_gem_override() -> None:
    use_case = PreviewMappingSpecUseCase()
    res = await use_case.execute(
        PreviewMappingSpecCommand(
            rules=(
                MappingRuleDTO(
                    target_field="erp_customer_id",
                    rule_type="GEM_LOOKUP",
                    source_field="customer_id",
                    gem_entity_domain="canonical.customer",
                ),
                MappingRuleDTO(
                    target_field="origin",
                    rule_type="CONSTANT",
                    constant_value="SOOPA_HUB",
                ),
            ),
            sample_payload={"customer_id": "CUST-42"},
            gem_sample_overrides={"canonical.customer:CUST-42": "ERP-CUST-4200"},
        )
    )

    assert res.is_ok
    dto = res.unwrap()
    assert dto.projected_payload == {"erp_customer_id": "ERP-CUST-4200", "origin": "SOOPA_HUB"}
    assert dto.unresolved_gem_fields == ()


def test_deliver_mapped_record_projects_via_synced_spec_to_http() -> None:
    spec = MappingSpec(
        id="ip_fmap_live",
        tenant_id="ten_01",
        name="Orders to ERP",
        source_type="canonical.order",
        target_connection_id="ip_conn_erp",
        target_entity_name="orders",
        rules=(
            MappingRule(
                target_field="erp_customer",
                rule_type=MappingRuleType.GEM_LOOKUP,
                source_field="customer_id",
                gem_entity_domain="canonical.customer",
            ),
            MappingRule(
                target_field="order_total",
                rule_type=MappingRuleType.DIRECT,
                source_field="amount",
            ),
            MappingRule(
                target_field="channel",
                rule_type=MappingRuleType.CONSTANT,
                constant_value="HUB",
            ),
        ),
    )
    http = _RecordingHttpClient()
    ports = _make_ports(
        http=http,
        gem_mappings={("canonical.customer", "CUST-1"): "ERP-C-001"},
        specs={"ip_fmap_live": spec},
        mapping_spec_id="ip_fmap_live",
    )

    outcome = sync_entity_to_destination(
        {
            "customer_id": "CUST-1",
            "amount": 99.5,
        },
        ports,
    )

    assert isinstance(outcome, DeliveryResult)
    assert outcome.status_code == 200
    assert http.upserts == [
        ("/orders", {"erp_customer": "ERP-C-001", "order_total": 99.5, "channel": "HUB"})
    ]


def test_deliver_mapped_record_returns_wait_for_gem_when_unmapped() -> None:
    spec = MappingSpec(
        id="ip_fmap_wait",
        tenant_id="ten_01",
        name="Orders to ERP",
        source_type="canonical.order",
        target_connection_id="ip_conn_erp",
        target_entity_name="orders",
        rules=(
            MappingRule(
                target_field="erp_customer",
                rule_type=MappingRuleType.GEM_LOOKUP,
                source_field="customer_id",
                gem_entity_domain="canonical.customer",
            ),
        ),
    )
    http = _RecordingHttpClient()
    ports = _make_ports(
        http=http,
        gem_mappings={},
        specs={"ip_fmap_wait": spec},
        mapping_spec_id="ip_fmap_wait",
    )

    outcome = sync_entity_to_destination(
        {"customer_id": "CUST-UNKNOWN"},
        ports,
    )

    assert isinstance(outcome, WaitForGem)
    assert outcome.entity == "canonical.customer"
    assert outcome.source_id == "CUST-UNKNOWN"
    assert outcome.dest_connection_id == "ip_conn_erp"
    assert http.upserts == []


@pytest.mark.asyncio
async def test_stitch_catalog_sink_hydrates_mapping_spec_snapshot_deltas() -> None:
    backing_sink = ConfigSyncProvider.create_in_memory_sink(
        app_id=IP_CONFIG_APP_ID,
        tenant_id="ten_sync",
    )
    stitch_catalog = InMemoryStitchCatalogRegistry()
    runtime_registry = InMemoryIpRuntimeConfigRegistry()
    sink = IpStitchCatalogSink(
        stitch_catalog=stitch_catalog,
        backing_sink=backing_sink,
        tenant_id="ten_sync",
        runtime_config_registry=runtime_registry,
    )

    spec_payload: JsonDict = {
        "name": "Orders Spec",
        "source_type": "canonical.order",
        "target_connection_id": "ip_conn_dest",
        "target_entity_name": "erp_orders",
        "rules": [
            {
                "target_field": "dest_id",
                "rule_type": "GEM_LOOKUP",
                "source_field": "src_id",
                "gem_entity_domain": "canonical.order",
            }
        ],
        "is_active": True,
    }
    entity_rec = ConfigEntityRecord(
        entity_type=IpConfigEntityType.MAPPING_SPEC.value,
        entity_id="ip_fmap_snap_1",
        tenant_id="ten_sync",
        checksum=compute_payload_checksum(spec_payload),
        payload=spec_payload,
    )
    snapshot = ConfigSnapshot(
        app_id=IP_CONFIG_APP_ID,
        tenant_id="ten_sync",
        version=10,
        txid=10,
        entities=(entity_rec,),
        checksum=compute_snapshot_checksum((entity_rec,)),
    )
    await sink.apply_snapshot(snapshot)

    synced = runtime_registry.get_mapping_spec(
        tenant_id="ten_sync",
        mapping_spec_id="ip_fmap_snap_1",
    )
    assert synced is not None
    assert synced.target_entity_name == "erp_orders"
    assert synced.rules[0].rule_type is MappingRuleType.GEM_LOOKUP
    assert synced.rules[0].gem_entity_domain == "canonical.order"

    await sink.apply_delta(
        ConfigDeltaEvent(
            event_id="evt_del_1",
            app_id=IP_CONFIG_APP_ID,
            tenant_id="ten_sync",
            entity_type=IpConfigEntityType.MAPPING_SPEC.value,
            entity_id="ip_fmap_snap_1",
            action=ConfigChangeAction.DELETE,
            version=11,
            txid=11,
            checksum=compute_payload_checksum({}),
            payload={},
        )
    )
    assert (
        runtime_registry.get_mapping_spec(
            tenant_id="ten_sync",
            mapping_spec_id="ip_fmap_snap_1",
        )
        is None
    )


@pytest.mark.asyncio
async def test_stitch_catalog_sink_applies_connection_entity_delta_upsert() -> None:
    backing_sink = ConfigSyncProvider.create_in_memory_sink(
        app_id=IP_CONFIG_APP_ID,
        tenant_id="ten_sync",
    )
    stitch_catalog = InMemoryStitchCatalogRegistry()
    runtime_registry = InMemoryIpRuntimeConfigRegistry()
    sink = IpStitchCatalogSink(
        stitch_catalog=stitch_catalog,
        backing_sink=backing_sink,
        tenant_id="ten_sync",
        runtime_config_registry=runtime_registry,
    )

    ce_payload: JsonDict = {
        "id": "ip_cent_delta_1",
        "connection_id": "ip_conn_src",
        "stream_name": "asset_readings",
        "primary_key": ["reading_id"],
        "cursor_field": "observed_at",
        "sync_mode": "INCREMENTAL",
        "canonical_entity_type": "CANONICAL_ASSET_READING",
        "is_enabled": True,
    }
    await sink.apply_delta(
        ConfigDeltaEvent(
            event_id="evt_ce_upsert_1",
            app_id=IP_CONFIG_APP_ID,
            tenant_id="ten_sync",
            entity_type=IpConfigEntityType.CONNECTION_ENTITY.value,
            entity_id="ip_cent_delta_1",
            action=ConfigChangeAction.UPSERT,
            version=12,
            txid=12,
            checksum=compute_payload_checksum(ce_payload),
            payload=ce_payload,
        )
    )

    synced = runtime_registry.get_connection_entity(
        tenant_id="ten_sync",
        connection_id="ip_conn_src",
        stream_name="asset_readings",
    )
    assert synced is not None
    assert synced.id == "ip_cent_delta_1"
    assert synced.canonical_entity_type == "CANONICAL_ASSET_READING"
    assert synced.primary_key == ("reading_id",)


@pytest.mark.asyncio
async def test_stitch_catalog_sink_removes_connection_entity_on_delta_delete() -> None:
    backing_sink = ConfigSyncProvider.create_in_memory_sink(
        app_id=IP_CONFIG_APP_ID,
        tenant_id="ten_sync",
    )
    stitch_catalog = InMemoryStitchCatalogRegistry()
    runtime_registry = InMemoryIpRuntimeConfigRegistry()
    sink = IpStitchCatalogSink(
        stitch_catalog=stitch_catalog,
        backing_sink=backing_sink,
        tenant_id="ten_sync",
        runtime_config_registry=runtime_registry,
    )

    ce_payload: JsonDict = {
        "id": "ip_cent_delta_2",
        "connection_id": "ip_conn_src",
        "stream_name": "asset_readings",
        "primary_key": ["reading_id"],
        "sync_mode": "INCREMENTAL",
        "is_enabled": True,
    }
    await sink.apply_delta(
        ConfigDeltaEvent(
            event_id="evt_ce_upsert_2",
            app_id=IP_CONFIG_APP_ID,
            tenant_id="ten_sync",
            entity_type=IpConfigEntityType.CONNECTION_ENTITY.value,
            entity_id="ip_cent_delta_2",
            action=ConfigChangeAction.UPSERT,
            version=13,
            txid=13,
            checksum=compute_payload_checksum(ce_payload),
            payload=ce_payload,
        )
    )
    assert (
        runtime_registry.get_connection_entity(
            tenant_id="ten_sync",
            connection_id="ip_conn_src",
            stream_name="asset_readings",
        )
        is not None
    )

    await sink.apply_delta(
        ConfigDeltaEvent(
            event_id="evt_ce_delete_2",
            app_id=IP_CONFIG_APP_ID,
            tenant_id="ten_sync",
            entity_type=IpConfigEntityType.CONNECTION_ENTITY.value,
            entity_id="ip_cent_delta_2",
            action=ConfigChangeAction.DELETE,
            version=14,
            txid=14,
            checksum=compute_payload_checksum({}),
            payload={},
        )
    )
    assert (
        runtime_registry.get_connection_entity(
            tenant_id="ten_sync",
            connection_id="ip_conn_src",
            stream_name="asset_readings",
        )
        is None
    )
