"""SQLAlchemy Data-Plane CQRS read repository for unified EDI transactions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import cast

from seedwork.domain.types import JsonDict
from sqlalchemy import (
    CTE,
    BigInteger,
    Boolean,
    ColumnElement,
    DateTime,
    Interval,
    String,
    and_,
    case,
    exists,
    func,
    literal,
    or_,
    select,
    union,
    union_all,
)
from sqlalchemy import (
    cast as sa_cast,
)
from sqlalchemy.engine import RowMapping

from database.types import TenantSession
from edi.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from edi.adapters.outbound.database.models.data_plane import (
    ApiGateway as OrmApiGateway,
)
from edi.adapters.outbound.database.models.data_plane import (
    BusinessJson as OrmBusinessJson,
)
from edi.adapters.outbound.database.models.data_plane import (
    EdiJson as OrmEdiJson,
)
from edi.adapters.outbound.database.models.data_plane import (
    EdiMessage as OrmEdiMessage,
)
from edi.adapters.outbound.database.models.data_plane import (
    PartnerAccount as OrmPartnerAccount,
)
from edi.adapters.outbound.database.models.data_plane import (
    TraceEvent as OrmTraceEvent,
)
from edi.adapters.outbound.database.models.data_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.domain.enums import EdiTraceEventType
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.dashboard import (
    UNKNOWN_TRANSACTION_TYPE,
    DashboardBucketGranularity,
    DashboardKpis,
    DocumentTypeBreakdownItem,
    StageFailureBreakdown,
    TransactionDashboardCriteria,
    TransactionDashboardSummary,
    VolumeSeriesBucket,
    compute_success_rate_pct,
    fold_bucket_document_types,
    get_bucket_step,
)
from edi.domain.transaction.enums import MessageStatus
from edi.domain.transaction.summary import (
    DELIVERED_STATUSES,
    FAILED_STATUSES,
    INGEST_FAILURE_ERROR_CODES,
    SUCCEEDED_OVERALL_STATUSES,
    TRANSFORMED_OR_LATER_STATUSES,
    SortOrder,
    TransactionListCriteria,
    TransactionOverallStatus,
    TransactionPage,
    TransactionSortField,
    TransactionStageName,
    TransactionStageState,
    TransactionSummary,
    derive_transaction_pipeline_state,
    extract_business_reference,
)
from edi.ports.outbound.transaction_query_repository import TransactionQueryRepositoryPort

_FEED_KIND_ATTENTION = "attention"
_FEED_KIND_RECENT = "recent"
_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=UTC)
_SUCCEEDED_STATUS_VALUES: tuple[str, ...] = tuple(
    status.value for status in SUCCEEDED_OVERALL_STATUSES
)


@dataclass
class _BucketAccumulator:
    total: int = 0
    inbound: int = 0
    outbound: int = 0
    delivered: int = 0
    failed: int = 0
    in_progress: int = 0
    doc_type_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class _DocTypeAccumulator:
    total_count: int = 0
    inbound_count: int = 0
    outbound_count: int = 0
    delivered_count: int = 0
    failed_count: int = 0
    in_progress_count: int = 0


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalize_utc_bucket(value: object) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, kw_only=True)
class _SqlPipelineColumns:
    """Canonical SQLAlchemy stage-state expressions mirroring domain pipeline derivation."""

    ingest_status: ColumnElement[str]
    transform_status: ColumnElement[str]
    delivery_status: ColumnElement[str]
    failed_stage: ColumnElement[str | None]
    overall_status: ColumnElement[str]


def _derive_sql_pipeline_columns(
    *,
    resolved_direction: ColumnElement[str],
    msg_status_upper: ColumnElement[str],
    json_status_upper: ColumnElement[str],
    gw_status_upper: ColumnElement[str],
    msg_error_code_upper: ColumnElement[str],
) -> _SqlPipelineColumns:
    """Mirror _derive_inbound_stages / _derive_outbound_stages in domain/transaction/summary.py."""
    is_outbound = resolved_direction == EdiDirection.OUTBOUND.value

    msg_norm = func.coalesce(msg_status_upper, literal(""))
    json_norm = func.coalesce(json_status_upper, literal(""))
    gw_norm = func.coalesce(gw_status_upper, literal(""))
    err_norm = func.coalesce(msg_error_code_upper, literal(""))

    ingest_failed = and_(
        ~is_outbound,
        json_status_upper.is_(None),
        msg_norm.in_(FAILED_STATUSES),
        err_norm.in_(INGEST_FAILURE_ERROR_CODES),
    )

    ingest_status = case(
        (ingest_failed, literal(TransactionStageState.FAILED.value)),
        (
            or_(msg_status_upper.is_not(None), json_status_upper.is_not(None)),
            literal(TransactionStageState.COMPLETED.value),
        ),
        else_=literal(TransactionStageState.PENDING.value),
    )

    outbound_transform_failed = and_(
        is_outbound,
        msg_status_upper.is_(None),
        json_norm.in_(FAILED_STATUSES),
    )
    inbound_transform_failed = and_(
        ~is_outbound,
        ~ingest_failed,
        json_status_upper.is_(None),
        msg_norm.in_(FAILED_STATUSES),
    )
    transform_failed = or_(outbound_transform_failed, inbound_transform_failed)

    transform_completed = or_(
        and_(
            is_outbound,
            or_(
                msg_status_upper.is_not(None),
                json_norm.in_(TRANSFORMED_OR_LATER_STATUSES),
            ),
        ),
        and_(~is_outbound, json_status_upper.is_not(None)),
    )

    transform_status = case(
        (ingest_failed, literal(TransactionStageState.SKIPPED.value)),
        (transform_completed, literal(TransactionStageState.COMPLETED.value)),
        (transform_failed, literal(TransactionStageState.FAILED.value)),
        else_=literal(TransactionStageState.PENDING.value),
    )

    delivery_failed = and_(
        ~ingest_failed,
        ~transform_failed,
        or_(
            and_(is_outbound, msg_norm.in_(FAILED_STATUSES)),
            and_(
                ~is_outbound,
                or_(
                    gw_norm.in_(FAILED_STATUSES),
                    json_norm.in_(FAILED_STATUSES),
                ),
            ),
        ),
    )

    delivery_completed = and_(
        ~ingest_failed,
        ~transform_failed,
        ~delivery_failed,
        or_(
            and_(is_outbound, msg_norm.in_(DELIVERED_STATUSES)),
            and_(
                ~is_outbound,
                or_(
                    gw_norm.in_(DELIVERED_STATUSES),
                    json_norm.in_(DELIVERED_STATUSES),
                ),
            ),
        ),
    )

    delivery_status = case(
        (or_(ingest_failed, transform_failed), literal(TransactionStageState.SKIPPED.value)),
        (delivery_failed, literal(TransactionStageState.FAILED.value)),
        (delivery_completed, literal(TransactionStageState.COMPLETED.value)),
        else_=literal(TransactionStageState.PENDING.value),
    )

    failed_stage = case(
        (ingest_failed, literal(TransactionStageName.INGEST.value)),
        (transform_failed, literal(TransactionStageName.TRANSFORM.value)),
        (delivery_failed, literal(TransactionStageName.DELIVERY.value)),
        else_=literal(None),
    )

    completed_without_delivery = and_(
        ~ingest_failed,
        ~transform_failed,
        ~delivery_failed,
        ~is_outbound,
        json_norm == literal(MessageStatus.SUCCESS.value),
        ~gw_norm.in_(DELIVERED_STATUSES),
    )

    overall_status = case(
        (
            or_(ingest_failed, transform_failed, delivery_failed),
            literal(TransactionOverallStatus.FAILED.value),
        ),
        (completed_without_delivery, literal(TransactionOverallStatus.COMPLETED.value)),
        (delivery_completed, literal(TransactionOverallStatus.DELIVERED.value)),
        else_=literal(TransactionOverallStatus.IN_PROGRESS.value),
    )

    return _SqlPipelineColumns(
        ingest_status=ingest_status,
        transform_status=transform_status,
        delivery_status=delivery_status,
        failed_stage=failed_stage,
        overall_status=overall_status,
    )


def _effective_stage_json_status(
    agg_cte: CTE,
    first_cte: CTE,
) -> ColumnElement[str | None]:
    return case(
        (agg_cte.c.trace_id.is_(None), literal(None)),
        (
            sa_cast(agg_cte.c.any_failed, Boolean).is_(True),
            literal(MessageStatus.FAILED.value),
        ),
        (
            sa_cast(agg_cte.c.all_success, Boolean).is_(True),
            literal(MessageStatus.SUCCESS.value),
        ),
        (
            sa_cast(agg_cte.c.all_delivered, Boolean).is_(True),
            literal(MessageStatus.DELIVERED.value),
        ),
        else_=first_cte.c.status,
    )


class SqlAlchemyTransactionQueryRepository(
    TenantSqlAlchemyRepository, TransactionQueryRepositoryPort
):
    """Unified interchange-level CQRS projection over edi_messages, edi_json, and api_gateway."""

    def __init__(self, session: TenantSession) -> None:
        super().__init__(session)

    @staticmethod
    def _build_transaction_metrics_cte(tenant_id: str) -> CTE:
        """Lean projection for KPI, time-series, and document-type aggregations (zero partner/error joins)."""
        msg_cte = (
            select(
                OrmEdiMessage.trace_id.label("trace_id"),
                OrmEdiMessage.direction.label("direction"),
                OrmEdiMessage.status.label("status"),
                OrmEdiMessage.error_code.label("error_code"),
                OrmEdiMessage.transaction_type.label("transaction_type"),
                OrmEdiMessage.replay_count.label("replay_count"),
                OrmEdiMessage.created_at.label("created_at"),
            )
            .distinct(OrmEdiMessage.trace_id)
            .where(OrmEdiMessage.tenant_id == tenant_id)
            .order_by(OrmEdiMessage.trace_id, OrmEdiMessage.created_at.desc())
            .cte("metrics_msg_latest")
        )

        json_agg_cte = (
            select(
                OrmEdiJson.trace_id.label("trace_id"),
                func.bool_or(OrmEdiJson.status.in_(FAILED_STATUSES)).label("any_failed"),
                func.bool_and(OrmEdiJson.status.in_(DELIVERED_STATUSES)).label("all_delivered"),
                func.bool_and(func.upper(OrmEdiJson.status) == MessageStatus.SUCCESS.value).label(
                    "all_success"
                ),
                func.max(OrmEdiJson.replay_count).label("max_replay_count"),
                func.min(OrmEdiJson.created_at).label("first_created_at"),
            )
            .where(OrmEdiJson.tenant_id == tenant_id)
            .group_by(OrmEdiJson.trace_id)
            .cte("metrics_json_agg")
        )

        json_first_cte = (
            select(
                OrmEdiJson.trace_id.label("trace_id"),
                OrmEdiJson.direction.label("direction"),
                OrmEdiJson.status.label("status"),
                OrmEdiJson.transaction_type.label("transaction_type"),
            )
            .distinct(OrmEdiJson.trace_id)
            .where(OrmEdiJson.tenant_id == tenant_id)
            .order_by(OrmEdiJson.trace_id, OrmEdiJson.doc_index.asc(), OrmEdiJson.created_at.asc())
            .cte("metrics_json_first")
        )

        business_agg_cte = (
            select(
                OrmBusinessJson.trace_id.label("trace_id"),
                func.bool_or(OrmBusinessJson.status.in_(FAILED_STATUSES)).label("any_failed"),
                func.bool_and(OrmBusinessJson.status.in_(DELIVERED_STATUSES)).label(
                    "all_delivered"
                ),
                func.bool_and(
                    func.upper(OrmBusinessJson.status) == MessageStatus.SUCCESS.value
                ).label("all_success"),
                func.max(OrmBusinessJson.replay_count).label("max_replay_count"),
                func.min(OrmBusinessJson.created_at).label("first_created_at"),
            )
            .where(OrmBusinessJson.tenant_id == tenant_id)
            .group_by(OrmBusinessJson.trace_id)
            .cte("metrics_business_agg")
        )

        business_first_cte = (
            select(
                OrmBusinessJson.trace_id.label("trace_id"),
                OrmBusinessJson.direction.label("direction"),
                OrmBusinessJson.status.label("status"),
                OrmBusinessJson.transaction_type.label("transaction_type"),
            )
            .distinct(OrmBusinessJson.trace_id)
            .where(OrmBusinessJson.tenant_id == tenant_id)
            .order_by(
                OrmBusinessJson.trace_id,
                OrmBusinessJson.doc_index.asc(),
                OrmBusinessJson.created_at.asc(),
            )
            .cte("metrics_business_first")
        )

        gw_agg_cte = (
            select(
                OrmApiGateway.trace_id.label("trace_id"),
                func.min(OrmApiGateway.created_at).label("first_created_at"),
            )
            .where(OrmApiGateway.tenant_id == tenant_id)
            .group_by(OrmApiGateway.trace_id)
            .cte("metrics_gw_agg")
        )

        gw_latest_cte = (
            select(
                OrmApiGateway.trace_id.label("trace_id"),
                OrmApiGateway.direction.label("direction"),
                OrmApiGateway.status.label("status"),
                OrmApiGateway.transaction_type.label("transaction_type"),
                OrmApiGateway.replay_count.label("replay_count"),
            )
            .distinct(OrmApiGateway.trace_id)
            .where(OrmApiGateway.tenant_id == tenant_id)
            .order_by(OrmApiGateway.trace_id, OrmApiGateway.created_at.desc())
            .cte("metrics_gw_latest")
        )

        trace_keys_cte = union(
            select(msg_cte.c.trace_id.label("trace_id")),
            select(json_agg_cte.c.trace_id.label("trace_id")),
            select(business_agg_cte.c.trace_id.label("trace_id")),
            select(gw_agg_cte.c.trace_id.label("trace_id")),
        ).cte("metrics_trace_keys")

        resolved_direction = func.upper(
            func.coalesce(
                msg_cte.c.direction,
                json_first_cte.c.direction,
                business_first_cte.c.direction,
                gw_latest_cte.c.direction,
                literal(EdiDirection.INBOUND.value),
            )
        )
        effective_edi_json_status = _effective_stage_json_status(json_agg_cte, json_first_cte)
        effective_business_json_status = _effective_stage_json_status(
            business_agg_cte, business_first_cte
        )
        effective_json_status = case(
            (json_agg_cte.c.trace_id.is_not(None), effective_edi_json_status),
            (resolved_direction == EdiDirection.OUTBOUND.value, effective_business_json_status),
            else_=effective_edi_json_status,
        )
        pipeline = _derive_sql_pipeline_columns(
            resolved_direction=resolved_direction,
            msg_status_upper=func.upper(msg_cte.c.status),
            json_status_upper=func.upper(effective_json_status),
            gw_status_upper=func.upper(gw_latest_cte.c.status),
            msg_error_code_upper=func.upper(msg_cte.c.error_code),
        )
        resolved_txn_type = func.coalesce(
            json_first_cte.c.transaction_type,
            business_first_cte.c.transaction_type,
            msg_cte.c.transaction_type,
            gw_latest_cte.c.transaction_type,
        )
        resolved_created_at = func.coalesce(
            func.least(
                msg_cte.c.created_at,
                json_agg_cte.c.first_created_at,
                business_agg_cte.c.first_created_at,
                gw_agg_cte.c.first_created_at,
            ),
            msg_cte.c.created_at,
            json_agg_cte.c.first_created_at,
            business_agg_cte.c.first_created_at,
            gw_agg_cte.c.first_created_at,
        )
        resolved_replay_count = func.greatest(
            func.coalesce(msg_cte.c.replay_count, 0),
            func.coalesce(json_agg_cte.c.max_replay_count, 0),
            func.coalesce(business_agg_cte.c.max_replay_count, 0),
            func.coalesce(gw_latest_cte.c.replay_count, 0),
        )

        return (
            select(
                trace_keys_cte.c.trace_id.label("trace_id"),
                resolved_direction.label("direction"),
                pipeline.overall_status.label("overall_status"),
                pipeline.failed_stage.label("failed_stage"),
                resolved_txn_type.label("transaction_type"),
                resolved_replay_count.label("replay_count"),
                resolved_created_at.label("created_at"),
            )
            .select_from(
                trace_keys_cte.outerjoin(msg_cte, trace_keys_cte.c.trace_id == msg_cte.c.trace_id)
                .outerjoin(json_agg_cte, trace_keys_cte.c.trace_id == json_agg_cte.c.trace_id)
                .outerjoin(json_first_cte, trace_keys_cte.c.trace_id == json_first_cte.c.trace_id)
                .outerjoin(
                    business_agg_cte, trace_keys_cte.c.trace_id == business_agg_cte.c.trace_id
                )
                .outerjoin(
                    business_first_cte,
                    trace_keys_cte.c.trace_id == business_first_cte.c.trace_id,
                )
                .outerjoin(gw_agg_cte, trace_keys_cte.c.trace_id == gw_agg_cte.c.trace_id)
                .outerjoin(gw_latest_cte, trace_keys_cte.c.trace_id == gw_latest_cte.c.trace_id)
            )
            .cte("transaction_metrics")
        )

    @staticmethod
    def _build_unified_transactions_cte(tenant_id: str) -> CTE:
        """Full interchange projection including partner, account, error, and business metadata."""
        msg_cte = (
            select(
                OrmEdiMessage.trace_id.label("trace_id"),
                OrmEdiMessage.direction.label("direction"),
                OrmEdiMessage.status.label("status"),
                OrmEdiMessage.transaction_type.label("transaction_type"),
                OrmEdiMessage.format_standard.label("format_standard"),
                OrmEdiMessage.trading_partner_id.label("trading_partner_id"),
                OrmEdiMessage.connection_type.label("connection_type"),
                OrmEdiMessage.sender_id.label("sender_id"),
                OrmEdiMessage.receiver_id.label("receiver_id"),
                OrmEdiMessage.interchange_control_no.label("interchange_control_no"),
                OrmEdiMessage.file_name.label("file_name"),
                OrmEdiMessage.error_code.label("error_code"),
                OrmEdiMessage.status_message.label("status_message"),
                OrmEdiMessage.replay_count.label("replay_count"),
                OrmEdiMessage.parent_trace_id.label("parent_trace_id"),
                OrmEdiMessage.original_trace_id.label("original_trace_id"),
                OrmEdiMessage.created_at.label("created_at"),
                OrmEdiMessage.updated_at.label("updated_at"),
            )
            .distinct(OrmEdiMessage.trace_id)
            .where(OrmEdiMessage.tenant_id == tenant_id)
            .order_by(OrmEdiMessage.trace_id, OrmEdiMessage.created_at.desc())
            .cte("edi_msg_latest")
        )

        json_agg_cte = (
            select(
                OrmEdiJson.trace_id.label("trace_id"),
                func.count(OrmEdiJson.id).label("document_count"),
                func.bool_or(OrmEdiJson.status.in_(FAILED_STATUSES)).label("any_failed"),
                func.bool_and(OrmEdiJson.status.in_(DELIVERED_STATUSES)).label("all_delivered"),
                func.bool_and(func.upper(OrmEdiJson.status) == MessageStatus.SUCCESS.value).label(
                    "all_success"
                ),
                func.max(OrmEdiJson.replay_count).label("max_replay_count"),
                func.min(OrmEdiJson.created_at).label("first_created_at"),
                func.max(OrmEdiJson.updated_at).label("last_updated_at"),
            )
            .where(OrmEdiJson.tenant_id == tenant_id)
            .group_by(OrmEdiJson.trace_id)
            .cte("edi_json_agg")
        )

        json_first_cte = (
            select(
                OrmEdiJson.trace_id.label("trace_id"),
                OrmEdiJson.direction.label("direction"),
                OrmEdiJson.status.label("status"),
                OrmEdiJson.transaction_type.label("transaction_type"),
                OrmEdiJson.standard.label("standard"),
                OrmEdiJson.trading_partner_id.label("trading_partner_id"),
                OrmEdiJson.partner_account_id.label("partner_account_id"),
                OrmEdiJson.account_id.label("account_id"),
                OrmEdiJson.account_name.label("account_name"),
                OrmEdiJson.business_metadata.label("business_metadata"),
                OrmEdiJson.error_code.label("error_code"),
                OrmEdiJson.status_message.label("status_message"),
                OrmEdiJson.parent_trace_id.label("parent_trace_id"),
                OrmEdiJson.original_trace_id.label("original_trace_id"),
            )
            .distinct(OrmEdiJson.trace_id)
            .where(OrmEdiJson.tenant_id == tenant_id)
            .order_by(OrmEdiJson.trace_id, OrmEdiJson.doc_index.asc(), OrmEdiJson.created_at.asc())
            .cte("edi_json_first")
        )

        json_err_cte = (
            select(
                OrmEdiJson.trace_id.label("trace_id"),
                OrmEdiJson.error_code.label("error_code"),
                OrmEdiJson.status_message.label("status_message"),
            )
            .distinct(OrmEdiJson.trace_id)
            .where(
                OrmEdiJson.tenant_id == tenant_id,
                OrmEdiJson.status.in_(FAILED_STATUSES),
            )
            .order_by(OrmEdiJson.trace_id, OrmEdiJson.updated_at.desc())
            .cte("edi_json_err")
        )

        business_agg_cte = (
            select(
                OrmBusinessJson.trace_id.label("trace_id"),
                func.count(OrmBusinessJson.id).label("document_count"),
                func.bool_or(OrmBusinessJson.status.in_(FAILED_STATUSES)).label("any_failed"),
                func.bool_and(OrmBusinessJson.status.in_(DELIVERED_STATUSES)).label(
                    "all_delivered"
                ),
                func.bool_and(
                    func.upper(OrmBusinessJson.status) == MessageStatus.SUCCESS.value
                ).label("all_success"),
                func.max(OrmBusinessJson.replay_count).label("max_replay_count"),
                func.min(OrmBusinessJson.created_at).label("first_created_at"),
                func.max(OrmBusinessJson.updated_at).label("last_updated_at"),
            )
            .where(OrmBusinessJson.tenant_id == tenant_id)
            .group_by(OrmBusinessJson.trace_id)
            .cte("business_json_agg")
        )

        business_first_cte = (
            select(
                OrmBusinessJson.trace_id.label("trace_id"),
                OrmBusinessJson.direction.label("direction"),
                OrmBusinessJson.status.label("status"),
                OrmBusinessJson.transaction_type.label("transaction_type"),
                OrmBusinessJson.standard.label("standard"),
                OrmBusinessJson.trading_partner_id.label("trading_partner_id"),
                OrmBusinessJson.partner_account_id.label("partner_account_id"),
                OrmBusinessJson.account_id.label("account_id"),
                OrmBusinessJson.account_name.label("account_name"),
                OrmBusinessJson.business_metadata.label("business_metadata"),
                OrmBusinessJson.error_code.label("error_code"),
                OrmBusinessJson.status_message.label("status_message"),
                OrmBusinessJson.parent_trace_id.label("parent_trace_id"),
                OrmBusinessJson.original_trace_id.label("original_trace_id"),
            )
            .distinct(OrmBusinessJson.trace_id)
            .where(OrmBusinessJson.tenant_id == tenant_id)
            .order_by(
                OrmBusinessJson.trace_id,
                OrmBusinessJson.doc_index.asc(),
                OrmBusinessJson.created_at.asc(),
            )
            .cte("business_json_first")
        )

        business_err_cte = (
            select(
                OrmBusinessJson.trace_id.label("trace_id"),
                OrmBusinessJson.error_code.label("error_code"),
                OrmBusinessJson.status_message.label("status_message"),
            )
            .distinct(OrmBusinessJson.trace_id)
            .where(
                OrmBusinessJson.tenant_id == tenant_id,
                OrmBusinessJson.status.in_(FAILED_STATUSES),
            )
            .order_by(OrmBusinessJson.trace_id, OrmBusinessJson.updated_at.desc())
            .cte("business_json_err")
        )

        gw_agg_cte = (
            select(
                OrmApiGateway.trace_id.label("trace_id"),
                func.min(OrmApiGateway.created_at).label("first_created_at"),
                func.max(OrmApiGateway.updated_at).label("last_updated_at"),
            )
            .where(OrmApiGateway.tenant_id == tenant_id)
            .group_by(OrmApiGateway.trace_id)
            .cte("api_gw_agg")
        )

        gw_latest_cte = (
            select(
                OrmApiGateway.trace_id.label("trace_id"),
                OrmApiGateway.direction.label("direction"),
                OrmApiGateway.status.label("status"),
                OrmApiGateway.transaction_type.label("transaction_type"),
                OrmApiGateway.http_status_code.label("http_status_code"),
                OrmApiGateway.error_code.label("error_code"),
                OrmApiGateway.response.label("response"),
                OrmApiGateway.replay_count.label("replay_count"),
                OrmApiGateway.parent_trace_id.label("parent_trace_id"),
                OrmApiGateway.original_trace_id.label("original_trace_id"),
            )
            .distinct(OrmApiGateway.trace_id)
            .where(OrmApiGateway.tenant_id == tenant_id)
            .order_by(OrmApiGateway.trace_id, OrmApiGateway.created_at.desc())
            .cte("api_gw_latest")
        )

        trace_timing_cte = (
            select(
                OrmTraceEvent.trace_id.label("trace_id"),
                func.min(OrmTraceEvent.created_at)
                .filter(
                    OrmTraceEvent.event_type.in_(
                        (
                            EdiTraceEventType.RECEIVED.value,
                            EdiTraceEventType.CREATED_FROM_MODIFICATION.value,
                        )
                    )
                )
                .label("first_ingest_at"),
                func.max(OrmTraceEvent.created_at)
                .filter(
                    OrmTraceEvent.event_type.in_(
                        (
                            EdiTraceEventType.DELIVERY_SUCCESSFUL.value,
                            EdiTraceEventType.DELIVERY_FAILED.value,
                            EdiTraceEventType.TRANSFORMATION_FAILED.value,
                            EdiTraceEventType.ACK_RECONCILED.value,
                            EdiTraceEventType.ACK_STORED_UNMATCHED.value,
                        )
                    )
                )
                .label("terminal_event_at"),
            )
            .where(OrmTraceEvent.tenant_id == tenant_id)
            .group_by(OrmTraceEvent.trace_id)
            .cte("trace_timing")
        )

        trace_keys_cte = union(
            select(msg_cte.c.trace_id.label("trace_id")),
            select(json_agg_cte.c.trace_id.label("trace_id")),
            select(business_agg_cte.c.trace_id.label("trace_id")),
            select(gw_agg_cte.c.trace_id.label("trace_id")),
        ).cte("trace_keys")

        resolved_direction = func.upper(
            func.coalesce(
                msg_cte.c.direction,
                json_first_cte.c.direction,
                business_first_cte.c.direction,
                gw_latest_cte.c.direction,
                literal(EdiDirection.INBOUND.value),
            )
        )

        effective_edi_json_status = _effective_stage_json_status(json_agg_cte, json_first_cte)
        effective_business_json_status = _effective_stage_json_status(
            business_agg_cte, business_first_cte
        )
        effective_json_status = case(
            (json_agg_cte.c.trace_id.is_not(None), effective_edi_json_status),
            (resolved_direction == EdiDirection.OUTBOUND.value, effective_business_json_status),
            else_=effective_edi_json_status,
        )

        # Latest ApiGateway receipt status determines delivery outcome so retried webhooks that
        # succeed are never permanently stuck as FAILED.
        effective_gw_status = gw_latest_cte.c.status
        pipeline = _derive_sql_pipeline_columns(
            resolved_direction=resolved_direction,
            msg_status_upper=func.upper(msg_cte.c.status),
            json_status_upper=func.upper(effective_json_status),
            gw_status_upper=func.upper(effective_gw_status),
            msg_error_code_upper=func.upper(msg_cte.c.error_code),
        )

        resolved_partner_id = func.coalesce(
            msg_cte.c.trading_partner_id,
            json_first_cte.c.trading_partner_id,
            business_first_cte.c.trading_partner_id,
            json_first_cte.c.business_metadata["_routing"]["trading_partner_id"].astext,
            business_first_cte.c.business_metadata["_routing"]["trading_partner_id"].astext,
        )
        resolved_txn_type = func.coalesce(
            json_first_cte.c.transaction_type,
            business_first_cte.c.transaction_type,
            msg_cte.c.transaction_type,
            gw_latest_cte.c.transaction_type,
        )
        resolved_standard = func.coalesce(
            msg_cte.c.format_standard,
            json_first_cte.c.standard,
            business_first_cte.c.standard,
        )
        resolved_partner_account_id = func.coalesce(
            json_first_cte.c.partner_account_id,
            business_first_cte.c.partner_account_id,
        )
        resolved_account_name = func.coalesce(
            json_first_cte.c.account_name,
            business_first_cte.c.account_name,
            OrmPartnerAccount.name,
        )
        resolved_account_code = func.coalesce(
            json_first_cte.c.account_id,
            business_first_cte.c.account_id,
            OrmPartnerAccount.account_id,
        )
        resolved_created_at = func.coalesce(
            func.least(
                msg_cte.c.created_at,
                json_agg_cte.c.first_created_at,
                business_agg_cte.c.first_created_at,
                gw_agg_cte.c.first_created_at,
            ),
            msg_cte.c.created_at,
            json_agg_cte.c.first_created_at,
            business_agg_cte.c.first_created_at,
            gw_agg_cte.c.first_created_at,
        )
        resolved_updated_at = func.coalesce(
            func.greatest(
                msg_cte.c.updated_at,
                json_agg_cte.c.last_updated_at,
                business_agg_cte.c.last_updated_at,
                gw_agg_cte.c.last_updated_at,
            ),
            msg_cte.c.updated_at,
            json_agg_cte.c.last_updated_at,
            business_agg_cte.c.last_updated_at,
            gw_agg_cte.c.last_updated_at,
        )
        resolved_started_at = func.coalesce(
            func.least(trace_timing_cte.c.first_ingest_at, resolved_created_at),
            resolved_created_at,
            trace_timing_cte.c.first_ingest_at,
        )
        resolved_terminal_at = func.coalesce(
            trace_timing_cte.c.terminal_event_at,
            resolved_updated_at,
        )
        resolved_processing_time_ms = case(
            (
                pipeline.overall_status.in_(
                    (
                        TransactionOverallStatus.DELIVERED.value,
                        TransactionOverallStatus.COMPLETED.value,
                        TransactionOverallStatus.FAILED.value,
                    )
                ),
                func.greatest(
                    literal(0),
                    sa_cast(
                        func.round(
                            func.extract("epoch", resolved_terminal_at - resolved_started_at) * 1000
                        ),
                        BigInteger,
                    ),
                ),
            ),
            else_=literal(None),
        )
        resolved_replay_count = func.greatest(
            func.coalesce(msg_cte.c.replay_count, 0),
            func.coalesce(json_agg_cte.c.max_replay_count, 0),
            func.coalesce(business_agg_cte.c.max_replay_count, 0),
            func.coalesce(gw_latest_cte.c.replay_count, 0),
        )
        outbound_business_error_code = case(
            (
                and_(
                    resolved_direction == EdiDirection.OUTBOUND.value,
                    json_agg_cte.c.trace_id.is_(None),
                ),
                func.coalesce(business_err_cte.c.error_code, business_first_cte.c.error_code),
            ),
            else_=literal(None),
        )
        outbound_business_status_message = case(
            (
                and_(
                    resolved_direction == EdiDirection.OUTBOUND.value,
                    json_agg_cte.c.trace_id.is_(None),
                ),
                func.coalesce(
                    business_err_cte.c.status_message, business_first_cte.c.status_message
                ),
            ),
            else_=literal(None),
        )
        resolved_error_code = case(
            (
                pipeline.overall_status == TransactionOverallStatus.FAILED.value,
                func.coalesce(
                    gw_latest_cte.c.error_code,
                    json_err_cte.c.error_code,
                    msg_cte.c.error_code,
                    json_first_cte.c.error_code,
                    outbound_business_error_code,
                ),
            ),
            else_=literal(None),
        )
        resolved_status_message = case(
            (
                pipeline.overall_status == TransactionOverallStatus.FAILED.value,
                func.coalesce(
                    json_err_cte.c.status_message,
                    msg_cte.c.status_message,
                    json_first_cte.c.status_message,
                    outbound_business_status_message,
                ),
            ),
            else_=literal(None),
        )

        return (
            select(
                trace_keys_cte.c.trace_id.label("trace_id"),
                resolved_direction.label("direction"),
                pipeline.overall_status.label("overall_status"),
                pipeline.ingest_status.label("ingest_status"),
                pipeline.transform_status.label("transform_status"),
                pipeline.delivery_status.label("delivery_status"),
                pipeline.failed_stage.label("failed_stage"),
                msg_cte.c.status.label("msg_status"),
                msg_cte.c.error_code.label("msg_error_code"),
                effective_json_status.label("json_status"),
                effective_gw_status.label("gw_status"),
                resolved_txn_type.label("transaction_type"),
                resolved_standard.label("format_standard"),
                func.coalesce(
                    json_agg_cte.c.document_count,
                    business_agg_cte.c.document_count,
                    1,
                ).label("document_count"),
                func.coalesce(
                    json_first_cte.c.business_metadata,
                    business_first_cte.c.business_metadata,
                ).label("business_metadata"),
                resolved_partner_id.label("trading_partner_id"),
                OrmTradingPartner.name.label("trading_partner_name"),
                resolved_partner_account_id.label("partner_account_id"),
                resolved_account_code.label("account_id"),
                resolved_account_name.label("account_name"),
                msg_cte.c.connection_type.label("connection_type"),
                msg_cte.c.sender_id.label("sender_id"),
                msg_cte.c.receiver_id.label("receiver_id"),
                msg_cte.c.interchange_control_no.label("interchange_control_no"),
                msg_cte.c.file_name.label("file_name"),
                gw_latest_cte.c.http_status_code.label("http_status_code"),
                resolved_error_code.label("error_code"),
                resolved_status_message.label("status_message"),
                resolved_replay_count.label("replay_count"),
                func.coalesce(
                    msg_cte.c.parent_trace_id,
                    json_first_cte.c.parent_trace_id,
                    business_first_cte.c.parent_trace_id,
                    gw_latest_cte.c.parent_trace_id,
                ).label("parent_trace_id"),
                func.coalesce(
                    msg_cte.c.original_trace_id,
                    json_first_cte.c.original_trace_id,
                    business_first_cte.c.original_trace_id,
                    gw_latest_cte.c.original_trace_id,
                ).label("original_trace_id"),
                resolved_processing_time_ms.label("processing_time_ms"),
                resolved_created_at.label("created_at"),
                resolved_updated_at.label("updated_at"),
            )
            .select_from(
                trace_keys_cte.outerjoin(msg_cte, trace_keys_cte.c.trace_id == msg_cte.c.trace_id)
                .outerjoin(json_agg_cte, trace_keys_cte.c.trace_id == json_agg_cte.c.trace_id)
                .outerjoin(json_first_cte, trace_keys_cte.c.trace_id == json_first_cte.c.trace_id)
                .outerjoin(json_err_cte, trace_keys_cte.c.trace_id == json_err_cte.c.trace_id)
                .outerjoin(
                    business_agg_cte, trace_keys_cte.c.trace_id == business_agg_cte.c.trace_id
                )
                .outerjoin(
                    business_first_cte,
                    trace_keys_cte.c.trace_id == business_first_cte.c.trace_id,
                )
                .outerjoin(
                    business_err_cte, trace_keys_cte.c.trace_id == business_err_cte.c.trace_id
                )
                .outerjoin(gw_agg_cte, trace_keys_cte.c.trace_id == gw_agg_cte.c.trace_id)
                .outerjoin(gw_latest_cte, trace_keys_cte.c.trace_id == gw_latest_cte.c.trace_id)
                .outerjoin(
                    trace_timing_cte, trace_keys_cte.c.trace_id == trace_timing_cte.c.trace_id
                )
                .outerjoin(
                    OrmTradingPartner,
                    and_(
                        OrmTradingPartner.id == resolved_partner_id,
                        OrmTradingPartner.tenant_id == tenant_id,
                    ),
                )
                .outerjoin(
                    OrmPartnerAccount,
                    and_(
                        OrmPartnerAccount.id == resolved_partner_account_id,
                        OrmPartnerAccount.tenant_id == tenant_id,
                    ),
                )
            )
            .cte("unified_transactions")
        )

    async def list_transactions(self, criteria: TransactionListCriteria) -> TransactionPage:
        tenant_id = criteria.tenant_id
        limit = min(max(1, criteria.limit), 100)
        offset = max(0, criteria.offset)

        base_select = self._build_unified_transactions_cte(tenant_id)

        filters: list[ColumnElement[bool]] = []
        if criteria.directions:
            normalized_dirs = [d.upper() for d in criteria.directions]
            filters.append(base_select.c.direction.in_(normalized_dirs))
        if criteria.statuses:
            filters.append(
                base_select.c.overall_status.in_([status.value for status in criteria.statuses])
            )
        if criteria.trading_partner_ids:
            filters.append(base_select.c.trading_partner_id.in_(criteria.trading_partner_ids))
        if criteria.partner_account_ids:
            filters.append(
                or_(
                    exists(
                        select(literal(1)).where(
                            OrmEdiJson.tenant_id == tenant_id,
                            OrmEdiJson.trace_id == base_select.c.trace_id,
                            or_(
                                OrmEdiJson.partner_account_id.in_(criteria.partner_account_ids),
                                OrmEdiJson.account_id.in_(criteria.partner_account_ids),
                            ),
                        )
                    ),
                    exists(
                        select(literal(1)).where(
                            OrmBusinessJson.tenant_id == tenant_id,
                            OrmBusinessJson.trace_id == base_select.c.trace_id,
                            or_(
                                OrmBusinessJson.partner_account_id.in_(
                                    criteria.partner_account_ids
                                ),
                                OrmBusinessJson.account_id.in_(criteria.partner_account_ids),
                            ),
                        )
                    ),
                )
            )
        if criteria.transaction_types:
            filters.append(
                or_(
                    base_select.c.transaction_type.in_(criteria.transaction_types),
                    exists(
                        select(literal(1)).where(
                            OrmEdiJson.tenant_id == tenant_id,
                            OrmEdiJson.trace_id == base_select.c.trace_id,
                            OrmEdiJson.transaction_type.in_(criteria.transaction_types),
                        )
                    ),
                    exists(
                        select(literal(1)).where(
                            OrmBusinessJson.tenant_id == tenant_id,
                            OrmBusinessJson.trace_id == base_select.c.trace_id,
                            OrmBusinessJson.transaction_type.in_(criteria.transaction_types),
                        )
                    ),
                )
            )
        if criteria.connection_types:
            normalized_conns = [c.upper() for c in criteria.connection_types]
            filters.append(func.upper(base_select.c.connection_type).in_(normalized_conns))
        if criteria.created_after is not None:
            filters.append(base_select.c.created_at >= criteria.created_after)
        if criteria.created_before is not None:
            filters.append(base_select.c.created_at < criteria.created_before)
        if criteria.search and criteria.search.strip():
            pattern = f"%{_escape_like(criteria.search.strip())}%"
            filters.append(
                or_(
                    base_select.c.trace_id.ilike(pattern, escape="\\"),
                    base_select.c.transaction_type.ilike(pattern, escape="\\"),
                    base_select.c.trading_partner_name.ilike(pattern, escape="\\"),
                    base_select.c.sender_id.ilike(pattern, escape="\\"),
                    base_select.c.receiver_id.ilike(pattern, escape="\\"),
                    base_select.c.interchange_control_no.ilike(pattern, escape="\\"),
                    base_select.c.file_name.ilike(pattern, escape="\\"),
                    base_select.c.error_code.ilike(pattern, escape="\\"),
                    base_select.c.status_message.ilike(pattern, escape="\\"),
                    exists(
                        select(literal(1)).where(
                            OrmEdiJson.tenant_id == tenant_id,
                            OrmEdiJson.trace_id == base_select.c.trace_id,
                            or_(
                                OrmEdiJson.account_id.ilike(pattern, escape="\\"),
                                OrmEdiJson.account_name.ilike(pattern, escape="\\"),
                                OrmEdiJson.transaction_type.ilike(pattern, escape="\\"),
                                OrmEdiJson.error_code.ilike(pattern, escape="\\"),
                                OrmEdiJson.status_message.ilike(pattern, escape="\\"),
                                sa_cast(OrmEdiJson.business_metadata, String).ilike(
                                    pattern, escape="\\"
                                ),
                            ),
                        )
                    ),
                    exists(
                        select(literal(1)).where(
                            OrmBusinessJson.tenant_id == tenant_id,
                            OrmBusinessJson.trace_id == base_select.c.trace_id,
                            or_(
                                OrmBusinessJson.account_id.ilike(pattern, escape="\\"),
                                OrmBusinessJson.account_name.ilike(pattern, escape="\\"),
                                OrmBusinessJson.transaction_type.ilike(pattern, escape="\\"),
                                OrmBusinessJson.error_code.ilike(pattern, escape="\\"),
                                OrmBusinessJson.status_message.ilike(pattern, escape="\\"),
                                sa_cast(OrmBusinessJson.business_metadata, String).ilike(
                                    pattern, escape="\\"
                                ),
                            ),
                        )
                    ),
                )
            )

        filtered_cte = select(base_select).where(*filters).cte("filtered_transactions")

        count_stmt = select(func.count()).select_from(filtered_cte)
        total_count = int((await self.session.execute(count_stmt)).scalar_one() or 0)
        if total_count == 0:
            return TransactionPage(items=(), total_count=0, limit=limit, offset=offset)

        sort_column_map: dict[TransactionSortField, ColumnElement[object]] = {
            TransactionSortField.CREATED_AT: filtered_cte.c.created_at,
            TransactionSortField.STATUS: filtered_cte.c.overall_status,
            TransactionSortField.TRANSACTION_TYPE: filtered_cte.c.transaction_type,
            TransactionSortField.PARTNER_NAME: func.lower(
                func.coalesce(filtered_cte.c.trading_partner_name, "")
            ),
            TransactionSortField.DIRECTION: filtered_cte.c.direction,
        }
        sort_col = sort_column_map[criteria.sort_by]
        primary_order = (
            sort_col.asc().nullslast()
            if criteria.sort_order == SortOrder.ASC
            else sort_col.desc().nullslast()
        )

        page_stmt = (
            select(filtered_cte)
            .order_by(
                primary_order, filtered_cte.c.created_at.desc(), filtered_cte.c.trace_id.desc()
            )
            .limit(limit)
            .offset(offset)
        )
        rows = (await self.session.execute(page_stmt)).mappings().all()

        return TransactionPage(
            items=tuple(self._row_to_summary(row) for row in rows),
            total_count=total_count,
            limit=limit,
            offset=offset,
        )

    @staticmethod
    def _build_bucket_expr(
        created_at_col: ColumnElement[datetime],
        granularity: DashboardBucketGranularity,
    ) -> ColumnElement[datetime]:
        if granularity == DashboardBucketGranularity.FIFTEEN_MINUTES:
            return func.date_bin(
                literal(get_bucket_step(granularity), type_=Interval()),
                created_at_col,
                literal(_EPOCH_UTC, type_=DateTime(timezone=True)),
            ).label("bucket_start")
        return func.date_trunc(
            literal(granularity.value),
            created_at_col,
            literal("UTC"),
        ).label("bucket_start")

    async def get_dashboard_summary(
        self, criteria: TransactionDashboardCriteria
    ) -> TransactionDashboardSummary:
        metrics_base = self._build_transaction_metrics_cte(criteria.tenant_id)
        windowed_metrics_cte = (
            select(metrics_base)
            .where(
                metrics_base.c.created_at >= criteria.created_after,
                metrics_base.c.created_at <= criteria.created_before,
            )
            .cte("windowed_metrics")
        )

        kpi_stmt = select(
            func.count().label("total_transactions"),
            func.count()
            .filter(windowed_metrics_cte.c.direction == EdiDirection.INBOUND.value)
            .label("inbound_count"),
            func.count()
            .filter(windowed_metrics_cte.c.direction == EdiDirection.OUTBOUND.value)
            .label("outbound_count"),
            func.count()
            .filter(windowed_metrics_cte.c.overall_status.in_(_SUCCEEDED_STATUS_VALUES))
            .label("delivered_count"),
            func.count()
            .filter(windowed_metrics_cte.c.overall_status == TransactionOverallStatus.FAILED.value)
            .label("failed_count"),
            func.count()
            .filter(
                windowed_metrics_cte.c.overall_status == TransactionOverallStatus.IN_PROGRESS.value
            )
            .label("in_progress_count"),
            func.count()
            .filter(
                and_(
                    windowed_metrics_cte.c.overall_status
                    == TransactionOverallStatus.IN_PROGRESS.value,
                    windowed_metrics_cte.c.created_at <= criteria.stalled_cutoff,
                )
            )
            .label("stalled_count"),
            func.count().filter(windowed_metrics_cte.c.replay_count > 0).label("replayed_count"),
            func.count()
            .filter(windowed_metrics_cte.c.failed_stage == TransactionStageName.INGEST.value)
            .label("failed_ingest_count"),
            func.count()
            .filter(windowed_metrics_cte.c.failed_stage == TransactionStageName.TRANSFORM.value)
            .label("failed_transform_count"),
            func.count()
            .filter(windowed_metrics_cte.c.failed_stage == TransactionStageName.DELIVERY.value)
            .label("failed_delivery_count"),
        ).select_from(windowed_metrics_cte)

        kpi_row = (await self.session.execute(kpi_stmt)).mappings().one()
        total_transactions = int(kpi_row["total_transactions"] or 0)
        delivered_count = int(kpi_row["delivered_count"] or 0)
        failed_count = int(kpi_row["failed_count"] or 0)

        kpis = DashboardKpis(
            total_transactions=total_transactions,
            inbound_count=int(kpi_row["inbound_count"] or 0),
            outbound_count=int(kpi_row["outbound_count"] or 0),
            delivered_count=delivered_count,
            failed_count=failed_count,
            in_progress_count=int(kpi_row["in_progress_count"] or 0),
            stalled_count=int(kpi_row["stalled_count"] or 0),
            replayed_count=int(kpi_row["replayed_count"] or 0),
            success_rate_pct=compute_success_rate_pct(delivered_count, failed_count),
            failed_by_stage=StageFailureBreakdown(
                ingest=int(kpi_row["failed_ingest_count"] or 0),
                transform=int(kpi_row["failed_transform_count"] or 0),
                delivery=int(kpi_row["failed_delivery_count"] or 0),
            ),
        )

        bucket_step = get_bucket_step(criteria.granularity)
        if total_transactions == 0:
            empty_series = tuple(
                VolumeSeriesBucket(
                    bucket_start=bucket_start,
                    bucket_end=bucket_start + bucket_step,
                    total=0,
                    inbound=0,
                    outbound=0,
                    delivered=0,
                    failed=0,
                    in_progress=0,
                    by_document_type=(),
                )
                for bucket_start in criteria.bucket_starts
            )
            return TransactionDashboardSummary(
                window=criteria.window,
                granularity=criteria.granularity,
                window_start=criteria.created_after,
                window_end=criteria.created_before,
                stalled_threshold_minutes=criteria.stalled_threshold_minutes,
                kpis=kpis,
                volume_series=empty_series,
                document_types=(),
                attention_transactions=(),
                recent_transactions=(),
            )

        bucket_expr = self._build_bucket_expr(
            windowed_metrics_cte.c.created_at, criteria.granularity
        )
        normalized_doc_type = func.coalesce(
            func.nullif(func.btrim(windowed_metrics_cte.c.transaction_type), ""),
            literal(UNKNOWN_TRANSACTION_TYPE),
        ).label("doc_type")

        # Single-pass grouped aggregation yields both time-series buckets and window doc-type mix.
        series_stmt = (
            select(
                bucket_expr,
                normalized_doc_type,
                func.count().label("total"),
                func.count()
                .filter(windowed_metrics_cte.c.direction == EdiDirection.INBOUND.value)
                .label("inbound"),
                func.count()
                .filter(windowed_metrics_cte.c.direction == EdiDirection.OUTBOUND.value)
                .label("outbound"),
                func.count()
                .filter(windowed_metrics_cte.c.overall_status.in_(_SUCCEEDED_STATUS_VALUES))
                .label("delivered"),
                func.count()
                .filter(
                    windowed_metrics_cte.c.overall_status == TransactionOverallStatus.FAILED.value
                )
                .label("failed"),
                func.count()
                .filter(
                    windowed_metrics_cte.c.overall_status
                    == TransactionOverallStatus.IN_PROGRESS.value
                )
                .label("in_progress"),
            )
            .select_from(windowed_metrics_cte)
            .group_by(bucket_expr, normalized_doc_type)
            .order_by(bucket_expr.asc(), normalized_doc_type.asc())
        )
        series_rows = (await self.session.execute(series_stmt)).mappings().all()

        buckets_acc: dict[datetime, _BucketAccumulator] = {}
        doc_types_acc: dict[str, _DocTypeAccumulator] = {}
        for row in series_rows:
            bucket_dt = _normalize_utc_bucket(row["bucket_start"])
            if bucket_dt is None:
                continue
            doc_type = str(row["doc_type"])
            row_total = int(row["total"] or 0)
            row_inbound = int(row["inbound"] or 0)
            row_outbound = int(row["outbound"] or 0)
            row_delivered = int(row["delivered"] or 0)
            row_failed = int(row["failed"] or 0)
            row_in_progress = int(row["in_progress"] or 0)

            bucket_entry = buckets_acc.setdefault(bucket_dt, _BucketAccumulator())
            bucket_entry.total += row_total
            bucket_entry.inbound += row_inbound
            bucket_entry.outbound += row_outbound
            bucket_entry.delivered += row_delivered
            bucket_entry.failed += row_failed
            bucket_entry.in_progress += row_in_progress
            bucket_entry.doc_type_counts[doc_type] = (
                bucket_entry.doc_type_counts.get(doc_type, 0) + row_total
            )

            doc_entry = doc_types_acc.setdefault(doc_type, _DocTypeAccumulator())
            doc_entry.total_count += row_total
            doc_entry.inbound_count += row_inbound
            doc_entry.outbound_count += row_outbound
            doc_entry.delivered_count += row_delivered
            doc_entry.failed_count += row_failed
            doc_entry.in_progress_count += row_in_progress

        sorted_docs = sorted(
            doc_types_acc.items(),
            key=lambda kv: (-kv[1].total_count, kv[0]),
        )
        doc_type_limit = min(max(1, criteria.doc_type_limit), 25)
        document_types = tuple(
            DocumentTypeBreakdownItem(
                transaction_type=doc_type,
                total_count=acc.total_count,
                inbound_count=acc.inbound_count,
                outbound_count=acc.outbound_count,
                delivered_count=acc.delivered_count,
                failed_count=acc.failed_count,
                in_progress_count=acc.in_progress_count,
            )
            for doc_type, acc in sorted_docs[:doc_type_limit]
        )

        chart_doc_type_limit = min(max(1, criteria.chart_doc_type_limit), 10)
        top_chart_doc_types = tuple(doc_type for doc_type, _ in sorted_docs[:chart_doc_type_limit])

        volume_series = tuple(
            VolumeSeriesBucket(
                bucket_start=bucket_start,
                bucket_end=bucket_start + bucket_step,
                total=acc.total if acc is not None else 0,
                inbound=acc.inbound if acc is not None else 0,
                outbound=acc.outbound if acc is not None else 0,
                delivered=acc.delivered if acc is not None else 0,
                failed=acc.failed if acc is not None else 0,
                in_progress=acc.in_progress if acc is not None else 0,
                by_document_type=(
                    fold_bucket_document_types(
                        acc.doc_type_counts,
                        top_doc_types=top_chart_doc_types,
                    )
                    if acc is not None
                    else ()
                ),
            )
            for bucket_start in criteria.bucket_starts
            for acc in (buckets_acc.get(bucket_start),)
        )

        # Fetch both attention (failed + stalled) and recent feeds in a single CTE materialization.
        full_base = self._build_unified_transactions_cte(criteria.tenant_id)
        windowed_full_cte = (
            select(full_base)
            .where(
                full_base.c.created_at >= criteria.created_after,
                full_base.c.created_at <= criteria.created_before,
            )
            .cte("windowed_transactions")
        )
        recent_limit = min(max(1, criteria.recent_limit), 25)
        attention_priority = case(
            (windowed_full_cte.c.overall_status == TransactionOverallStatus.FAILED.value, 0),
            else_=1,
        )
        attention_sub = (
            select(literal(_FEED_KIND_ATTENTION).label("feed_kind"), windowed_full_cte)
            .where(
                or_(
                    windowed_full_cte.c.overall_status == TransactionOverallStatus.FAILED.value,
                    and_(
                        windowed_full_cte.c.overall_status
                        == TransactionOverallStatus.IN_PROGRESS.value,
                        windowed_full_cte.c.created_at <= criteria.stalled_cutoff,
                    ),
                )
            )
            .order_by(
                attention_priority.asc(),
                windowed_full_cte.c.created_at.desc(),
                windowed_full_cte.c.trace_id.desc(),
            )
            .limit(recent_limit)
            .subquery("attention_feed")
        )
        recent_sub = (
            select(literal(_FEED_KIND_RECENT).label("feed_kind"), windowed_full_cte)
            .order_by(windowed_full_cte.c.created_at.desc(), windowed_full_cte.c.trace_id.desc())
            .limit(recent_limit)
            .subquery("recent_feed")
        )
        feed_stmt = union_all(select(attention_sub), select(recent_sub))
        feed_rows = (await self.session.execute(feed_stmt)).mappings().all()

        attention_transactions: list[TransactionSummary] = []
        recent_transactions: list[TransactionSummary] = []
        for row in feed_rows:
            summary_item = self._row_to_summary(row)
            if row["feed_kind"] == _FEED_KIND_ATTENTION:
                attention_transactions.append(summary_item)
            else:
                recent_transactions.append(summary_item)

        return TransactionDashboardSummary(
            window=criteria.window,
            granularity=criteria.granularity,
            window_start=criteria.created_after,
            window_end=criteria.created_before,
            stalled_threshold_minutes=criteria.stalled_threshold_minutes,
            kpis=kpis,
            volume_series=volume_series,
            document_types=document_types,
            attention_transactions=tuple(attention_transactions),
            recent_transactions=tuple(recent_transactions),
        )

    @staticmethod
    def _row_to_summary(row: RowMapping) -> TransactionSummary:
        direction = str(row["direction"])
        msg_status = str(row["msg_status"]) if row["msg_status"] is not None else None
        json_status = str(row["json_status"]) if row["json_status"] is not None else None
        gw_status = str(row["gw_status"]) if row["gw_status"] is not None else None
        msg_error_code = str(row["msg_error_code"]) if row["msg_error_code"] is not None else None
        pipeline = derive_transaction_pipeline_state(
            direction=direction,
            msg_status=msg_status,
            json_status=json_status,
            gw_status=gw_status,
            msg_error_code=msg_error_code,
        )
        raw_metadata = row["business_metadata"]
        metadata: JsonDict | None = (
            cast(JsonDict, raw_metadata) if isinstance(raw_metadata, dict) else None
        )
        return TransactionSummary(
            trace_id=str(row["trace_id"]),
            direction=direction,
            overall_status=pipeline.overall_status,
            ingest_status=pipeline.ingest,
            transform_status=pipeline.transform,
            delivery_status=pipeline.delivery,
            failed_stage=pipeline.failed_stage,
            transaction_type=(
                str(row["transaction_type"]) if row["transaction_type"] is not None else None
            ),
            format_standard=(
                str(row["format_standard"]) if row["format_standard"] is not None else None
            ),
            document_count=int(row["document_count"] or 1),
            business_reference=extract_business_reference(metadata),
            trading_partner_id=(
                str(row["trading_partner_id"]) if row["trading_partner_id"] is not None else None
            ),
            trading_partner_name=(
                str(row["trading_partner_name"])
                if row["trading_partner_name"] is not None
                else None
            ),
            partner_account_id=(
                str(row["partner_account_id"]) if row["partner_account_id"] is not None else None
            ),
            account_id=str(row["account_id"]) if row["account_id"] is not None else None,
            account_name=str(row["account_name"]) if row["account_name"] is not None else None,
            connection_type=(
                str(row["connection_type"]) if row["connection_type"] is not None else None
            ),
            sender_id=str(row["sender_id"]) if row["sender_id"] is not None else None,
            receiver_id=str(row["receiver_id"]) if row["receiver_id"] is not None else None,
            interchange_control_no=(
                str(row["interchange_control_no"])
                if row["interchange_control_no"] is not None
                else None
            ),
            file_name=str(row["file_name"]) if row["file_name"] is not None else None,
            http_status_code=(
                int(row["http_status_code"]) if row["http_status_code"] is not None else None
            ),
            error_code=str(row["error_code"]) if row["error_code"] is not None else None,
            status_message=(
                str(row["status_message"]) if row["status_message"] is not None else None
            ),
            replay_count=int(row["replay_count"] or 0),
            parent_trace_id=(
                str(row["parent_trace_id"]) if row["parent_trace_id"] is not None else None
            ),
            original_trace_id=(
                str(row["original_trace_id"]) if row["original_trace_id"] is not None else None
            ),
            processing_time_ms=(
                int(row["processing_time_ms"])
                if row.get("processing_time_ms") is not None
                else None
            ),
            created_at=cast(datetime, row["created_at"]),
            updated_at=cast(datetime, row["updated_at"]),
        )


__all__ = ["SqlAlchemyTransactionQueryRepository"]
