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


def test_outbound_diagnostics_use_pending_business_json_when_edi_json_absent() -> None:
    pending_biz = (_StubStageRecord(status=MessageStatus.RECEIVED),)
    pending = derive_trace_diagnostics(
        direction="OUTBOUND",
        msg=None,
        jsons=(),
        gateways=(),
        business_jsons=pending_biz,
    )
    assert pending.pipeline.ingest == TransactionStageState.COMPLETED
    assert pending.pipeline.transform == TransactionStageState.PENDING
    assert pending.pipeline.overall_status == TransactionOverallStatus.IN_PROGRESS


def test_outbound_diagnostics_surface_failed_business_json_when_edi_json_absent() -> None:
    failed_biz = (
        _StubStageRecord(
            status=MessageStatus.FAILED,
            error_code="CANONICAL_SCHEMA_INVALID",
            status_message="Missing shipment_id",
        ),
    )
    failed = derive_trace_diagnostics(
        direction="OUTBOUND",
        msg=None,
        jsons=(),
        gateways=(),
        business_jsons=failed_biz,
    )
    assert failed.pipeline.transform == TransactionStageState.FAILED
    assert failed.pipeline.overall_status == TransactionOverallStatus.FAILED
    assert failed.error_code == "CANONICAL_SCHEMA_INVALID"
    assert failed.status_message == "Missing shipment_id"


def test_outbound_diagnostics_suppress_business_json_errors_once_edi_json_exists() -> None:
    diagnostics = derive_trace_diagnostics(
        direction="OUTBOUND",
        msg=None,
        jsons=(_StubStageRecord(status=MessageStatus.FAILED),),
        gateways=(),
        business_jsons=(
            _StubStageRecord(
                status=MessageStatus.FAILED,
                error_code="CANONICAL_SCHEMA_INVALID",
                status_message="Stale error",
            ),
        ),
    )
    assert diagnostics.pipeline.overall_status == TransactionOverallStatus.FAILED
    assert diagnostics.error_code is None
    assert diagnostics.status_message is None


def test_inbound_diagnostics_isolate_business_json_canonical_mapping_failure() -> None:
    msg = _StubStageRecord(status=MessageStatus.TRANSFORMED)
    edi_jsons = (_StubStageRecord(status=MessageStatus.DELIVERED),)
    failed_biz = (
        _StubStageRecord(
            status=MessageStatus.FAILED,
            error_code="CANONICAL_MAPPING_FAILED",
            status_message="Unsupported canonical doc",
        ),
    )
    diagnostics = derive_trace_diagnostics(
        direction="INBOUND",
        msg=msg,
        jsons=edi_jsons,
        gateways=(_StubGatewayRecord(status=MessageStatus.DELIVERED, http_status_code=200),),
        business_jsons=failed_biz,
    )
    assert diagnostics.pipeline.overall_status == TransactionOverallStatus.DELIVERED
    assert diagnostics.error_code is None


def test_inbound_failed_business_json_does_not_overwrite_edi_json_diagnostics() -> None:
    msg = _StubStageRecord(status=MessageStatus.TRANSFORMED)
    edi_jsons = (_StubStageRecord(status=MessageStatus.TRANSFORMED),)
    failed_biz = (
        _StubStageRecord(
            status=MessageStatus.FAILED,
            error_code="CANONICAL_SCHEMA_INVALID",
            status_message="Bad canonical stop",
        ),
    )
    diagnostics = derive_trace_diagnostics(
        direction="INBOUND",
        msg=msg,
        jsons=edi_jsons,
        gateways=(),
        business_jsons=failed_biz,
    )
    assert diagnostics.pipeline.transform == TransactionStageState.COMPLETED
    assert diagnostics.pipeline.overall_status == TransactionOverallStatus.IN_PROGRESS
    assert diagnostics.error_code is None
    assert diagnostics.status_message is None
