from collections.abc import Mapping
from datetime import datetime

import structlog
from edi.application.responses import (
    AckReceiptDTO,
    ApiGatewayDTO,
    EdiJsonDTO,
    EdiMessageDTO,
    TraceEventDTO,
    TraceProcessingMetricsDTO,
)
from edi.application.use_cases.replay.bulk_replay_stage_use_case import (
    BulkReplayStageCommand,
    BulkReplayStageUseCase,
)
from edi.application.use_cases.replay.modify_and_replay_use_case import (
    ModifyAndReplayCommand,
    ModifyAndReplayUseCase,
)
from edi.application.use_cases.replay.replay_stage_use_case import (
    ReplayStageCommand,
    ReplayStageUseCase,
)
from edi.application.use_cases.replay.stage_replay_processor import (
    EdiStageReplayProcessorPort,
)
from edi.application.use_cases.trace.get_edi_trace_lineage_use_case import (
    EdiTraceLineageAttemptDTO,
    GetEdiTraceLineageQuery,
    GetEdiTraceLineageUseCase,
)
from edi.application.use_cases.trace.get_edi_trace_use_case import (
    GetEdiTraceQuery,
    GetEdiTraceUseCase,
)
from edi.application.use_cases.trace.list_transactions_use_case import (
    ListTransactionsQuery,
    ListTransactionsUseCase,
    TransactionSummaryDTO,
)
from edi.domain.enums import EDI_CONFIG_APP_ID
from edi.domain.transaction.enums import ReplayCheckpoint
from edi.domain.transaction.summary import (
    SortOrder,
    TransactionOverallStatus,
    TransactionSortField,
    TransactionStageState,
)
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort
from fastapi import APIRouter, Depends, Header, Query
from identity.domain.authorization import Capability
from identity.domain.identity_context import IdentityContext
from pydantic import BaseModel, Field
from strace.domain import TraceBulkReplayResultDTO, TraceReplayResultDTO

from unified_api.adapters.inbound.http.dependencies.edi.auth import (
    get_current_tenant_id,
    get_identity_context,
)
from unified_api.adapters.inbound.http.dependencies.edi.database import get_data_plane_uow
from unified_api.adapters.inbound.http.dependencies.edi.services import (
    get_edi_stage_replay_processors,
)
from unified_api.adapters.inbound.http.edi.error_mapper import raise_http_for_edi_error
from unified_api.adapters.inbound.http.guards.require_capability_guard import RequireCapability

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/api/v1/tenants/{tenant_id}/edi/transactions", tags=["Transactions"])

_REQUIRE_TRANSACTIONS_READ = Depends(
    RequireCapability(Capability.EDI_TRANSACTIONS_READ, app_slug=EDI_CONFIG_APP_ID)
)
_REQUIRE_TRANSACTIONS_WRITE = Depends(
    RequireCapability(Capability.EDI_TRANSACTIONS_WRITE, app_slug=EDI_CONFIG_APP_ID)
)


def _resolve_actor(identity: IdentityContext) -> str:
    raw_email = identity.claims.get("email")
    if isinstance(raw_email, str) and raw_email.strip():
        return raw_email.strip()
    return identity.subject


class TransactionListResponse(BaseModel):
    items: list[TransactionSummaryDTO]
    total_count: int
    limit: int
    offset: int


class EdiTraceResponse(BaseModel):
    # edi_message is Optional: outbound replay commits EdiJson as the root record;
    # EdiMessage is created asynchronously by the transform worker.
    edi_message: EdiMessageDTO | None = None
    edi_json: list[EdiJsonDTO]
    api_gateway: list[ApiGatewayDTO]
    trace_events: list[TraceEventDTO] = Field(default_factory=list)
    ack_receipts: list[AckReceiptDTO] = Field(default_factory=list)
    trading_partner_id: str | None = None
    trading_partner_name: str | None = None
    overall_status: str = TransactionOverallStatus.IN_PROGRESS.value
    ingest_status: str = TransactionStageState.PENDING.value
    transform_status: str = TransactionStageState.PENDING.value
    delivery_status: str = TransactionStageState.PENDING.value
    failed_stage: str | None = None
    error_code: str | None = None
    status_message: str | None = None
    processing_time_ms: int | None = None
    stage_timings: TraceProcessingMetricsDTO | None = None


