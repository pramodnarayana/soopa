"""Webhook Payload Selector choosing EDI JSON vs Canonical Business JSON rows."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from seedwork.domain.exceptions import ErrorCode

from edi.core.pipeline.delivery.base import TerminalDeliveryError
from edi.domain.exceptions import EdiErrorCode
from edi.domain.routing.enums import WebhookPayloadFormat
from edi.domain.transaction.enums import MessageStatus
from edi.domain.types import JsonDict
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

__all__ = ["SelectedWebhookPayloads", "WebhookPayloadSelector"]


class _JsonStageRecordProtocol(Protocol):
    @property
    def standard(self) -> str | None: ...
    @property
    def trading_partner_id(self) -> str | None: ...
    @property
    def account_id(self) -> str | None: ...
    @property
    def account_name(self) -> str | None: ...


@dataclass(frozen=True, kw_only=True)
class SelectedWebhookPayloads:
    """Resolved webhook transaction list and envelope metadata for HTTP delivery."""

    payload_format: WebhookPayloadFormat
    standard: str
    trading_partner_id: str | None
    account_id: str | None
    account_name: str | None
    transactions: list[JsonDict]


def _extract_shared_context(
    records: Sequence[_JsonStageRecordProtocol],
) -> tuple[str, str | None, str | None, str | None]:
    standard = records[0].standard or "Unknown"
    partner_id = records[0].trading_partner_id
    distinct_account_ids = {r.account_id for r in records if r.account_id}
    account_id = next(iter(distinct_account_ids)) if len(distinct_account_ids) == 1 else None
    account_name = (
        next((r.account_name for r in records if r.account_name), None)
        if account_id is not None
        else None
    )
    return standard, partner_id, account_id, account_name


class WebhookPayloadSelector:
    """Selects EDI JSON (active default) or Canonical Business JSON for Webhook delivery."""

    async def select(
        self,
        *,
        uow: DataPlaneUnitOfWorkPort,
        trace_id: str,
        tenant_id: str,
        payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON,
    ) -> SelectedWebhookPayloads:
        if payload_format == WebhookPayloadFormat.BUSINESS_JSON:
            return await self._select_business_json(uow=uow, trace_id=trace_id, tenant_id=tenant_id)
        return await self._select_edi_json(uow=uow, trace_id=trace_id, tenant_id=tenant_id)

    @staticmethod
    async def _select_edi_json(
        *,
        uow: DataPlaneUnitOfWorkPort,
        trace_id: str,
        tenant_id: str,
    ) -> SelectedWebhookPayloads:
        edi_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(trace_id, tenant_id)
        if not edi_jsons:
            raise TerminalDeliveryError(
                message=f"No EDI JSONs found for webhook delivery of trace_id={trace_id}",
                code=ErrorCode.INVALID_PAYLOAD,
                details={"trace_id": trace_id},
            )
        standard, partner_id, account_id, account_name = _extract_shared_context(edi_jsons)
        transactions = [j.payload for j in edi_jsons if isinstance(j.payload, dict)]
        return SelectedWebhookPayloads(
            payload_format=WebhookPayloadFormat.EDI_JSON,
            standard=standard,
            trading_partner_id=partner_id,
            account_id=account_id,
            account_name=account_name,
            transactions=transactions,
        )

    @staticmethod
    async def _select_business_json(
        *,
        uow: DataPlaneUnitOfWorkPort,
        trace_id: str,
        tenant_id: str,
    ) -> SelectedWebhookPayloads:
        biz_jsons = await uow.business_jsons.get_by_trace_id(trace_id, tenant_id)
        if not biz_jsons:
            raise TerminalDeliveryError(
                message=(
                    f"Canonical Business JSON required by route is missing for trace_id={trace_id}"
                ),
                code=ErrorCode.INVALID_PAYLOAD,
                details={
                    "trace_id": trace_id,
                    "error_code": EdiErrorCode.CANONICAL_PAYLOAD_MISSING.value,
                },
            )

        failed = [b for b in biz_jsons if b.status == MessageStatus.FAILED or not b.payload]
        if failed:
            raise TerminalDeliveryError(
                message=(
                    f"Canonical Business JSON mapping failed or payload empty for trace_id={trace_id}"
                ),
                code=ErrorCode.INVALID_PAYLOAD,
                details={
                    "trace_id": trace_id,
                    "error_code": EdiErrorCode.CANONICAL_PAYLOAD_MISSING.value,
                },
            )

        standard, partner_id, account_id, account_name = _extract_shared_context(biz_jsons)
        transactions = [dict(b.payload) for b in biz_jsons if isinstance(b.payload, dict)]
        return SelectedWebhookPayloads(
            payload_format=WebhookPayloadFormat.BUSINESS_JSON,
            standard=standard.upper() if standard else standard,
            trading_partner_id=partner_id,
            account_id=account_id,
            account_name=account_name,
            transactions=transactions,
        )
