"""Unit tests for ConditionGroup, IP_REPLICATION_GRAPH, IpHandlerRegistry, SyncPortBridge, and GEM Coordinator."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from config_sync.domain.checksum import compute_payload_checksum, compute_snapshot_checksum
from config_sync.domain.dtos import ConfigDeltaEvent, ConfigEntityRecord, ConfigSnapshot
from config_sync.domain.enums import ConfigChangeAction
from config_sync.provider import ConfigSyncProvider
from ip.engine.adapters.outbound.config_sync.ip_stitch_catalog_sink import IpStitchCatalogSink
from ip.engine.adapters.outbound.config_sync.runtime_config_registry import (
    InMemoryIpRuntimeConfigRegistry,
)
from ip.engine.adapters.outbound.stitches.delivery_support import (
    enforce_synced_connection_guards as _enforce_synced_connection_guards,
)
from ip.engine.adapters.outbound.stitches.ip_handler_ports_adapter import (
    _NotificationSenderAdapter,
)
from ip.engine.adapters.outbound.stitches.ip_handler_registry import IpHandlerRegistry
from ip.engine.adapters.outbound.stitches.outbound_http_delivery_adapter import (
    _build_safe_target_url,
    _extract_retry_after,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.adapters.outbound.stitches.sync_port_bridge import (
    AsyncGemClientPort,
    AsyncHttpClientPort,
    SyncGemClientBridge,
    SyncHttpClientBridge,
)
from ip.engine.application.use_cases.stitch.gem_dependency_coordinator import (
    GemDependencyCoordinator,
    GemWorkflowTransactionScope,
    ParkGemWaitCommand,
    UpsertGemAndWakeCommand,
    format_gem_lock_key,
    format_gem_wait_key,
    parse_gem_wait_key,
)
from ip.engine.domain.config_replication_graph import (
    IP_REPLICATION_GRAPH,
    topological_replication_order,
)
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.enums import IP_CONFIG_APP_ID, IpConfigEntityType, IpIdPrefix
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.domain.stitch.filter_predicate import (
    MAX_CONDITION_DEPTH,
    ConditionGroup,
    FilterOperator,
    FilterPredicate,
    evaluate_condition,
)
from ip.engine.domain.stitch.routing_decision import StitchRoutingDecision, StitchRoutingOutcome
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.handler_ports import (
    BlobStorage,
    DeliveryResult,
    GemClient,
    HandlerPorts,
    HandlerTag,
    HttpClient,
    JobSpawner,
    KafkaProducer,
    NotificationSender,
    ReplicaReader,
    RetryablePortError,
    RetryLater,
    SftpClient,
    WaitForGem,
    resolve_gem_source_connection_id,
)
from ip.engine.ports.outbound.notification_outbox_port import NotificationOutboxPort
from ip.engine.ports.outbound.runtime_config_registry_port import (
    SyncedConnectionMetadataDTO,
    SyncedConnectionPolicyDTO,
)
from notification.domain.constants import NotificationEventType
from orchestration.application.default_error_policy import DefaultStepErrorPolicy
from orchestration.application.services.handler_registry import InMemoryHandlerRegistry
from orchestration.application.services.registries import InMemoryWorkflowDefinitionRegistry
from orchestration.application.services.step_scheduler_service import WorkflowStepSchedulerService
from orchestration.application.use_cases.claim_steps_use_case import (
    ClaimStepsCommand,
    ClaimStepsUseCase,
)
from orchestration.application.use_cases.complete_step_use_case import CompleteStepUseCase
from orchestration.application.use_cases.fail_step_use_case import FailStepUseCase
from orchestration.application.use_cases.job_handler_executor import (
    ExecuteJobWorkerTickCommand,
    JobHandlerExecutor,
)
from orchestration.application.use_cases.resolve_match_conditions_use_case import (
    ResolveMatchConditionsUseCase,
)
from orchestration.application.use_cases.start_run_use_case import (
    StartRunCommand,
    StartRunUseCase,
)
from orchestration.domain.constants import RunStatus, StepFailureCode, StepStatus
from orchestration.domain.handler import (
    HANDLER_NODE_KEY,
    HandlerCompleted,
    HandlerExecutionScope,
    HandlerOutcome,
    HandlerRetryableFailure,
    HandlerSpec,
    HandlerTerminalFailure,
)
from orchestration.ports.outbound.repository_ports import WorkflowUnitOfWorkPort
from orchestration.testing.in_memory_uow import InMemoryWorkflowUnitOfWork
from seedwork.domain.types import JsonDict
from seedwork.events import EventEnvelope


@dataclass(frozen=True)
class _SampleInvoiceDTO:
    source_id: str
    source_connection_id: str
    vendor_account_id: str
    invoice_number: str
    total_amount: int

    @classmethod
    def from_dict(cls, raw: JsonDict) -> _SampleInvoiceDTO:
        return cls(
            source_id=str(raw["source_id"]),
            source_connection_id=str(raw["source_connection_id"]),
            vendor_account_id=str(raw["vendor_account_id"]),
            invoice_number=str(raw["invoice_number"]),
            total_amount=int(str(raw["total_amount"])),
        )


class _FakeGemRepo(GlobalEntityMapRepositoryPort):
    def __init__(self) -> None:
        self.entries: dict[tuple[str, str, str, str, str], GlobalEntityMap] = {}

    async def save(self, entity_map: GlobalEntityMap) -> None:
        self.entries = {
            existing_key: existing_val
            for existing_key, existing_val in self.entries.items()
            if existing_val.id != entity_map.id
        }
        key = (
            entity_map.tenant_id,
            str(entity_map.entity_domain),
            entity_map.source_connection_id,
            entity_map.source_entity_id,
            entity_map.dest_connection_id or "",
        )
        self.entries[key] = entity_map

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        for (t, dom, src_c, src_id, _dst), entry in self.entries.items():
            if (t, dom, src_c, src_id) == (
                tenant_id,
                str(entity_domain),
                source_connection_id,
                source_entity_id,
            ):
                return entry
        return None

    async def get_by_source_and_dest(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str,
    ) -> GlobalEntityMap | None:
        return self.entries.get(
            (
                tenant_id,
                str(entity_domain),
                source_connection_id,
                source_entity_id,
                dest_connection_id,
            )
        )

    async def get_by_canonical_id(
        self,
        tenant_id: str,
        canonical_id: str,
    ) -> Sequence[GlobalEntityMap]:
        return tuple(
            e
            for e in self.entries.values()
            if e.tenant_id == tenant_id and e.canonical_id == canonical_id
        )

    async def list_entries(
        self,
        tenant_id: str,
        *,
        entity_domain: str | None = None,
        source_connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[GlobalEntityMap]:
        _ = (entity_domain, source_connection_id, limit, offset)
        return tuple(e for e in self.entries.values() if e.tenant_id == tenant_id)

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
    ) -> Sequence[GlobalEntityMap]:
        return tuple(
            e for e in self.entries.values() if e.tenant_id == tenant_id and e.trace_id == trace_id
        )


class _InMemoryGemTxScope(GemWorkflowTransactionScope):
    def __init__(
        self,
        workflow: WorkflowUnitOfWorkPort,
        entity_maps: GlobalEntityMapRepositoryPort,
    ) -> None:
        self._workflow = workflow
        self._entity_maps = entity_maps

    @property
    def workflow(self) -> WorkflowUnitOfWorkPort:
        return self._workflow

    @property
    def entity_maps(self) -> GlobalEntityMapRepositoryPort:
        return self._entity_maps

    async def commit(self) -> None:
        await self._workflow.commit()


class _StubAsyncHttp(AsyncHttpClientPort):
    def __init__(self, *, response: DeliveryResult | None = None, delay: float = 0.0) -> None:
        self.posted: list[tuple[str, JsonDict]] = []
        self._response = response or DeliveryResult(external_id="EXT_BILL_552", status_code=200)
        self._delay = delay

    async def upsert(
        self,
        path: str,
        body: JsonDict,
        *,
        response_id_path: str | None = None,
    ) -> DeliveryResult:
        _ = response_id_path
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        self.posted.append((path, body))
        return self._response

    async def send(self, request: JsonDict) -> DeliveryResult:
        self.posted.append(("/send", request))
        return DeliveryResult(external_id=None, status_code=202)


class _StubAsyncGem(AsyncGemClientPort):
    def __init__(self, repo: _FakeGemRepo, tenant_id: str, dest_conn: str) -> None:
        self._repo = repo
        self._tenant_id = tenant_id
        self._dest_conn = dest_conn

    async def get_id(
        self,
        entity: str,
        source_id: str,
        *,
        source_connection_id: str = "",
        dest_connection_id: str = "",
    ) -> str | None:
        rec = await self._repo.get_by_source_and_dest(
            tenant_id=self._tenant_id,
            entity_domain=entity,
            source_connection_id=source_connection_id,
            source_entity_id=source_id,
            dest_connection_id=dest_connection_id or self._dest_conn,
        )
        return rec.dest_entity_id if rec is not None else None

    async def link(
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
        entry = GlobalEntityMap.create(
            tenant_id=self._tenant_id,
            trace_id="trc_stub_link",
            entity_domain=entity,
            canonical_id=canonical_id or f"ip_norm_{source_id}",
            source_connection_id=source_connection_id,
            source_entity_id=source_id,
            dest_connection_id=dest_connection_id or self._dest_conn,
            dest_entity_id=dest_id,
            natural_key=natural_key,
        )
        await self._repo.save(entry)
        return entry.id


class _UnusedSftp(SftpClient):
    def upload(self, bundle: JsonDict) -> DeliveryResult:
        _ = bundle
        return DeliveryResult(status_code=200)

    def download(self, path: str) -> bytes:
        return path.encode("utf-8")


class _UnusedKafka(KafkaProducer):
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


class _UnusedStorage(BlobStorage):
    def merge_pdfs(self, *, urls: Sequence[str], filename: str) -> JsonDict:
        return {"filename": filename, "count": len(urls)}

    def get_bytes(self, uri: str) -> bytes:
        return uri.encode("utf-8")

    def put_bytes(
        self, key: str, data: bytes, *, content_type: str = "application/octet-stream"
    ) -> str:
        _ = (data, content_type)
        return f"s3://bucket/{key}"


class _UnusedSpawner(JobSpawner):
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
        return "wf_run_child"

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
        return "wf_run_delayed"


class _UnusedReplica(ReplicaReader):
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


class _UnusedNotify(NotificationSender):
    def emit(self, *, event_type: str, payload: JsonDict) -> None:
        _ = (event_type, payload)


def test_filter_predicate_prefers_explicit_length_dict_key_over_virtual_length() -> None:
    """Explicit dict key `package.length` must evaluate to 48, not dict key count 2."""
    cond = ConditionGroup(
        all=(
            FilterPredicate(field="package.length", op=FilterOperator.EQ, value=48),
            FilterPredicate(field="attachments.length", op=FilterOperator.GT, value=0),
            FilterPredicate(field="meta.region", op=FilterOperator.STARTS_WITH, value="US-"),
        )
    )
    payload: JsonDict = {
        "package": {"length": 48, "width": 40},
        "attachments": ["a.pdf", "b.pdf"],
        "meta": {"region": "US-EAST"},
    }
    assert evaluate_condition(cond, payload).is_ok


def test_condition_group_rejects_empty_any_or_ambiguous_nodes() -> None:
    empty_any = ConditionGroup(any=())
    assert empty_any.to_dict() == {"any": []}
    assert evaluate_condition(empty_any, {"status": "ANY"}).is_err

    ambiguous = ConditionGroup.from_dict({"all": [], "any": []})
    assert ambiguous.is_err

    missing_op = ConditionGroup.from_dict({"field": "status"})
    assert missing_op.is_err


def test_condition_group_evaluates_nested_any_all_not_tree() -> None:
    raw_tree: JsonDict = {
        "any": [
            {
                "all": [
                    {"field": "status", "op": "EQ", "value": "APPROVED"},
                    {"field": "currency", "op": "EQ", "value": "USD"},
                    {"field": "total_amount", "op": "GTE", "value": 1000},
                ]
            },
            {
                "all": [
                    {"field": "priority", "op": "EQ", "value": "URGENT"},
                    {"not": {"field": "vendor_tier", "op": "EQ", "value": "BLOCKED"}},
                ]
            },
        ]
    }
    parsed_res = ConditionGroup.from_dict(raw_tree)
    assert parsed_res.is_ok
    condition = parsed_res.unwrap()

    assert evaluate_condition(
        condition, {"status": "PENDING", "priority": "URGENT", "vendor_tier": "GOLD"}
    ).is_ok
    fail_res = evaluate_condition(
        condition,
        {
            "status": "APPROVED",
            "currency": "EUR",
            "total_amount": 500,
            "priority": "NORMAL",
            "vendor_tier": "GOLD",
        },
    )
    assert fail_res.is_err
    assert "None of ANY branches matched" in fail_res.unwrap_err().detail


def test_stitch_idempotency_key_isolates_multiple_stitches_targeting_same_handler() -> None:
    st_us = Stitch(
        id="ip_stch_us",
        tenant_id="t1",
        canonical_event_type="erp.invoice.upserted",
        blueprint_id="erp.upsert_bill",
        bindings={"destination": ("ip_conn_us",)},
        idempotency_key_field="source_id",
    )
    st_ca = Stitch(
        id="ip_stch_ca",
        tenant_id="t1",
        canonical_event_type="erp.invoice.upserted",
        blueprint_id="erp.upsert_bill",
        bindings={"destination": ("ip_conn_ca",)},
        idempotency_key_field="source_id",
    )
    payload: JsonDict = {"source_id": "INV-900"}
    assert st_us.extract_idempotency_key(payload, "evt_1") != st_ca.extract_idempotency_key(
        payload, "evt_1"
    )


def test_replication_graph_orders_layer_zero_before_dependents() -> None:
    ordered = topological_replication_order(IP_REPLICATION_GRAPH)
    entity_order = [node.entity_type for node in ordered]
    assert entity_order.index(IpConfigEntityType.CONNECTION) < entity_order.index(
        IpConfigEntityType.CONNECTION_POLICY
    )
    assert entity_order.index(IpConfigEntityType.CONNECTION) < entity_order.index(
        IpConfigEntityType.STITCH
    )
    assert entity_order.index(IpConfigEntityType.MAPPING_SPEC) < entity_order.index(
        IpConfigEntityType.STITCH
    )


def test_replication_graph_forbids_shared_rows_on_tenant_stitches() -> None:
    stitch_node = next(
        n for n in IP_REPLICATION_GRAPH if n.entity_type == IpConfigEntityType.STITCH
    )
    assert stitch_node.include_shared is False


def test_stitch_routing_decision_uses_srd_prefix() -> None:
    decision = StitchRoutingDecision.create(
        tenant_id="t1",
        trace_id="ip_trc_1",
        correlation_id="corr_1",
        stitch_id="ip_stch_1",
        canonical_event_type="erp.invoice.upserted",
        outcome=StitchRoutingOutcome.FILTERED,
        reason="currency EQ USD failed",
    )
    assert decision.id.startswith(f"{IpIdPrefix.STITCH_ROUTING_DECISION.value}_")


@pytest.mark.asyncio
async def test_sync_port_bridge_guards_loop_deadlock_with_bounded_timeout() -> None:
    loop = asyncio.get_running_loop()
    slow_http = _StubAsyncHttp(delay=1.0)
    bridge = SyncHttpClientBridge(slow_http, loop, timeout_seconds=0.05)

    # Calling sync bridge from the asyncio event loop thread raises immediately instead of deadlocking.
    with pytest.raises(RuntimeError, match="event loop thread"):
        bridge.upsert("/bill", {"id": "1"})

    # Calling from a worker thread times out cleanly and raises RetryablePortError.
    with pytest.raises(RetryablePortError, match="timed out"):
        await asyncio.to_thread(bridge.upsert, "/bill", {"id": "1"})


@pytest.mark.asyncio
async def test_ip_handler_registry_maps_non_2xx_delivery_results_to_retry_or_terminal() -> None:
    orch_reg = InMemoryHandlerRegistry()
    loop = asyncio.get_running_loop()

    def _dummy_ports(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
        _ = (scope, payload)
        return HandlerPorts(
            http=SyncHttpClientBridge(_StubAsyncHttp(), loop),
            gem=SyncGemClientBridge(_StubAsyncGem(_FakeGemRepo(), "t1", "c1"), loop),
            sftp=_UnusedSftp(),
            kafka=_UnusedKafka(),
            blobs=_UnusedStorage(),
            jobs=_UnusedSpawner(),
            replicas=_UnusedReplica(),
            notify=_UnusedNotify(),
        )

    ip_reg = IpHandlerRegistry(registry=orch_reg, ports_factory=_dummy_ports)
    assert ip_reg.register(
        "erp.rate_limit",
        lambda _d, _p: DeliveryResult(status_code=429, retry_after=timedelta(seconds=45)),
        name="Rate Limit",
    ).is_ok
    assert ip_reg.register(
        "erp.timeout_408",
        lambda _d, _p: DeliveryResult(
            status_code=408, metadata={"secret_token": "leak_me", "request_id": "req_1"}
        ),
        name="Timeout 408",
    ).is_ok
    assert ip_reg.register(
        "erp.redirect_302",
        lambda _d, _p: DeliveryResult(status_code=302, metadata={"authorization": "Bearer xyz"}),
        name="Redirect 302",
    ).is_ok
    assert ip_reg.register(
        "erp.bad_req",
        lambda _d, _p: DeliveryResult(
            status_code=400, metadata={"err": "invalid", "request_id": "req_400"}
        ),
        name="Bad Request",
    ).is_ok
    assert ip_reg.register(
        "erp.port_err",
        lambda _d, _p: (_ for _ in ()).throw(RetryablePortError("503 down")),
        name="Port Err",
    ).is_ok
    assert ip_reg.register(
        "erp.conn_err",
        lambda _d, _p: (_ for _ in ()).throw(ConnectionError("socket reset")),
        name="Conn Err",
    ).is_ok
    assert ip_reg.register(
        "erp.bad_wait",
        lambda _d, _p: WaitForGem("vendor", "v_1"),
        name="Empty Conn Wait",
    ).is_ok

    scope = HandlerExecutionScope(
        tenant_id="t1", run_id="r1", step_run_id="s1", handler_id="h1", trace_id="tr1"
    )

    async def _invoke(handler_id: str) -> object:
        raw = orch_reg.get(handler_id).unwrap().fn({}, scope)
        return await raw if inspect.isawaitable(raw) else raw

    rl_out = await _invoke("erp.rate_limit")
    assert isinstance(rl_out, HandlerRetryableFailure)
    assert rl_out.error_code == StepFailureCode.RATE_LIMITED
    assert rl_out.retry_after == timedelta(seconds=45)

    timeout_out = await _invoke("erp.timeout_408")
    assert isinstance(timeout_out, HandlerRetryableFailure)
    assert timeout_out.error_code == StepFailureCode.UPSTREAM_5XX
    assert "leak_me" not in timeout_out.message
    assert "req_1" in timeout_out.message

    redirect_out = await _invoke("erp.redirect_302")
    assert isinstance(redirect_out, HandlerTerminalFailure)
    assert redirect_out.error_code == StepFailureCode.UPSTREAM_4XX
    assert "Bearer xyz" not in redirect_out.message

    bad_out = await _invoke("erp.bad_req")
    assert isinstance(bad_out, HandlerTerminalFailure)
    assert bad_out.error_code == StepFailureCode.UPSTREAM_4XX

    port_out = await _invoke("erp.port_err")
    assert isinstance(port_out, HandlerRetryableFailure)
    assert port_out.error_code == StepFailureCode.UPSTREAM_5XX

    conn_out = await _invoke("erp.conn_err")
    assert isinstance(conn_out, HandlerRetryableFailure)
    assert conn_out.error_code == StepFailureCode.CONNECTION_ERROR

    wait_out = await _invoke("erp.bad_wait")
    assert isinstance(wait_out, HandlerTerminalFailure)
    assert wait_out.error_code == StepFailureCode.VALIDATION_REJECTED


@pytest.mark.asyncio
async def test_plain_sync_handlers_auto_link_gem_waking_dependents_atomically() -> None:
    """Proves full Vendor -> auto GEM link -> Bill wakeup inside Phase 3 atomic commit."""

    def upsert_vendor(payload: JsonDict, http: HttpClient) -> DeliveryResult:
        _ = http
        return DeliveryResult(external_id=f"EXT_V_{payload['source_id']}", status_code=200)

    def upsert_bill(
        invoice: _SampleInvoiceDTO, gem: GemClient, http: HttpClient
    ) -> DeliveryResult | WaitForGem | RetryLater:
        vendor_id = gem.get_id(
            "vendor",
            invoice.vendor_account_id,
            source_connection_id=invoice.source_connection_id,
        )
        if vendor_id is None:
            return WaitForGem(
                "vendor",
                invoice.vendor_account_id,
                source_connection_id=invoice.source_connection_id,
            )
        return http.upsert(
            "/bill",
            {
                "VendorRef": {"value": vendor_id},
                "DocNumber": invoice.invoice_number,
                "TotalAmt": invoice.total_amount,
            },
        )

    loop = asyncio.get_running_loop()
    uow = InMemoryWorkflowUnitOfWork()
    gem_repo = _FakeGemRepo()
    async_http = _StubAsyncHttp()
    async_gem = _StubAsyncGem(gem_repo, "t1", "ip_conn_erp")

    def _ports_factory(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
        _ = (scope, payload)
        return HandlerPorts(
            http=SyncHttpClientBridge(async_http, loop),
            sftp=_UnusedSftp(),
            kafka=_UnusedKafka(),
            gem=SyncGemClientBridge(async_gem, loop),
            blobs=_UnusedStorage(),
            jobs=_UnusedSpawner(),
            replicas=_UnusedReplica(),
            notify=_UnusedNotify(),
        )

    def_reg = InMemoryWorkflowDefinitionRegistry()
    orch_reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    ip_reg = IpHandlerRegistry(registry=orch_reg, ports_factory=_ports_factory)
    assert ip_reg.register(
        "erp.upsert_vendor",
        lambda data, p: upsert_vendor(data, p.http),
        name="Upsert Vendor",
        tags=(HandlerTag.GEM_LINK,),
    ).is_ok
    assert ip_reg.register(
        "erp.upsert_bill",
        lambda data, p: upsert_bill(_SampleInvoiceDTO.from_dict(data), p.gem, p.http),
        name="Upsert Bill",
        tags=(HandlerTag.GEM_LINK,),
    ).is_ok

    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=lambda: uow, definition_registry=def_reg, step_scheduler=scheduler
    )

    @asynccontextmanager
    async def _tx_scope() -> AsyncIterator[GemWorkflowTransactionScope]:
        async with uow:
            yield _InMemoryGemTxScope(uow, gem_repo)

    coordinator = GemDependencyCoordinator(
        tx_scope_factory=_tx_scope,
        match_resolver=match_resolver,
        entity_map_repo_from_uow=lambda _u: gem_repo,
    )
    start_run = StartRunUseCase(
        uow_factory=lambda: uow, definition_registry=def_reg, step_scheduler=scheduler
    )
    executor = JobHandlerExecutor(
        uow_factory=lambda: uow,
        handler_registry=orch_reg,
        claim_steps_use_case=ClaimStepsUseCase(
            uow_factory=lambda: uow,
            definition_registry=def_reg,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
        ),
        complete_step_use_case=CompleteStepUseCase(
            uow_factory=lambda: uow,
            definition_registry=def_reg,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
        ),
        fail_step_use_case=FailStepUseCase(
            uow_factory=lambda: uow,
            definition_registry=def_reg,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
            error_policy=DefaultStepErrorPolicy(),
        ),
        dependency_readiness=coordinator,
        in_tx_completion_hook=coordinator,
    )

    now = datetime(2026, 12, 3, 17, 0, tzinfo=UTC)
    bill_run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t1",
                    workflow_id="erp.upsert_bill",
                    idempotency_key="inv_901",
                    input_payload={
                        "source_id": "SRC_INV_901",
                        "source_connection_id": "ip_conn_src",
                        "vendor_account_id": "SRC_V_44",
                        "invoice_number": "INV-901",
                        "total_amount": 1250,
                    },
                    trace_id="ip_trc_901",
                    resource_scope_id="ip_conn_erp",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )

    # Bill runs first -> Vendor missing -> parks WAITING cleanly
    tick1 = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w1", now=now))
    assert tick1.is_ok
    assert len(tick1.unwrap().waiting_step_ids) == 1

    # Vendor runs -> completes -> in_tx_completion_hook auto-links GEM + wakes Bill in ONE tx!
    assert (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t1",
                workflow_id="erp.upsert_vendor",
                idempotency_key="v_44",
                input_payload={
                    "entity_domain": "vendor",
                    "source_connection_id": "ip_conn_src",
                    "source_id": "SRC_V_44",
                    "canonical_id": "canon_v_44",
                },
                trace_id="ip_trc_v44",
                resource_scope_id="ip_conn_erp",
                now=now + timedelta(seconds=2),
            )
        )
    ).is_ok

    tick2 = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w1", now=now + timedelta(seconds=3))
    )
    assert tick2.is_ok
    assert len(tick2.unwrap().completed_step_ids) == 1

    # Bill was automatically woken to READY -> tick3 executes and delivers to HTTP!
    tick3 = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w1", now=now + timedelta(seconds=4))
    )
    assert tick3.is_ok
    assert len(tick3.unwrap().completed_step_ids) == 1
    assert (await uow.runs.get_by_id("t1", bill_run_id)).unwrap().status == RunStatus.SUCCEEDED
    assert async_http.posted == [
        (
            "/bill",
            {"VendorRef": {"value": "EXT_V_SRC_V_44"}, "DocNumber": "INV-901", "TotalAmt": 1250},
        )
    ]


def _setup_gem_coordinator_harness() -> tuple[
    InMemoryWorkflowUnitOfWork,
    _FakeGemRepo,
    StartRunUseCase,
    ClaimStepsUseCase,
    GemDependencyCoordinator,
]:
    def _noop(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = scope
        return HandlerCompleted(output=dict(payload))

    def_reg = InMemoryWorkflowDefinitionRegistry()
    handler_reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    assert handler_reg.register(
        HandlerSpec(
            id="erp.bill_sync",
            name="Bill Sync",
            description="Needs vendor mapping",
            fn=_noop,
            tags=("gem",),
        )
    ).is_ok

    uow = InMemoryWorkflowUnitOfWork()
    gem_repo = _FakeGemRepo()
    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    start_run = StartRunUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    claim_steps = ClaimStepsUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )

    @asynccontextmanager
    async def _tx_scope() -> AsyncIterator[GemWorkflowTransactionScope]:
        async with uow:
            yield _InMemoryGemTxScope(uow, gem_repo)

    coordinator = GemDependencyCoordinator(
        tx_scope_factory=_tx_scope,
        match_resolver=match_resolver,
        entity_map_repo_from_uow=lambda _u: gem_repo,
    )
    return uow, gem_repo, start_run, claim_steps, coordinator


@pytest.mark.asyncio
async def test_gem_coordinator_parks_step_with_advisory_lock_then_wakes_on_upsert() -> None:
    uow, _gem_repo, start_run, claim_steps, coordinator = _setup_gem_coordinator_harness()
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t1",
                    workflow_id="erp.bill_sync",
                    idempotency_key="bill_1",
                    input_payload={"vendor_id": "src_44"},
                    trace_id="ip_trc_gem_1",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )

    claimed = (
        (await claim_steps.execute(ClaimStepsCommand(worker_id="w1", now=now)))
        .unwrap()
        .claimed_steps[0]
    )

    park_res = await coordinator.park_if_missing(
        ParkGemWaitCommand(
            tenant_id="t1",
            run_id=run_id,
            node_key=HANDLER_NODE_KEY,
            fencing_retry_count=claimed.context.retry_count,
            entity_domain="vendor",
            source_connection_id="ip_conn_src",
            source_entity_id="src_44",
            dest_connection_id="ip_conn_dest",
            timeout=timedelta(minutes=30),
            existing_input_payload=claimed.input_payload,
            now=now,
        )
    )
    assert park_res.is_ok
    assert park_res.unwrap().was_parked is True
    assert (
        format_gem_lock_key("t1", "vendor", "ip_conn_src", "src_44", "ip_conn_dest")
        in uow.acquired_locks
    )

    wake_res = await coordinator.upsert_gem_and_wake_waiters(
        UpsertGemAndWakeCommand(
            entity_map=GlobalEntityMap.create(
                tenant_id="t1",
                trace_id="ip_trc_gem_vendor",
                entity_domain="vendor",
                canonical_id="canon_v44",
                source_connection_id="ip_conn_src",
                source_entity_id="src_44",
                dest_connection_id="ip_conn_dest",
                dest_entity_id="dest_88",
            ),
            now=now + timedelta(seconds=10),
        )
    )
    assert wake_res.is_ok
    assert len(wake_res.unwrap().woken_step_ids) == 1
    assert (
        format_gem_wait_key("vendor", "ip_conn_src", "src_44", "ip_conn_dest")
        == "gem:vendor:ip_conn_src:src_44:ip_conn_dest"
    )

    run_woken = (await uow.runs.get_by_id("t1", run_id)).unwrap()
    assert run_woken.steps[HANDLER_NODE_KEY].status == StepStatus.READY


@pytest.mark.asyncio
async def test_gem_coordinator_expires_timed_out_waits_once_without_starvation() -> None:
    uow, _gem_repo, start_run, claim_steps, coordinator = _setup_gem_coordinator_harness()
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)

    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t1",
                    workflow_id="erp.bill_sync",
                    idempotency_key="bill_timeout",
                    input_payload={"vendor_id": "src_missing"},
                    trace_id="ip_trc_timeout",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )
    claimed = (
        (await claim_steps.execute(ClaimStepsCommand(worker_id="w1", now=now)))
        .unwrap()
        .claimed_steps[0]
    )

    assert (
        await coordinator.park_if_missing(
            ParkGemWaitCommand(
                tenant_id="t1",
                run_id=run_id,
                node_key=HANDLER_NODE_KEY,
                fencing_retry_count=claimed.context.retry_count,
                entity_domain="vendor",
                source_connection_id="ip_conn_src",
                source_entity_id="src_missing",
                dest_connection_id="ip_conn_dest",
                timeout=timedelta(minutes=15),
                existing_input_payload=claimed.input_payload,
                now=now,
            )
        )
    ).is_ok

    expired_res = await coordinator.expire_timed_out_waits(now=now + timedelta(minutes=16))
    assert expired_res.is_ok
    assert len(expired_res.unwrap()) == 1

    # Second sweep must find 0 expired matches (proving match was marked is_satisfied=True).
    second_sweep = await coordinator.expire_timed_out_waits(now=now + timedelta(minutes=17))
    assert second_sweep.is_ok
    assert second_sweep.unwrap() == ()

    run_expired = (await uow.runs.get_by_id("t1", run_id)).unwrap()
    assert run_expired.status == RunStatus.FAILED
    assert (
        run_expired.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.DEPENDENCY_TIMEOUT.value
    )


def test_condition_group_rejects_excessive_nesting_depth() -> None:
    nested: JsonDict = {"field": "status", "op": "EQ", "value": "OK"}
    for _ in range(MAX_CONDITION_DEPTH + 2):
        nested = {"not": nested}
    res = ConditionGroup.from_dict(nested)
    assert res.is_err
    assert "maximum nesting depth" in res.unwrap_err().message


def test_condition_group_rejects_ambiguous_multi_branch_init() -> None:
    with pytest.raises(ValueError, match="at most one"):
        ConditionGroup(
            all=(FilterPredicate(field="a", op=FilterOperator.EQ, value=1),),
            any=(FilterPredicate(field="b", op=FilterOperator.EQ, value=2),),
        )


def test_gem_wait_key_roundtrips_colon_delimited_shopify_gid() -> None:
    gid = "gid://shopify/Customer/987654321"
    key = format_gem_wait_key("customer", "ip_conn_src", gid, "ip_conn_erp")
    parsed = parse_gem_wait_key(key)
    assert parsed == ("customer", "ip_conn_src", gid, "ip_conn_erp")


def test_stitch_update_metadata_clears_mapping_spec_id_to_none() -> None:
    stitch = Stitch(
        id="ip_stch_clear_1",
        tenant_id="t1",
        canonical_event_type="erp.invoice.upserted",
        blueprint_id="erp.sync_bill",
        mapping_spec_id="ip_ms_old",
    )
    stitch.update_activation(name="Renamed")
    assert stitch.mapping_spec_id == "ip_ms_old"
    stitch.update_activation(mapping_spec_id=None)
    assert stitch.mapping_spec_id is None


@pytest.mark.asyncio
async def test_ip_stitch_catalog_sink_fails_closed_on_corrupted_condition() -> None:
    registry = InMemoryStitchCatalogRegistry()
    backing = ConfigSyncProvider.create_in_memory_sink(app_id=IP_CONFIG_APP_ID, tenant_id="t1")
    sink = IpStitchCatalogSink(stitch_catalog=registry, backing_sink=backing, tenant_id="t1")

    corrupt_payload: JsonDict = {
        "id": "ip_stch_corrupt",
        "tenant_id": "t1",
        "canonical_event_type": "erp.invoice.upserted",
        "blueprint_id": "erp.sync_bill",
        "condition": {"invalid_key": 123},
        "status": "ACTIVE",
    }
    corrupt_entity = ConfigEntityRecord(
        entity_type=IpConfigEntityType.STITCH.value,
        entity_id="ip_stch_corrupt",
        tenant_id="t1",
        payload=corrupt_payload,
        checksum=compute_payload_checksum(corrupt_payload),
    )
    snap = ConfigSnapshot(
        app_id=IP_CONFIG_APP_ID,
        tenant_id="t1",
        version=1,
        txid=1,
        entities=(corrupt_entity,),
        checksum=compute_snapshot_checksum((corrupt_entity,)),
    )
    await sink.apply_snapshot(snap)
    hydrated = registry.get_stitch(tenant_id="t1", stitch_id="ip_stch_corrupt")
    assert hydrated is not None
    # Corrupted condition MUST fail closed (never match any payload).
    assert hydrated.evaluate_payload({"status": "APPROVED"}).is_err


class _RecordingNotificationOutbox(NotificationOutboxPort):
    def __init__(self) -> None:
        self.envelopes: list[EventEnvelope] = []

    async def publish_envelope(self, envelope: EventEnvelope) -> None:
        self.envelopes.append(envelope)


def test_build_safe_target_url_allows_relative_path() -> None:
    resolved = _build_safe_target_url("https://api.erp.example.com/v1", "/orders/123")
    assert resolved == "https://api.erp.example.com/v1/orders/123"


def test_build_safe_target_url_rejects_origin_escape() -> None:
    with pytest.raises(ValueError, match="cannot override configured origin"):
        _build_safe_target_url("https://api.erp.example.com", "https://evil.example.com/steal")
    with pytest.raises(ValueError, match="cannot override configured origin"):
        _build_safe_target_url("https://api.erp.example.com", "//evil.example.com/steal")


def test_extract_retry_after_parses_numeric_seconds() -> None:
    headers = httpx.Headers({"Retry-After": "42"})
    assert _extract_retry_after(headers) == timedelta(seconds=42)


def test_extract_retry_after_parses_http_date() -> None:
    now = datetime(2026, 5, 1, 10, 0, 0, tzinfo=UTC)
    headers = httpx.Headers({"Retry-After": "Fri, 01 May 2026 10:02:00 GMT"})
    assert _extract_retry_after(headers, now=now) == timedelta(seconds=120)


def test_enforce_synced_connection_guards_rejects_disabled_policy() -> None:
    reg = InMemoryIpRuntimeConfigRegistry()
    reg.upsert_connection_policy(
        SyncedConnectionPolicyDTO(
            id="ip_cpol_1",
            tenant_id="t1",
            connection_id="ip_conn_1",
            is_enabled=False,
        )
    )
    with pytest.raises(ValueError, match="disabled by ConnectionPolicy"):
        _enforce_synced_connection_guards(
            runtime_config_registry=reg,
            tenant_id="t1",
            connection_id="ip_conn_1",
        )


def test_enforce_synced_connection_guards_rejects_deactivated_connection() -> None:
    reg = InMemoryIpRuntimeConfigRegistry()
    reg.upsert_connection(
        SyncedConnectionMetadataDTO(
            id="ip_conn_1",
            tenant_id="t1",
            app_id="erp_alpha",
            name="ERP Primary",
            auth_type=AuthType.OAUTH2,
            status=ConnectionStatus.DEACTIVATED,
        )
    )
    with pytest.raises(ValueError, match="deactivated"):
        _enforce_synced_connection_guards(
            runtime_config_registry=reg,
            tenant_id="t1",
            connection_id="ip_conn_1",
        )


@pytest.mark.asyncio
async def test_ip_stitch_catalog_sink_hydrates_connection_policy_snapshot() -> None:
    stitch_reg = InMemoryStitchCatalogRegistry()
    runtime_reg = InMemoryIpRuntimeConfigRegistry()
    backing = ConfigSyncProvider.create_in_memory_sink(app_id=IP_CONFIG_APP_ID, tenant_id="t1")
    sink = IpStitchCatalogSink(
        stitch_catalog=stitch_reg,
        runtime_config_registry=runtime_reg,
        backing_sink=backing,
        tenant_id="t1",
    )

    conn_payload: JsonDict = {
        "id": "ip_conn_erp_1",
        "tenant_id": "t1",
        "app_id": "erp_alpha",
        "name": "ERP Primary",
        "auth_type": "OAUTH2",
        "status": "ACTIVE",
        "public_config": {"base_url": "https://erp.example.com"},
    }
    policy_payload: JsonDict = {
        "id": "ip_cpol_erp_1",
        "tenant_id": "t1",
        "connection_id": "ip_conn_erp_1",
        "is_enabled": False,
        "rate_limit_rpm": 300,
    }
    entities = (
        ConfigEntityRecord(
            entity_type=IpConfigEntityType.CONNECTION.value,
            entity_id="ip_conn_erp_1",
            tenant_id="t1",
            payload=conn_payload,
            checksum=compute_payload_checksum(conn_payload),
        ),
        ConfigEntityRecord(
            entity_type=IpConfigEntityType.CONNECTION_POLICY.value,
            entity_id="ip_cpol_erp_1",
            tenant_id="t1",
            payload=policy_payload,
            checksum=compute_payload_checksum(policy_payload),
        ),
    )
    snap = ConfigSnapshot(
        app_id=IP_CONFIG_APP_ID,
        tenant_id="t1",
        version=1,
        txid=1,
        entities=entities,
        checksum=compute_snapshot_checksum(entities),
    )
    await sink.apply_snapshot(snap)

    conn_meta = runtime_reg.get_connection(tenant_id="t1", connection_id="ip_conn_erp_1")
    assert conn_meta is not None
    assert conn_meta.status is ConnectionStatus.ACTIVE
    assert conn_meta.public_config["base_url"] == "https://erp.example.com"
    policy = runtime_reg.get_connection_policy(tenant_id="t1", connection_id="ip_conn_erp_1")
    assert policy is not None
    assert policy.is_enabled is False
    assert policy.rate_limit_rpm == 300


@pytest.mark.asyncio
async def test_ip_stitch_catalog_sink_applies_connection_policy_delta() -> None:
    stitch_reg = InMemoryStitchCatalogRegistry()
    runtime_reg = InMemoryIpRuntimeConfigRegistry()
    backing = ConfigSyncProvider.create_in_memory_sink(app_id=IP_CONFIG_APP_ID, tenant_id="t1")
    sink = IpStitchCatalogSink(
        stitch_catalog=stitch_reg,
        runtime_config_registry=runtime_reg,
        backing_sink=backing,
        tenant_id="t1",
    )
    await sink.apply_snapshot(
        ConfigSnapshot(
            app_id=IP_CONFIG_APP_ID,
            tenant_id="t1",
            version=1,
            txid=1,
            entities=(),
            checksum=compute_snapshot_checksum(()),
        )
    )
    policy_payload: JsonDict = {
        "id": "ip_cpol_2",
        "tenant_id": "t1",
        "connection_id": "ip_conn_2",
        "is_enabled": True,
        "max_concurrency": 3,
    }
    delta = ConfigDeltaEvent(
        event_id="evt_delta_2",
        app_id=IP_CONFIG_APP_ID,
        tenant_id="t1",
        version=2,
        txid=2,
        action=ConfigChangeAction.UPSERT,
        entity_type=IpConfigEntityType.CONNECTION_POLICY.value,
        entity_id="ip_cpol_2",
        payload=policy_payload,
        checksum=compute_payload_checksum(policy_payload),
    )
    await sink.apply_delta(delta)
    policy = runtime_reg.get_connection_policy(tenant_id="t1", connection_id="ip_conn_2")
    assert policy is not None
    assert policy.max_concurrency == 3


@pytest.mark.asyncio
async def test_notification_sender_adapter_emits_stage1_notification_triggered() -> None:
    outbox = _RecordingNotificationOutbox()
    scope = HandlerExecutionScope(
        tenant_id="t1",
        run_id="wf_run_99",
        step_run_id="wf_step_1",
        handler_id="erp.notify_order",
        trace_id="tr_99",
        correlation_id="corr_99",
    )
    sender = _NotificationSenderAdapter(scope=scope, notification_outbox=outbox)

    await sender.emit(event_type="erp.order.created", payload={"order_id": "ord_1"})
    await sender.emit(event_type="erp.order.created", payload={"order_id": "ord_2"})

    assert len(outbox.envelopes) == 2
    first, second = outbox.envelopes
    assert first.event_type == NotificationEventType.NOTIFICATION_TRIGGERED.value
    assert first.payload["notification_type"] == "erp.order.created"
    assert first.payload["notification_data"] == {"order_id": "ord_1"}
    assert first.idempotency_key == "wf_run_99:erp.order.created:1"
    assert second.idempotency_key == "wf_run_99:erp.order.created:2"
    assert first.trace_id == "tr_99"
    assert first.correlation_id == "corr_99"


@pytest.mark.asyncio
async def test_ip_handler_registry_maps_value_error_to_validation_rejected() -> None:
    orch_reg = InMemoryHandlerRegistry()
    loop = asyncio.get_running_loop()

    def _ports(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
        _ = (scope, payload)
        return HandlerPorts(
            http=SyncHttpClientBridge(_StubAsyncHttp(), loop),
            gem=SyncGemClientBridge(_StubAsyncGem(_FakeGemRepo(), "t1", "c1"), loop),
            sftp=_UnusedSftp(),
            kafka=_UnusedKafka(),
            blobs=_UnusedStorage(),
            jobs=_UnusedSpawner(),
            replicas=_UnusedReplica(),
            notify=_UnusedNotify(),
        )

    ip_reg = IpHandlerRegistry(registry=orch_reg, ports_factory=_ports)
    assert ip_reg.register(
        "domain.bad_input",
        lambda _d, _p: (_ for _ in ()).throw(ValueError("missing required field")),
        name="Bad Input",
    ).is_ok
    scope = HandlerExecutionScope(
        tenant_id="t1", run_id="r1", step_run_id="s1", handler_id="domain.bad_input", trace_id="tr1"
    )
    raw = orch_reg.get("domain.bad_input").unwrap().fn({}, scope)
    out = await raw if inspect.isawaitable(raw) else raw
    assert isinstance(out, HandlerTerminalFailure)
    assert out.error_code == StepFailureCode.VALIDATION_REJECTED


@pytest.mark.asyncio
async def test_ip_handler_registry_redacts_secret_keys_from_success_metadata() -> None:
    orch_reg = InMemoryHandlerRegistry()
    loop = asyncio.get_running_loop()

    def _ports(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
        _ = (scope, payload)
        return HandlerPorts(
            http=SyncHttpClientBridge(_StubAsyncHttp(), loop),
            gem=SyncGemClientBridge(_StubAsyncGem(_FakeGemRepo(), "t1", "c1"), loop),
            sftp=_UnusedSftp(),
            kafka=_UnusedKafka(),
            blobs=_UnusedStorage(),
            jobs=_UnusedSpawner(),
            replicas=_UnusedReplica(),
            notify=_UnusedNotify(),
        )

    ip_reg = IpHandlerRegistry(registry=orch_reg, ports_factory=_ports)
    assert ip_reg.register(
        "domain.meta_ok",
        lambda _d, _p: DeliveryResult(
            external_id="ext_1",
            status_code=200,
            metadata={
                "custom_metric": 42,
                "access_token": "tok_secret_123",
                "client_secret": "sec_456",
                "order_ref": "ORD-99",
            },
        ),
        name="Meta Ok",
    ).is_ok
    scope = HandlerExecutionScope(
        tenant_id="t1", run_id="r1", step_run_id="s1", handler_id="domain.meta_ok", trace_id="tr1"
    )
    raw = orch_reg.get("domain.meta_ok").unwrap().fn({}, scope)
    out = await raw if inspect.isawaitable(raw) else raw
    assert isinstance(out, HandlerCompleted)
    metadata = out.output["metadata"]
    assert isinstance(metadata, dict)
    assert metadata["custom_metric"] == 42
    assert metadata["order_ref"] == "ORD-99"
    assert "access_token" not in metadata
    assert "client_secret" not in metadata


def test_resolve_gem_source_connection_id_extracts_payload_fallback() -> None:
    assert resolve_gem_source_connection_id(
        "ip_conn_explicit", {"source_connection_id": "other"}
    ) == ("ip_conn_explicit")
    assert resolve_gem_source_connection_id(
        "", {"source_connection_id": "ip_conn_from_payload"}
    ) == ("ip_conn_from_payload")
    assert resolve_gem_source_connection_id("", {"connection_id": "ip_conn_legacy"}) == (
        "ip_conn_legacy"
    )
    assert resolve_gem_source_connection_id("", {}) == ""


@pytest.mark.asyncio
async def test_gem_auto_link_promotes_unmatched_l3_source_row_preserving_canonical_id() -> None:
    gem_repo = _FakeGemRepo()
    wf_uow = InMemoryWorkflowUnitOfWork()
    l3_source_gem = GlobalEntityMap.create(
        tenant_id="t1",
        trace_id="trc_l3",
        entity_domain="canonical.record",
        canonical_id="ip_norm_stable_77",
        source_connection_id="ip_conn_src",
        source_entity_id="SRC-77",
        natural_key="NK-77",
    )
    await gem_repo.save(l3_source_gem)

    @asynccontextmanager
    async def _tx_scope() -> AsyncIterator[GemWorkflowTransactionScope]:
        yield _InMemoryGemTxScope(wf_uow, gem_repo)

    coordinator = GemDependencyCoordinator(
        tx_scope_factory=_tx_scope,
        match_resolver=ResolveMatchConditionsUseCase(
            uow_factory=lambda: wf_uow,
            definition_registry=InMemoryWorkflowDefinitionRegistry(),
            step_scheduler=WorkflowStepSchedulerService(),
        ),
        entity_map_repo_from_uow=lambda _uow: gem_repo,
    )
    scope = HandlerExecutionScope(
        tenant_id="t1",
        run_id="wf_run_1",
        step_run_id="wf_step_1",
        handler_id="ip.deliver_mapped_record",
        trace_id="trc_l5",
        resource_scope_id="ip_conn_dest",
        tags=(HandlerTag.GEM_LINK.value,),
    )

    res = await coordinator.on_completed_in_uow(
        uow=wf_uow,
        scope=scope,
        completed=HandlerCompleted(output={}, external_id="DEST-77"),
        input_payload={
            "canonical_type": "canonical.record",
            "source_connection_id": "ip_conn_src",
            "source_id": "SRC-77",
        },
        now=datetime.now(UTC),
    )

    assert res.is_ok
    assert len(gem_repo.entries) == 1
    promoted = next(iter(gem_repo.entries.values()))
    assert promoted.id == l3_source_gem.id
    assert promoted.canonical_id == "ip_norm_stable_77"
    assert promoted.natural_key == "NK-77"
    assert promoted.dest_connection_id == "ip_conn_dest"
    assert promoted.dest_entity_id == "DEST-77"
