"""Pure unit tests for unified transaction pipeline state derivation and business reference extraction."""

from __future__ import annotations

from edi.domain.transaction.summary import (
    TransactionOverallStatus,
    TransactionStageName,
    TransactionStageState,
    derive_transaction_pipeline_state,
    extract_business_reference,
)


def test_extract_business_reference_prefers_priority_keys() -> None:
    metadata = {
        "_routing": {"trading_partner_id": "tp_1"},
        "invoice_number": "INV-1",
        "shipment_id": "SHIP-900",
        "po_number": "PO-42",
    }
    assert extract_business_reference(metadata) == "SHIP-900"


def test_extract_business_reference_falls_back_to_first_public_scalar() -> None:
    metadata = {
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
