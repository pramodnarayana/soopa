"""Shared Protocol-typed explicit ORM-to-Domain mappers for Control Plane & Data Plane parity."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from seedwork.domain.types import JsonDict

from edi.adapters.outbound.database._content_rule_hydration import hydrate_content_match_rule
from edi.domain.enums import FunctionalAckMode
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.enums import EdiConnectionType, ProcessingMode, WebhookPayloadFormat
from edi.domain.routing.inbound_route import InboundRoute


class TradingPartnerRecordProtocol(Protocol):
    """Read-only structural contract satisfied by both CP & DP TradingPartner ORM models."""

    @property
    def id(self) -> str: ...
    @property
    def tenant_id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def status(self) -> str: ...
    @property
    def contact_name(self) -> str | None: ...
    @property
    def contact_email(self) -> str | None: ...
    @property
    def functional_ack_mode(self) -> str: ...
    @property
    def created_at(self) -> datetime: ...
    @property
    def updated_at(self) -> datetime: ...


class InboundRouteRecordProtocol(Protocol):
    """Read-only structural contract satisfied by both CP & DP InboundRoute ORM models."""

    @property
    def id(self) -> str: ...
    @property
    def tenant_id(self) -> str: ...
    @property
    def name(self) -> str | None: ...
    @property
    def isa_sender_id(self) -> str | None: ...
    @property
    def isa_receiver_id(self) -> str | None: ...
    @property
    def active(self) -> bool: ...
    @property
    def created_at(self) -> datetime: ...
    @property
    def updated_at(self) -> datetime: ...
    @property
    def trading_partner_id(self) -> str: ...
    @property
    def partner_account_id(self) -> str | None: ...
    @property
    def gs_sender_id(self) -> str | None: ...
    @property
    def gs_receiver_id(self) -> str | None: ...
    @property
    def transaction_type(self) -> str | None: ...
    @property
    def content_match_rule(self) -> JsonDict | None: ...
    @property
    def processing_mode(self) -> str | None: ...
    @property
    def webhook_id(self) -> str | None: ...
    @property
    def as2_connection_id(self) -> str | None: ...
    @property
    def sftp_connection_id(self) -> str | None: ...
    @property
    def connection_type(self) -> str | None: ...
    @property
    def functional_ack_mode(self) -> str | None: ...
    @property
    def webhook_payload_format(self) -> str | None: ...


def map_trading_partner_record(
    record: TradingPartnerRecordProtocol,
    *,
    deleted_at: datetime | None = None,
) -> TradingPartner:
    """Explicitly map an ORM TradingPartner row to the domain aggregate."""
    return TradingPartner(
        id=record.id,
        tenant_id=record.tenant_id,
        name=record.name,
        status=TradingPartnerStatus(record.status),
        contact_name=record.contact_name,
        contact_email=record.contact_email,
        functional_ack_mode=(
            FunctionalAckMode(record.functional_ack_mode)
            if record.functional_ack_mode
            else FunctionalAckMode.NONE
        ),
        created_at=record.created_at,
        updated_at=record.updated_at,
        deleted_at=deleted_at,
    )


def map_inbound_route_record(record: InboundRouteRecordProtocol) -> InboundRoute:
    """Explicitly map an ORM InboundRoute row to the domain aggregate."""
    return InboundRoute(
        id=record.id,
        tenant_id=record.tenant_id,
        name=record.name,
        isa_sender_id=record.isa_sender_id,
        isa_receiver_id=record.isa_receiver_id,
        active=record.active,
        created_at=record.created_at,
        updated_at=record.updated_at,
        trading_partner_id=record.trading_partner_id,
        partner_account_id=record.partner_account_id,
        gs_sender_id=record.gs_sender_id,
        gs_receiver_id=record.gs_receiver_id,
        transaction_type=record.transaction_type,
        content_match_rule=hydrate_content_match_rule(
            record.content_match_rule,
            route_id=record.id,
            tenant_id=record.tenant_id,
        ),
        processing_mode=ProcessingMode(record.processing_mode) if record.processing_mode else None,
        webhook_id=record.webhook_id,
        as2_connection_id=record.as2_connection_id,
        sftp_connection_id=record.sftp_connection_id,
        connection_type=EdiConnectionType(record.connection_type)
        if record.connection_type
        else None,
        functional_ack_mode=(
            FunctionalAckMode(record.functional_ack_mode) if record.functional_ack_mode else None
        ),
        webhook_payload_format=(
            WebhookPayloadFormat(record.webhook_payload_format)
            if record.webhook_payload_format
            else WebhookPayloadFormat.EDI_JSON
        ),
    )


__all__ = [
    "InboundRouteRecordProtocol",
    "TradingPartnerRecordProtocol",
    "map_inbound_route_record",
    "map_trading_partner_record",
]
