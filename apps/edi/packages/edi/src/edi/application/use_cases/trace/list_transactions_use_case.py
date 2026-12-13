"""CQRS Read Use Case for the unified EDI transactions feed."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from edi.domain.transaction.summary import (
    SortOrder,
    TransactionListCriteria,
    TransactionOverallStatus,
    TransactionSortField,
    TransactionSummary,
)
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort


@dataclass(frozen=True, kw_only=True)
class ListTransactionsQuery:
    """Co-located CQRS query DTO for unified EDI transactions."""

    tenant_id: str
    directions: tuple[str, ...] = ()
    statuses: tuple[TransactionOverallStatus, ...] = ()
    trading_partner_ids: tuple[str, ...] = ()
    partner_account_ids: tuple[str, ...] = ()
    transaction_types: tuple[str, ...] = ()
    connection_types: tuple[str, ...] = ()
    search: str | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None
    sort_by: TransactionSortField = TransactionSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    limit: int = 20
    offset: int = 0


@dataclass(frozen=True, kw_only=True)
class TransactionSummaryDTO:
    """Read DTO representing one interchange-level EDI transaction."""

    trace_id: str
    direction: str
    overall_status: str
    ingest_status: str
    transform_status: str
    delivery_status: str
    failed_stage: str | None = None
    transaction_type: str | None = None
    format_standard: str | None = None
    document_count: int = 1
    business_reference: str | None = None
    trading_partner_id: str | None = None
    trading_partner_name: str | None = None
    partner_account_id: str | None = None
    account_id: str | None = None
    account_name: str | None = None
    connection_type: str | None = None
    sender_id: str | None = None
    receiver_id: str | None = None
    interchange_control_no: str | None = None
    file_name: str | None = None
    http_status_code: int | None = None
    error_code: str | None = None
    status_message: str | None = None
    replay_count: int = 0
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    processing_time_ms: int | None = None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_domain(cls, summary: TransactionSummary) -> TransactionSummaryDTO:
        return cls(
            trace_id=summary.trace_id,
            direction=summary.direction,
            overall_status=summary.overall_status.value,
            ingest_status=summary.ingest_status.value,
            transform_status=summary.transform_status.value,
            delivery_status=summary.delivery_status.value,
            failed_stage=summary.failed_stage.value if summary.failed_stage else None,
            transaction_type=summary.transaction_type,
            format_standard=summary.format_standard,
            document_count=summary.document_count,
            business_reference=summary.business_reference,
            trading_partner_id=summary.trading_partner_id,
            trading_partner_name=summary.trading_partner_name,
            partner_account_id=summary.partner_account_id,
            account_id=summary.account_id,
            account_name=summary.account_name,
            connection_type=summary.connection_type,
            sender_id=summary.sender_id,
            receiver_id=summary.receiver_id,
            interchange_control_no=summary.interchange_control_no,
            file_name=summary.file_name,
            http_status_code=summary.http_status_code,
            error_code=summary.error_code,
            status_message=summary.status_message,
            replay_count=summary.replay_count,
            parent_trace_id=summary.parent_trace_id,
            original_trace_id=summary.original_trace_id,
            processing_time_ms=summary.processing_time_ms,
            created_at=summary.created_at,
            updated_at=summary.updated_at,
        )


@dataclass(frozen=True, kw_only=True)
class TransactionListPageDTO:
    """Paginated read DTO for unified EDI transactions."""

    items: tuple[TransactionSummaryDTO, ...]
    total_count: int
    limit: int
    offset: int


class ListTransactionsUseCase:
    """Executes server-side filtered, sorted, paginated unified EDI transaction queries."""

    def __init__(self, uow: DataPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: ListTransactionsQuery) -> TransactionListPageDTO:
        page = await self._uow.transactions.list_transactions(
            TransactionListCriteria(
                tenant_id=query.tenant_id,
                directions=query.directions,
                statuses=query.statuses,
                trading_partner_ids=query.trading_partner_ids,
                partner_account_ids=query.partner_account_ids,
                transaction_types=query.transaction_types,
                connection_types=query.connection_types,
                search=query.search,
                created_after=query.created_after,
                created_before=query.created_before,
                sort_by=query.sort_by,
                sort_order=query.sort_order,
                limit=query.limit,
                offset=query.offset,
            )
        )
        return TransactionListPageDTO(
            items=tuple(TransactionSummaryDTO.from_domain(item) for item in page.items),
            total_count=page.total_count,
            limit=page.limit,
            offset=page.offset,
        )


__all__ = [
    "ListTransactionsQuery",
    "ListTransactionsUseCase",
    "TransactionListPageDTO",
    "TransactionSummaryDTO",
]
