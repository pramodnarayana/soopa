"""Pydantic HTTP boundary schemas for EDI Transactions, Traces, and Replay."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from edi.application.responses import (
    AckReceiptDTO,
    ApiGatewayDTO,
    BusinessJsonDTO,
    EdiJsonDTO,
    EdiMessageDTO,
    TraceEventDTO,
    TraceProcessingMetricsDTO,
)
from edi.application.use_cases.trace.list_transactions_use_case import TransactionSummaryDTO
from edi.domain.transaction.enums import EditReplayPayloadFormat, ReplayCheckpoint
from edi.domain.transaction.summary import (
    TransactionOverallStatus,
    TransactionStageState,
)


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
    business_json: list[BusinessJsonDTO] = Field(default_factory=list)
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
    model_config = ConfigDict(extra="forbid")

    trace_ids: list[str] = Field(..., min_length=1, max_length=100)
    checkpoint: ReplayCheckpoint


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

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
    model_config = ConfigDict(extra="forbid")

    modified_payload: str = Field(..., min_length=1)
    payload_format: EditReplayPayloadFormat = EditReplayPayloadFormat.RAW_EDI
    doc_index: int = Field(default=0, ge=0)

    @field_validator("modified_payload")
    @classmethod
    def _reject_blank_payload(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("modified_payload must not be blank.")
        return value
