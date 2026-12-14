"""Canonical Business JSON Transaction Aggregate Root."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime

from seedwork.domain.exceptions import Result

from edi.domain.constants import CANONICAL_SCHEMA_VERSION
from edi.domain.exceptions import InvalidPayloadEdiError
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.enums import (
    MessageStatus,
    OutboundPayloadFormat,
    ReplayCheckpoint,
    ReplayMode,
)
from edi.domain.transaction.record_base import EdiRecordBase
from edi.domain.types import JsonDict

__all__ = ["BusinessJson"]


@dataclass(kw_only=True)
class BusinessJson(EdiRecordBase):
    """Aggregate root storing a single canonical Business JSON document (`1 row = 1 doc`)."""

    doc_index: int = 0
    document_type: str
    schema_version: str = CANONICAL_SCHEMA_VERSION
    trading_partner_id: str | None = None
    partner_account_id: str | None = None
    account_id: str | None = None
    account_name: str | None = None
    transaction_type: str | None = None
    standard: str | None = None
    business_metadata: JsonDict | None = None
    payload: JsonDict | None = None
    storage_uri: str | None = None

    def _clone_for_retry(
        self,
        new_id: str,
        new_trace_id: str,
        *,
        status: MessageStatus,
        parent_trace_id: str | None = None,
        replay_count: int | None = None,
    ) -> BusinessJson:
        now = datetime.now(UTC)
        cloned = replace(
            self,
            id=new_id,
            trace_id=new_trace_id,
            parent_trace_id=parent_trace_id or self.trace_id,
            original_trace_id=self.original_trace_id or self.trace_id,
            replay_count=replay_count if replay_count is not None else self.replay_count + 1,
            status=status,
            created_at=now,
            updated_at=now,
            error_code=None,
            error_details=None,
            status_message=None,
            business_metadata=self.sanitize_metadata_copy(self.business_metadata),
        )
        cloned.clear_domain_events()
        cloned.clear_trace_events()
        return cloned

    def clone_for_transform_retry(
        self,
        new_id: str,
        new_trace_id: str,
        *,
        parent_trace_id: str | None = None,
        replay_count: int | None = None,
    ) -> BusinessJson:
        """Clone an outbound BusinessJson record to retry transformation into Bots AST & EDI."""
        return self._clone_for_retry(
            new_id,
            new_trace_id,
            status=MessageStatus.RECEIVED,
            parent_trace_id=parent_trace_id,
            replay_count=replay_count,
        )

    def clone_for_delivery_retry(
        self,
        new_id: str,
        new_trace_id: str,
        *,
        parent_trace_id: str | None = None,
        replay_count: int | None = None,
    ) -> BusinessJson:
        """Clone an inbound/outbound BusinessJson record alongside delivery stage replay."""
        return self._clone_for_retry(
            new_id,
            new_trace_id,
            status=MessageStatus.PENDING_DELIVERY,
            parent_trace_id=parent_trace_id,
            replay_count=replay_count,
        )

    def apply_modified_content(
        self,
        *,
        document_type: str,
        schema_version: str,
        standard: str | None,
        transaction_type: str | None,
        business_metadata: JsonDict | None,
        payload: JsonDict,
    ) -> None:
        """Apply operator-edited canonical content onto a fresh retry clone."""
        self.status = MessageStatus.RECEIVED
        self.document_type = document_type
        self.schema_version = schema_version
        self.standard = standard
        self.transaction_type = transaction_type
        self.business_metadata = self.sanitize_metadata_copy(business_metadata)
        self.payload = payload
        self.error_code = None
        self.error_details = None
        self.status_message = None
        self.updated_at = datetime.now(UTC)

    def clone_with_modified_payload(
        self,
        *,
        new_id: str,
        new_trace_id: str,
        parsed_payload: JsonDict,
        actor: str,
        parent_trace_id: str | None = None,
        replay_count: int | None = None,
    ) -> Result[BusinessJson, InvalidPayloadEdiError]:
        """Clone an outbound BusinessJson row with operator-edited canonical payload."""
        if self.direction != EdiDirection.OUTBOUND:
            return Result.fail(
                InvalidPayloadEdiError.with_message(
                    "Canonical Business JSON edit-and-replay is supported strictly for OUTBOUND transactions.",
                    details={"trace_id": self.trace_id, "direction": self.direction.value},
                )
            )

        effective_parent = parent_trace_id or self.trace_id
        effective_replay_count = replay_count if replay_count is not None else self.replay_count + 1
        root_trace_id = self.original_trace_id or self.trace_id
        cloned = BusinessJson(
            id=new_id,
            tenant_id=self.tenant_id,
            trace_id=new_trace_id,
            parent_trace_id=effective_parent,
            original_trace_id=root_trace_id,
            replay_count=effective_replay_count,
            direction=self.direction,
            doc_index=self.doc_index,
            document_type=self.document_type,
            schema_version=self.schema_version,
            status=MessageStatus.RECEIVED,
            trading_partner_id=self.trading_partner_id,
            partner_account_id=self.partner_account_id,
            account_id=self.account_id,
            account_name=self.account_name,
            transaction_type=self.transaction_type,
            standard=self.standard,
            business_metadata=self.sanitize_metadata_copy(self.business_metadata),
            payload=parsed_payload,
        )
        cloned.request_transformation(
            trading_partner_id=cloned.trading_partner_id,
            source_format=OutboundPayloadFormat.BUSINESS_JSON.value,
        )
        self.record_replay_requested(
            checkpoint=ReplayCheckpoint.TRANSFORM,
            mode=ReplayMode.MODIFIED,
            new_trace_id=new_trace_id,
            actor=actor,
        )
        cloned.record_received(
            actor=actor,
            replay_mode=ReplayMode.MODIFIED.value,
            checkpoint=ReplayCheckpoint.TRANSFORM.value,
            parent_trace_id=effective_parent,
            original_trace_id=root_trace_id,
        )
        return Result.ok(cloned)
