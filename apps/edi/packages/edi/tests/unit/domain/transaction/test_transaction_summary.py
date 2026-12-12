"""Pure unit tests for unified transaction pipeline state derivation and business reference extraction."""

from __future__ import annotations

from dataclasses import dataclass

from seedwork.domain.types import JsonValue

from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import MessageStatus
from edi.domain.transaction.summary import (
    INGEST_FAILURE_ERROR_CODES,
    TransactionOverallStatus,
    TransactionStageName,
    TransactionStageState,
    derive_trace_diagnostics,
    derive_transaction_pipeline_state,
    extract_business_reference,
    summarize_json_status,
)


@dataclass(frozen=True)
class _StubStageRecord:
    status: MessageStatus | str | None
    error_code: str | None = None
    status_message: str | None = None


@dataclass(frozen=True)
class _StubGatewayRecord:
    status: MessageStatus | str | None
    error_code: str | None = None
    http_status_code: int | None = None


def test_extract_business_reference_prefers_priority_keys() -> None:
    metadata: dict[str, JsonValue] = {
        "_routing": {"trading_partner_id": "tp_1"},
        "invoice_number": "INV-1",
        "shipment_id": "SHIP-900",
        "po_number": "PO-42",
    }
    assert extract_business_reference(metadata) == "SHIP-900"


def test_extract_business_reference_falls_back_to_first_public_scalar() -> None:
    metadata: dict[str, JsonValue] = {
        "_idempotency_key": "idem-1",
        "_routing": {"trading_partner_id": "tp_1"},
        "custom_ref": ["  ", "REF-777"],
    }
    assert extract_business_reference(metadata) == "REF-777"


def test_extract_business_reference_returns_none_for_internal_only_metadata() -> None:
    assert extract_business_reference({"_routing": {"trading_partner_id": "tp_1"}}) is None
    assert extract_business_reference(None) is None


def test_inbound_delivered_transaction_marks_all_three_stages_completed() -> None:
    state = derive_transaction_pipeline_state(
        direction="INBOUND",
        msg_status="TRANSFORMED",
        json_status="DELIVERED",
        gw_status="SUCCESS",
    )
    assert state.ingest == TransactionStageState.COMPLETED
    assert state.transform == TransactionStageState.COMPLETED
    assert state.delivery == TransactionStageState.COMPLETED
    assert state.overall_status == TransactionOverallStatus.DELIVERED
    assert state.failed_stage is None


def test_inbound_transform_failure_marks_transform_failed() -> None:
    state = derive_transaction_pipeline_state(
        direction="INBOUND",
        msg_status="FAILED",
        json_status=None,
        gw_status=None,
    )
    assert state.ingest == TransactionStageState.COMPLETED
    assert state.transform == TransactionStageState.FAILED
    assert state.overall_status == TransactionOverallStatus.FAILED
    assert state.failed_stage == TransactionStageName.TRANSFORM


def test_inbound_transform_failure_skips_delivery_stage() -> None:
    state = derive_transaction_pipeline_state(
        direction="INBOUND",
        msg_status="FAILED",
        json_status=None,
        gw_status=None,
    )
    assert state.delivery == TransactionStageState.SKIPPED


def test_inbound_delivery_failure_marks_delivery_failed() -> None:
    state = derive_transaction_pipeline_state(
        direction="INBOUND",
        msg_status="TRANSFORMED",
        json_status="FAILED",
        gw_status="FAILED",
    )
    assert state.ingest == TransactionStageState.COMPLETED
    assert state.transform == TransactionStageState.COMPLETED
    assert state.delivery == TransactionStageState.FAILED
    assert state.overall_status == TransactionOverallStatus.FAILED
    assert state.failed_stage == TransactionStageName.DELIVERY


def test_outbound_transform_failure_marks_transform_failed() -> None:
    state = derive_transaction_pipeline_state(
        direction="OUTBOUND",
        msg_status=None,
        json_status="FAILED",
        gw_status=None,
    )
    assert state.ingest == TransactionStageState.COMPLETED
    assert state.transform == TransactionStageState.FAILED
    assert state.overall_status == TransactionOverallStatus.FAILED
    assert state.failed_stage == TransactionStageName.TRANSFORM