class BulkReplayRequest(BaseModel):
    trace_ids: list[str] = Field(..., min_length=1, max_length=100)
    checkpoint: ReplayCheckpoint


class ReplayRequest(BaseModel):
    checkpoint: ReplayCheckpoint


class ReplayResponse(BaseModel):
    status: str = "accepted"
    original_trace_id: str
    parent_trace_id: str
    new_trace_id: str
    stage: str
    replay_count: int
    correlation_id: str | None = None


class BulkReplayFailureItemResponse(BaseModel):
    trace_id: str
    error_code: str
    message: str


class BulkReplayResponse(BaseModel):
    status: str = "accepted"
    stage: str
    replayed_count: int
    succeeded_trace_ids: list[str] = Field(default_factory=list)
    new_trace_ids: list[str] = Field(default_factory=list)
    failed_items: list[BulkReplayFailureItemResponse] = Field(default_factory=list)


class ModifyAndReplayRequest(BaseModel):
    modified_payload: str


def _map_replay_outcome_to_http(outcome: TraceReplayResultDTO) -> ReplayResponse:
    return ReplayResponse(
        status="accepted",
        original_trace_id=outcome.original_trace_id,
        parent_trace_id=outcome.parent_trace_id,
        new_trace_id=outcome.new_trace_id,
        stage=outcome.stage,
        replay_count=outcome.replay_count,
        correlation_id=outcome.correlation_id,
    )


def _map_bulk_replay_outcome_to_http(outcome: TraceBulkReplayResultDTO) -> BulkReplayResponse:
    return BulkReplayResponse(
        status="accepted",
        stage=outcome.stage,
        replayed_count=outcome.replayed_count,
        succeeded_trace_ids=list(outcome.succeeded_trace_ids),
        new_trace_ids=list(outcome.new_trace_ids),
        failed_items=[
            BulkReplayFailureItemResponse(
                trace_id=item.trace_id,
                error_code=item.error_code,
                message=item.message,
            )
            for item in outcome.failed_items
        ],
    )


@router.get("", response_model=TransactionListResponse, dependencies=[_REQUIRE_TRANSACTIONS_READ])
async def list_transactions(
    tenant_id: str = Depends(get_current_tenant_id),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
    direction: list[str] | None = Query(None, description="Filter by INBOUND and/or OUTBOUND"),
    status: list[TransactionOverallStatus] | None = Query(
        None, description="Filter by DELIVERED, COMPLETED, FAILED, IN_PROGRESS"
    ),
    trading_partner_id: list[str] | None = Query(
        None, description="Filter by Trading Partner ID(s)"
    ),
    partner_account_id: list[str] | None = Query(
        None, description="Filter by Partner Account ID(s) or account code(s)"
    ),
    transaction_type: list[str] | None = Query(
        None, description="Filter by EDI document type (e.g. 204, 850)"
    ),
    connection_type: list[str] | None = Query(
        None, description="Filter by transport connection type (AS2, SFTP)"
    ),
    search: str | None = Query(
        None,
        description="Search across trace ID, business reference, partner, account, ISA IDs, control #, or error",
    ),
    created_after: datetime | None = Query(None, description="ISO-8601 lower bound timestamp"),
    created_before: datetime | None = Query(None, description="ISO-8601 upper bound timestamp"),
    sort_by: TransactionSortField = Query(TransactionSortField.CREATED_AT),
    sort_order: SortOrder = Query(SortOrder.DESC),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> TransactionListResponse:
    """Unified interchange-level EDI transactions feed with server-side filtering, sorting, and pagination."""
    async with uow:
        page = await ListTransactionsUseCase(uow).execute(
            ListTransactionsQuery(
                tenant_id=tenant_id,
                directions=tuple(direction or ()),
                statuses=tuple(status or ()),
                trading_partner_ids=tuple(trading_partner_id or ()),
                partner_account_ids=tuple(partner_account_id or ()),
                transaction_types=tuple(transaction_type or ()),
                connection_types=tuple(connection_type or ()),
                search=search,
                created_after=created_after,
                created_before=created_before,
                sort_by=sort_by,
                sort_order=sort_order,
                limit=limit,
                offset=offset,
            )
        )
        return TransactionListResponse(
            items=list(page.items),
            total_count=page.total_count,
            limit=page.limit,
            offset=page.offset,
        )


@router.post(
    "/{trace_id}/modify-and-replay",
    status_code=202,
    response_model=ReplayResponse,
    dependencies=[_REQUIRE_TRANSACTIONS_WRITE],
)
async def modify_and_replay_transaction(
    trace_id: str,
    request: ModifyAndReplayRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    identity: IdentityContext = Depends(get_identity_context),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
) -> ReplayResponse:
    actor = _resolve_actor(identity)
    log = logger.bind(tenant_id=tenant_id, trace_id=trace_id, actor=actor)
    log.info("modify_and_replay_transaction.received")
    async with uow:
        use_case = ModifyAndReplayUseCase(uow)
        replay_res = await use_case.execute(
            ModifyAndReplayCommand(
                tenant_id=tenant_id,
                original_trace_id=trace_id,
                modified_payload=request.modified_payload,
                actor=actor,
            )
        )
        if replay_res.is_err:
            err = replay_res.unwrap_err()
            log.error(
                "modify_and_replay_transaction.failed",
                error_code=err.code,
                reason=err.message,
            )
            raise_http_for_edi_error(err)
        outcome = replay_res.unwrap()
    log.info("modify_and_replay_transaction.accepted", new_trace_id=outcome.new_trace_id)
    return _map_replay_outcome_to_http(outcome)


@router.get(
    "/{trace_id}",
    response_model=EdiTraceResponse,
    dependencies=[_REQUIRE_TRANSACTIONS_READ],
)
async def get_edi_trace(
    trace_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
) -> EdiTraceResponse:
    """Get the full deep-dive trace lifecycle spanning EdiMessage, EdiJson, ApiGateway, and TraceEvents."""
    log = logger.bind(tenant_id=tenant_id, trace_id=trace_id)
    log.info("get_edi_trace.received")

    async with uow:
        trace_res = await GetEdiTraceUseCase(uow, routing_uow=uow).execute(
            GetEdiTraceQuery(tenant_id=tenant_id, trace_id=trace_id)
        )
        if trace_res.is_err:
            err = trace_res.unwrap_err()
            log.error("get_edi_trace.not_found", error_code=err.code, reason=err.message)
            raise_http_for_edi_error(err)
        result = trace_res.unwrap()

    log.info(
        "get_edi_trace.use_case_result",
        has_edi_message=result.edi_message is not None,
        edi_json_count=len(result.edi_jsons),
        api_gateway_count=len(result.api_gateways),
        trace_event_count=len(result.trace_events),
    )

    return EdiTraceResponse(
        edi_message=result.edi_message,
        edi_json=list(result.edi_jsons),
        api_gateway=list(result.api_gateways),
        trace_events=list(result.trace_events),
        ack_receipts=list(result.ack_receipts),
        trading_partner_id=result.trading_partner_id,
        trading_partner_name=result.trading_partner_name,
        overall_status=result.overall_status,
        ingest_status=result.ingest_status,
        transform_status=result.transform_status,
        delivery_status=result.delivery_status,
        failed_stage=result.failed_stage,
        error_code=result.error_code,
        status_message=result.status_message,
        processing_time_ms=result.processing_time_ms,
        stage_timings=result.stage_timings,
    )


@router.get(
    "/{trace_id}/lineage",
    response_model=list[EdiTraceLineageAttemptDTO],
    dependencies=[_REQUIRE_TRANSACTIONS_READ],
)
async def get_edi_trace_lineage(
    trace_id: str,
    tenant_id: str = Depends(get_current_tenant_id),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
) -> list[EdiTraceLineageAttemptDTO]:
    """Returns enriched replay attempt lineage and per-attempt diagnostics for a trace."""
    log = logger.bind(tenant_id=tenant_id, trace_id=trace_id)
    log.info("get_edi_trace_lineage.received")
    async with uow:
        lineage = await GetEdiTraceLineageUseCase(uow).execute(
            GetEdiTraceLineageQuery(tenant_id=tenant_id, trace_id=trace_id)
        )
        return list(lineage)


@router.post(
    "/{trace_id}/replay",
    status_code=202,
    response_model=ReplayResponse,
    dependencies=[_REQUIRE_TRANSACTIONS_WRITE],
)
async def replay_transaction(
    trace_id: str,
    request: ReplayRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    identity: IdentityContext = Depends(get_identity_context),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
    stage_processors: Mapping[ReplayCheckpoint, EdiStageReplayProcessorPort] = Depends(
        get_edi_stage_replay_processors
    ),
) -> ReplayResponse:
    actor = _resolve_actor(identity)
    log = logger.bind(
        tenant_id=tenant_id, trace_id=trace_id, checkpoint=request.checkpoint, actor=actor
    )
    log.info("replay_transaction.received")
    async with uow:
        replay_res = await ReplayStageUseCase(uow, stage_processors).execute(
            ReplayStageCommand(
                tenant_id=tenant_id,
                trace_id=trace_id,
                checkpoint=request.checkpoint,
                actor=actor,
            )
        )
        if replay_res.is_err:
            err = replay_res.unwrap_err()
            log.error("replay_transaction.failed", error_code=err.code, reason=err.message)
            raise_http_for_edi_error(err)
        outcome = replay_res.unwrap()
    log.info("replay_transaction.accepted", replay_trace_id=outcome.new_trace_id)
    return _map_replay_outcome_to_http(outcome)


@router.post(
    "/bulk-replay",
    status_code=202,
    response_model=BulkReplayResponse,
    dependencies=[_REQUIRE_TRANSACTIONS_WRITE],
)
async def bulk_replay(
    request: BulkReplayRequest,
    tenant_id: str = Depends(get_current_tenant_id),
    identity: IdentityContext = Depends(get_identity_context),
    uow: DataPlaneUnitOfWorkPort = Depends(get_data_plane_uow),
    stage_processors: Mapping[ReplayCheckpoint, EdiStageReplayProcessorPort] = Depends(
        get_edi_stage_replay_processors
    ),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
) -> BulkReplayResponse:
    actor = _resolve_actor(identity)
    log = logger.bind(
        tenant_id=tenant_id,
        checkpoint=request.checkpoint,
        count=len(request.trace_ids),
        actor=actor,
    )
    log.info("bulk_replay_transaction.received")
    async with uow:
        bulk_res = await BulkReplayStageUseCase(uow, stage_processors).execute(
            BulkReplayStageCommand(
                tenant_id=tenant_id,
                trace_ids=tuple(request.trace_ids),
                checkpoint=request.checkpoint,
                actor=actor,
                command_key=idempotency_key,
            )
        )
        if bulk_res.is_err:
            err = bulk_res.unwrap_err()
            log.error("bulk_replay_transaction.failed", error_code=err.code, reason=err.message)
            raise_http_for_edi_error(err)
        outcome = bulk_res.unwrap()

    log.info("bulk_replay_transaction.accepted", processed_count=outcome.replayed_count)
    return _map_bulk_replay_outcome_to_http(outcome)