def test_outbound_transform_failure_skips_delivery_stage() -> None:
    state = derive_transaction_pipeline_state(
        direction="OUTBOUND",
        msg_status=None,
        json_status="FAILED",
        gw_status=None,
    )
    assert state.delivery == TransactionStageState.SKIPPED


def test_outbound_as2_delivery_failure_marks_delivery_failed() -> None:
    state = derive_transaction_pipeline_state(
        direction="OUTBOUND",
        msg_status="FAILED",
        json_status="TRANSFORMED",
        gw_status=None,
    )
    assert state.ingest == TransactionStageState.COMPLETED
    assert state.transform == TransactionStageState.COMPLETED
    assert state.delivery == TransactionStageState.FAILED
    assert state.overall_status == TransactionOverallStatus.FAILED
    assert state.failed_stage == TransactionStageName.DELIVERY


def test_outbound_in_progress_when_json_accepted_without_edi_message() -> None:
    state = derive_transaction_pipeline_state(
        direction="OUTBOUND",
        msg_status=None,
        json_status="RECEIVED",
        gw_status=None,
    )
    assert state.ingest == TransactionStageState.COMPLETED
    assert state.transform == TransactionStageState.PENDING
    assert state.delivery == TransactionStageState.PENDING
    assert state.overall_status == TransactionOverallStatus.IN_PROGRESS
    assert state.failed_stage is None


def test_inbound_ingest_failure_marks_ingest_failed() -> None:
    expected_subset = {
        EdiErrorCode.ROUTE_NOT_FOUND.value,
        EdiErrorCode.ROUTE_NOT_ACTIVE.value,
        EdiErrorCode.INVALID_PAYLOAD.value,
    }
    assert expected_subset.issubset(INGEST_FAILURE_ERROR_CODES)
    for code in INGEST_FAILURE_ERROR_CODES:
        state = derive_transaction_pipeline_state(
            direction="INBOUND",
            msg_status="FAILED",
            json_status=None,
            gw_status=None,
            msg_error_code=code,
        )
        assert state.ingest == TransactionStageState.FAILED
        assert state.transform == TransactionStageState.SKIPPED
        assert state.delivery == TransactionStageState.SKIPPED
        assert state.overall_status == TransactionOverallStatus.FAILED
        assert state.failed_stage == TransactionStageName.INGEST


def test_inbound_ack_without_gateway_is_completed_not_delivered() -> None:
    state = derive_transaction_pipeline_state(
        direction="INBOUND",
        msg_status="SUCCESS",
        json_status="SUCCESS",
        gw_status=None,
    )
    assert state.ingest == TransactionStageState.COMPLETED
    assert state.transform == TransactionStageState.COMPLETED
    assert state.delivery == TransactionStageState.COMPLETED
    assert state.overall_status == TransactionOverallStatus.COMPLETED


def test_inbound_ack_with_webhook_gateway_remains_delivered() -> None:
    state = derive_transaction_pipeline_state(
        direction="INBOUND",
        msg_status="SUCCESS",
        json_status="SUCCESS",
        gw_status="SUCCESS",
    )
    assert state.overall_status == TransactionOverallStatus.DELIVERED
    assert state.delivery == TransactionStageState.COMPLETED


def test_derive_trace_diagnostics_preserves_completed_for_unrouted_inbound_ack() -> None:
    msg = _StubStageRecord(status=MessageStatus.SUCCESS)
    jsons = (_StubStageRecord(status=MessageStatus.SUCCESS),)

    assert summarize_json_status(jsons) == MessageStatus.SUCCESS.value

    unrouted = derive_trace_diagnostics(direction="INBOUND", msg=msg, jsons=jsons, gateways=())
    assert unrouted.pipeline.overall_status == TransactionOverallStatus.COMPLETED
    assert unrouted.pipeline.delivery == TransactionStageState.COMPLETED

    routed = derive_trace_diagnostics(
        direction="INBOUND",
        msg=msg,
        jsons=jsons,
        gateways=(_StubGatewayRecord(status=MessageStatus.SUCCESS, http_status_code=200),),
    )
    assert routed.pipeline.overall_status == TransactionOverallStatus.DELIVERED
