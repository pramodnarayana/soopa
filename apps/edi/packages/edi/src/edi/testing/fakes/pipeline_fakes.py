"""In-memory Data Plane & Pipeline test fakes matching V1 EDI & AS2 Ports."""

from __future__ import annotations

import base64
import hashlib
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

from database.outbox_serializer import serialize_domain_event
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_id
from strace.testing import InMemoryTraceRepository

from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import (
    PartnerAccountStatus,
    PartnerEnvironment,
    TradingPartnerStatus,
)
from edi.domain.partner.partner_account import PartnerAccount
from edi.domain.partner.sftp.connection import SftpConnection
from edi.domain.partner.trading_partner import TradingPartner
from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.content_match_rule import (
    ContentMatchRule,
    JsonPathRule,
    SegmentQualifierRule,
    parse_content_match_rule,
)
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.domain.routing.enums import (
    EdiConnectionType,
    EdiDirection,
    EdiEnvelopeStandard,
    EdiUsageIndicator,
    FunctionalAckMode,
    ProcessingMode,
    WebhookPayloadFormat,
)
from edi.domain.routing.inbound_resolution import (
    InboundRouteCandidate,
    InboundRouteResolution,
    InboundRouteResolutionStatus,
    resolve_inbound_route_candidates,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute, select_outbound_route
from edi.domain.routing.webhook import Webhook
from edi.domain.transaction.ack_receipt import AckReceipt, AckReceiptStatus
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.dashboard import (
    UNKNOWN_TRANSACTION_TYPE,
    DashboardKpis,
    DocumentTypeBreakdownItem,
    StageFailureBreakdown,
    TransactionDashboardCriteria,
    TransactionDashboardSummary,
    VolumeSeriesBucket,
    compute_success_rate_pct,
    fold_bucket_document_types,
    get_bucket_step,
    truncate_to_utc_bucket,
)
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus
from edi.domain.transaction.functional_ack_parser import outbound_message_matches_ack
from edi.domain.transaction.gateway_receipt import ApiGatewayReceipt
from edi.domain.transaction.summary import (
    SUCCEEDED_OVERALL_STATUSES,
    TransactionListCriteria,
    TransactionOverallStatus,
    TransactionPage,
    TransactionStageName,
    TransactionSummary,
)
from edi.ports.outbound.ack_receipt_repository import AckReceiptRepositoryPort
from edi.ports.outbound.api_gateway_repository import ApiGatewayRepositoryPort
from edi.ports.outbound.storage_port import StoragePort
from edi.ports.outbound.transaction_query_repository import TransactionQueryRepositoryPort
from edi.ports.outbound.transformer_port import ParsedEdiMessage, TransformerPort

if TYPE_CHECKING:
    from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders


def _opt_str(val: object) -> str | None:
    return None if val is None else str(val)


def _opt_datetime(val: object) -> datetime | None:
    return val if isinstance(val, datetime) else None


def _req_datetime(val: object, fallback: datetime) -> datetime:
    return val if isinstance(val, datetime) else fallback


def _coerce_direction(val: object, default: EdiDirection = EdiDirection.INBOUND) -> EdiDirection:
    if isinstance(val, EdiDirection):
        return val
    if isinstance(val, str) and val:
        return EdiDirection(val)
    return default


def _coerce_status(val: object, default: MessageStatus = MessageStatus.RECEIVED) -> MessageStatus:
    if isinstance(val, MessageStatus):
        return val
    if isinstance(val, str) and val:
        return MessageStatus(val)
    return default


def _edi_json_from_dict(data: dict[str, object] | None) -> EdiJson | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_replay = data.get("replay_count", 0)
    raw_meta = data.get("business_metadata")
    raw_err_details = data.get("error_details")
    return EdiJson(
        id=str(data.get("id") or generate_id(SystemIdPrefix.GENERIC)),
        trace_id=str(data.get("trace_id") or ""),
        tenant_id=str(data["tenant_id"]) if data.get("tenant_id") is not None else "",
        direction=_coerce_direction(data.get("direction"), EdiDirection.INBOUND),
        status=_coerce_status(data.get("status"), MessageStatus.PENDING),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        status_message=_opt_str(data.get("status_message")),
        error_code=_opt_str(data.get("error_code")),
        error_details=cast(JsonDict, dict(raw_err_details))
        if isinstance(raw_err_details, dict)
        else None,
        replay_count=raw_replay if isinstance(raw_replay, int) else 0,
        parent_trace_id=_opt_str(data.get("parent_trace_id")),
        original_trace_id=_opt_str(data.get("original_trace_id")),
        trading_partner_id=_opt_str(data.get("trading_partner_id")),
        partner_account_id=_opt_str(data.get("partner_account_id")),
        account_id=_opt_str(data.get("account_id")),
        account_name=_opt_str(data.get("account_name")),
        transaction_type=_opt_str(data.get("transaction_type")),
        standard=_opt_str(data.get("standard")),
        business_metadata=cast(dict[str, JsonValue], dict(raw_meta))
        if isinstance(raw_meta, dict)
        else None,
        payload=cast(JsonValue, data.get("payload")),
        storage_uri=_opt_str(data.get("storage_uri")),
    )


def _edi_message_from_dict(data: dict[str, object] | None) -> EdiMessage | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_replay = data.get("replay_count", 0)
    raw_size = data.get("file_size_bytes")
    raw_headers = data.get("headers")
    raw_err_details = data.get("error_details")
    return EdiMessage(
        id=str(data.get("id") or generate_id(SystemIdPrefix.GENERIC)),
        trace_id=str(data.get("trace_id") or ""),
        tenant_id=str(data["tenant_id"]) if data.get("tenant_id") is not None else "",
        direction=_coerce_direction(data.get("direction"), EdiDirection.INBOUND),
        status=_coerce_status(data.get("status"), MessageStatus.RECEIVED),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        status_message=_opt_str(data.get("status_message")),
        error_code=_opt_str(data.get("error_code")),
        error_details=cast(JsonDict, dict(raw_err_details))
        if isinstance(raw_err_details, dict)
        else None,
        replay_count=raw_replay if isinstance(raw_replay, int) else 0,
        parent_trace_id=_opt_str(data.get("parent_trace_id")),
        original_trace_id=_opt_str(data.get("original_trace_id")),
        format_standard=_opt_str(data.get("format_standard")),
        transaction_type=_opt_str(data.get("transaction_type")),
        connection_type=_opt_str(data.get("connection_type")),
        sender_id=_opt_str(data.get("sender_id")),
        receiver_id=_opt_str(data.get("receiver_id")),
        gs_sender_id=_opt_str(data.get("gs_sender_id")),
        gs_receiver_id=_opt_str(data.get("gs_receiver_id")),
        trading_partner_id=_opt_str(data.get("trading_partner_id")),
        as2_connection_id=_opt_str(data.get("as2_connection_id")),
        as2_sender_id=_opt_str(data.get("as2_sender_id")),
        as2_receiver_id=_opt_str(data.get("as2_receiver_id")),
        message_id=_opt_str(data.get("message_id")),
        mdn_id=_opt_str(data.get("mdn_id")),
        mdn_mode=_opt_str(data.get("mdn_mode")),
        mdn_response=_opt_str(data.get("mdn_response")),
        file_name=_opt_str(data.get("file_name")),
        content_type=_opt_str(data.get("content_type")),
        signature_algorithm=_opt_str(data.get("signature_algorithm")),
        encryption_algorithm=_opt_str(data.get("encryption_algorithm")),
        state=_opt_str(data.get("state")),
        msg_headers=_opt_str(data.get("msg_headers")),
        edi_data=_opt_str(data.get("edi_data")),
        response=_opt_str(data.get("response")),
        headers=cast(dict[str, JsonValue], dict(raw_headers))
        if isinstance(raw_headers, dict)
        else None,
        storage_uri=_opt_str(data.get("storage_uri")),
        interchange_control_no=_opt_str(data.get("interchange_control_no")),
        envelope_version=_opt_str(data.get("envelope_version")),
        usage_indicator=_opt_str(data.get("usage_indicator")),
        file_size_bytes=raw_size if isinstance(raw_size, int) else None,
    )


def _edi_envelope_from_dict(data: dict[str, object] | None) -> EdiEnvelope | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_standard = str(data.get("standard") or EdiEnvelopeStandard.X12.value).strip().upper()
    std = EdiEnvelopeStandard(raw_standard)
    raw_usage = (
        str(data.get("usage_indicator") or EdiUsageIndicator.PRODUCTION.value).strip().upper()
    )
    usage = EdiUsageIndicator(raw_usage)
    default_qual = "14" if std == EdiEnvelopeStandard.EDIFACT else "ZZ"
    default_ver = "D96A" if std == EdiEnvelopeStandard.EDIFACT else "005010"
    return EdiEnvelope(
        id=str(data.get("id") or "edi_env_fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        trading_partner_id=str(data.get("trading_partner_id") or ""),
        name=str(data.get("name") or "Envelope"),
        standard=std,
        version=str(data.get("version") or default_ver),
        usage_indicator=usage,
        interchange_sender_qualifier=str(data.get("interchange_sender_qualifier") or default_qual),
        interchange_sender_id=str(data.get("interchange_sender_id") or ""),
        interchange_receiver_qualifier=str(
            data.get("interchange_receiver_qualifier") or default_qual
        ),
        interchange_receiver_id=str(data.get("interchange_receiver_id") or ""),
        gs_sender_id=_opt_str(data.get("gs_sender_id")),
        gs_receiver_id=_opt_str(data.get("gs_receiver_id")),
        syntax_identifier=_opt_str(data.get("syntax_identifier")),
        segment_terminator=_opt_str(data.get("segment_terminator")),
        element_separator=_opt_str(data.get("element_separator")),
        subelement_separator=_opt_str(data.get("subelement_separator")),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
    )


def _local_as2_profile_from_dict(data: dict[str, object] | None) -> LocalAs2Profile | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_env = data.get("environment", "PROD")
    return LocalAs2Profile(
        id=str(data.get("id") or "lap-fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        name=str(data.get("name") or "Local AS2"),
        as2_id=str(data.get("as2_id") or ""),
        environment=PartnerEnvironment(str(raw_env)),
        is_default=bool(data.get("is_default", True)),
        public_cert_pem=str(data.get("public_cert_pem") or ""),
        private_key_vault_ref=str(data.get("private_key_vault_ref") or ""),
        prev_public_cert_pem=_opt_str(data.get("prev_public_cert_pem")),
        prev_private_key_vault_ref=_opt_str(data.get("prev_private_key_vault_ref")),
        active=bool(data.get("active", True)),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
    )


def _trading_partner_from_dict(data: dict[str, object] | None) -> TradingPartner | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_status = data.get("status", "ACTIVE")
    raw_ack = _opt_str(data.get("functional_ack_mode"))
    return TradingPartner(
        id=str(data.get("id") or "tp-fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        name=str(data.get("name") or ""),
        status=TradingPartnerStatus(str(raw_status)),
        contact_name=_opt_str(data.get("contact_name")),
        contact_email=_opt_str(data.get("contact_email")),
        functional_ack_mode=(FunctionalAckMode(raw_ack) if raw_ack else FunctionalAckMode.NONE),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        deleted_at=_opt_datetime(data.get("deleted_at")),
    )


def _as2_connection_from_dict(data: dict[str, object] | None) -> As2Connection | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_env = data.get("environment", "PROD")
    return As2Connection(
        id=str(data.get("id") or "as2c-fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        trading_partner_id=str(data.get("trading_partner_id") or ""),
        local_profile_id=str(data.get("local_profile_id") or ""),
        name=str(data.get("name") or ""),
        environment=PartnerEnvironment(str(raw_env)),
        remote_as2_id=str(data.get("remote_as2_id") or ""),
        remote_url=str(data.get("remote_url") or ""),
        remote_signing_cert_pem=_opt_str(data.get("remote_signing_cert_pem")),
        prev_remote_signing_cert_pem=_opt_str(data.get("prev_remote_signing_cert_pem")),
        remote_encryption_cert_pem=_opt_str(data.get("remote_encryption_cert_pem")),
        prev_remote_encryption_cert_pem=_opt_str(data.get("prev_remote_encryption_cert_pem")),
        encryption_algorithm=str(data.get("encryption_algorithm") or "AES256"),
        signature_algorithm=str(data.get("signature_algorithm") or "SHA256"),
        mdn_mode=str(data.get("mdn_mode") or "SYNC"),
        mdn_signing_algorithm=str(data.get("mdn_signing_algorithm") or "SHA256"),
        async_mdn_url=_opt_str(data.get("async_mdn_url")),
        compression_enabled=bool(data.get("compression_enabled", False)),
        require_signed_inbound=bool(data.get("require_signed_inbound", True)),
        require_encrypted_inbound=bool(data.get("require_encrypted_inbound", True)),
        outbound_auth_vault_ref=_opt_str(data.get("outbound_auth_vault_ref")),
        active=bool(data.get("active", True)),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
    )


def _sftp_connection_from_dict(data: dict[str, object] | None) -> SftpConnection | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_port = data.get("port", 22)
    port = int(raw_port) if isinstance(raw_port, (int, str)) else 22
    raw_pwd = (
        data.get("password_encrypted") if "password_encrypted" in data else data.get("password")
    )
    raw_env = data.get("environment", "PROD")
    return SftpConnection(
        id=str(data.get("id") or "sftpc-fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        trading_partner_id=str(data.get("trading_partner_id") or ""),
        name=str(data.get("name") or ""),
        environment=PartnerEnvironment(str(raw_env)),
        host=str(data.get("host") or ""),
        port=port,
        username=str(data.get("username") or ""),
        active=bool(data.get("active", True)),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        host_key=_opt_str(data.get("host_key")),
        inbound_remote_path=_opt_str(data.get("inbound_remote_path")),
        outbound_remote_path=_opt_str(data.get("outbound_remote_path")),
        password_encrypted=_opt_str(raw_pwd),
        credentials_vault_ref=_opt_str(data.get("credentials_vault_ref")),
        deleted_at=_opt_datetime(data.get("deleted_at")),
    )


def _webhook_from_dict(data: dict[str, object] | None) -> Webhook | None:
    if not data:
        return None
    now = datetime.now(UTC)
    return Webhook(
        id=str(data.get("id") or "wh-fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        name=str(data.get("name") or ""),
        url=str(data.get("url") or ""),
        active=bool(data.get("active", True)),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        auth_header_vault_ref=_opt_str(data.get("auth_header_vault_ref")),
    )


def _parse_fake_content_rule(raw_rule: object) -> ContentMatchRule | None:
    if isinstance(raw_rule, (SegmentQualifierRule, JsonPathRule)):
        return raw_rule
    if isinstance(raw_rule, dict):
        res = parse_content_match_rule(cast(JsonDict, raw_rule))
        if res.is_ok:
            return res.unwrap()
    return None


def _inbound_route_from_dict(data: dict[str, object] | None) -> InboundRoute | None:
    if not data:
        return None
    now = datetime.now(UTC).replace(tzinfo=None)
    raw_mode = data.get("processing_mode")
    raw_conn = data.get("connection_type")
    raw_dir = data.get("direction")
    return InboundRoute(
        id=str(data.get("id") or "route-fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        name=_opt_str(data.get("name")),
        isa_sender_id=_opt_str(data.get("isa_sender_id")),
        isa_receiver_id=_opt_str(data.get("isa_receiver_id")),
        active=bool(data.get("active", True)),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        trading_partner_id=str(data.get("trading_partner_id") or ""),
        partner_account_id=_opt_str(data.get("partner_account_id")),
        gs_sender_id=_opt_str(data.get("gs_sender_id")),
        gs_receiver_id=_opt_str(data.get("gs_receiver_id")),
        transaction_type=_opt_str(data.get("transaction_type")),
        content_match_rule=_parse_fake_content_rule(data.get("content_match_rule")),
        processing_mode=ProcessingMode(str(raw_mode)) if raw_mode else None,
        direction=EdiDirection(str(raw_dir)) if raw_dir else EdiDirection.INBOUND,
        webhook_id=_opt_str(data.get("webhook_id")),
        as2_connection_id=_opt_str(data.get("as2_connection_id")),
        sftp_connection_id=_opt_str(data.get("sftp_connection_id")),
        connection_type=EdiConnectionType(str(raw_conn)) if raw_conn else None,
        destination_name=_opt_str(data.get("destination_name")),
        functional_ack_mode=(
            FunctionalAckMode(str(data["functional_ack_mode"]))
            if _opt_str(data.get("functional_ack_mode"))
            else None
        ),
        webhook_payload_format=(
            WebhookPayloadFormat(str(data["webhook_payload_format"]))
            if _opt_str(data.get("webhook_payload_format"))
            else WebhookPayloadFormat.EDI_JSON
        ),
    )


def _outbound_route_from_dict(data: dict[str, object] | None) -> OutboundRoute | None:
    if not data:
        return None
    now = datetime.now(UTC).replace(tzinfo=None)
    raw_conn = data.get("connection_type")
    raw_dir = data.get("direction")
    return OutboundRoute(
        id=str(data.get("id") or "route-fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        trading_partner_id=str(data.get("trading_partner_id") or ""),
        partner_account_id=_opt_str(data.get("partner_account_id")),
        name=_opt_str(data.get("name")),
        transaction_type=str(data.get("transaction_type") or WILDCARD_TRANSACTION_TYPE),
        edi_envelope_id=_opt_str(data.get("edi_envelope_id")),
        active=bool(data.get("active", True)),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        direction=EdiDirection(str(raw_dir)) if raw_dir else EdiDirection.OUTBOUND,
        as2_connection_id=_opt_str(data.get("as2_connection_id")),
        sftp_connection_id=_opt_str(data.get("sftp_connection_id")),
        connection_type=EdiConnectionType(str(raw_conn)) if raw_conn else None,
        destination_name=_opt_str(data.get("destination_name")),
    )


def _partner_account_from_dict(data: dict[str, object] | None) -> PartnerAccount | None:
    if not data:
        return None
    now = datetime.now(UTC)
    raw_status = data.get("status", PartnerAccountStatus.ACTIVE.value)
    return PartnerAccount(
        id=str(data.get("id") or "edi_acct_fake"),
        tenant_id=str(data.get("tenant_id") or ""),
        trading_partner_id=str(data.get("trading_partner_id") or ""),
        account_id=str(data.get("account_id") or ""),
        name=str(data.get("name") or ""),
        status=PartnerAccountStatus(str(raw_status)),
        created_at=_req_datetime(data.get("created_at"), now),
        updated_at=_req_datetime(data.get("updated_at"), now),
        deleted_at=_opt_datetime(data.get("deleted_at")),
    )


class FakeOutboxPublisher:
    def __init__(self) -> None:
        self.published_events: list[EventEnvelope] = []

    async def publish(self, event: EventEnvelope) -> None:
        self.published_events.append(event)

    async def publish_batch(self, events: list[EventEnvelope]) -> list[str]:
        self.published_events.extend(events)
        return [str(env.id) for env in events]


class InMemoryStorageAdapter(StoragePort):
    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.upload_count = 0

    async def download(self, uri: str) -> bytes:
        if uri not in self.store:
            raise RuntimeError(f"URI not found in fake storage: {uri}")
        return self.store[uri]

    async def upload(self, payload: bytes, key_prefix: str, file_name: str) -> str:
        normalized_prefix = key_prefix.strip("/")
        uri = f"s3://fake-bucket/{normalized_prefix}/{file_name}"
        self.store[uri] = payload
        self.upload_count += 1
        return uri


class FakeTransformerAdapter(TransformerPort):
    def __init__(self) -> None:
        self.transform_edi_calls: list[dict[str, object]] = []
        self.transform_json_calls: list[dict[str, object]] = []
        self.fake_return_transactions: list[ParsedEdiMessage] | None = None

    async def transform_edi_to_json(
        self, payload: bytes, standard: str, transaction_type: str
    ) -> list[ParsedEdiMessage]:
        self.transform_edi_calls.append(
            {"payload": payload, "standard": standard, "transaction_type": transaction_type}
        )
        if self.fake_return_transactions is not None:
            return self.fake_return_transactions
        return [
            ParsedEdiMessage(
                transaction_type=transaction_type,
                isa_sender_id="FAKE_ISA_SENDER",
                isa_receiver_id="FAKE_ISA_RECEIVER",
                gs_sender_id="FAKE_GS_SENDER",
                gs_receiver_id="FAKE_GS_RECEIVER",
                control_number="FAKE_1234",
                payload={"fake": "json", "from": standard, "type": transaction_type},
            )
        ]

    async def transform_json_to_edi(
        self,
        payload: dict[str, JsonValue] | list[dict[str, JsonValue]],
        standard: str,
        transaction_type: str,
        edi_headers: EdiEnvelopeHeaders,
    ) -> bytes:
        _ = edi_headers
        self.transform_json_calls.append(
            {"payload": payload, "standard": standard, "transaction_type": transaction_type}
        )
        return b"FAKE*EDI*DATA~"


class InMemoryRepositoryAdapter:
    def __init__(self) -> None:
        self.edi_messages: dict[str, dict[str, object]] = {}
        self.edi_json: dict[str, dict[str, object]] = {}
        self.business_json: dict[str, BusinessJson] = {}
        self.outbound_routes: dict[str, dict[str, object]] = {}
        self.edi_envelopes: dict[str, dict[str, object]] = {}
        self.outbox: list[dict[str, object]] = []
        self.routes: list[dict[str, object]] = []
        self.webhooks: dict[str, dict[str, object]] = {}
        self.local_as2_profiles: dict[str, dict[str, object]] = {}
        self.trading_partners: dict[str, dict[str, object]] = {}
        self.partner_accounts: dict[str, dict[str, object]] = {}
        self.as2_connections: dict[str, dict[str, object]] = {}
        self.sftp_connections: dict[str, dict[str, object]] = {}
        self.outbox_repo: FakeDataPlaneOutboxRepository | None = None
        self.trace_repo: InMemoryTraceRepository | None = None

    async def _persist_trace_events(self, aggregate: EdiMessage | EdiJson | BusinessJson) -> None:
        if self.trace_repo is not None and aggregate.trace_events:
            existing_ids = {ev.id for ev in self.trace_repo.events}
            new_events = [ev for ev in aggregate.trace_events if ev.id not in existing_ids]
            if new_events:
                await self.trace_repo.save_all_trace_events(new_events)
        aggregate.clear_trace_events()

    async def get_edi_json(self, trace_id: str, tenant_id: str | None = None) -> EdiJson | None:
        raw = self.edi_json.get(trace_id)
        if not raw:
            return None
        dto_data = dict(raw)
        if "edi_json" in dto_data:
            dto_data["payload"] = dto_data["edi_json"]
        model = _edi_json_from_dict(dto_data)
        if model is not None and tenant_id and model.tenant_id and model.tenant_id != tenant_id:
            return None
        return model

    async def get_edi_jsons_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[EdiJson]:
        model = await self.get_edi_json(trace_id, tenant_id=tenant_id)
        return [model] if model is not None else []

    async def list_by_tenant(self, tenant_id: str) -> list[EdiEnvelope]:
        out: list[EdiEnvelope] = []
        for raw in self.edi_envelopes.values():
            env = _edi_envelope_from_dict(raw)
            if env is not None and (not env.tenant_id or env.tenant_id == tenant_id):
                out.append(env)
        return out

    async def list_by_partner(self, tenant_id: str, trading_partner_id: str) -> list[EdiEnvelope]:
        out: list[EdiEnvelope] = []
        for raw in self.edi_envelopes.values():
            env = _edi_envelope_from_dict(raw)
            if (
                env is not None
                and env.trading_partner_id == trading_partner_id
                and (not env.tenant_id or env.tenant_id == tenant_id)
            ):
                out.append(env)
        return out

    async def update_edi_json_routing_metadata(
        self,
        trace_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        account_id: str | None = None,
        account_name: str | None = None,
        standard: str | None = None,
        doc_index: int | None = None,
        record_id: str | None = None,
    ) -> None:
        _ = (doc_index, record_id)
        if trace_id in self.edi_json:
            target = self.edi_json[trace_id]
            if trading_partner_id is not None:
                target["trading_partner_id"] = trading_partner_id
            if partner_account_id is not None:
                target["partner_account_id"] = partner_account_id
            if account_id is not None:
                target["account_id"] = account_id
            if account_name is not None:
                target["account_name"] = account_name
            if standard is not None:
                target["standard"] = standard

    async def update_edi_json_status(self, trace_id: str, status: MessageStatus) -> None:
        if trace_id in self.edi_json:
            self.edi_json[trace_id]["status"] = status.value

    async def update_edi_message_metadata(
        self,
        trace_id: str,
        gs_sender_id: str,
        gs_receiver_id: str,
        transaction_type: str | None = None,
    ) -> None:
        if trace_id in self.edi_messages:
            self.edi_messages[trace_id]["gs_sender_id"] = gs_sender_id
            self.edi_messages[trace_id]["gs_receiver_id"] = gs_receiver_id
            self.edi_messages[trace_id]["transaction_type"] = transaction_type

    async def flush_events(
        self, aggregate: EdiMessage | EdiJson | BusinessJson
    ) -> list[EventEnvelope]:
        envelopes = []
        for event in aggregate.domain_events:
            payload_json = serialize_domain_event(event)
            if self.outbox_repo:
                envelope = await self.outbox_repo.append_event(
                    tenant_id=aggregate.tenant_id or "",
                    event_type=event.__class__.__name__,
                    payload=payload_json,
                    idempotency_key=event.idempotency_key,
                )
                if envelope:
                    envelopes.append(envelope)
        await self._persist_trace_events(aggregate)
        aggregate.clear_domain_events()
        return envelopes

    async def update_outbound_delivery_metadata(self, aggregate: EdiMessage) -> None:
        trace_id = aggregate.trace_id
        if trace_id in self.edi_messages:
            self.edi_messages[trace_id]["status"] = aggregate.status
            self.edi_messages[trace_id]["connection_type"] = aggregate.connection_type
            self.edi_messages[trace_id]["trading_partner_id"] = aggregate.trading_partner_id
            self.edi_messages[trace_id]["as2_connection_id"] = aggregate.as2_connection_id
            self.edi_messages[trace_id]["envelope_version"] = aggregate.envelope_version
            self.edi_messages[trace_id]["usage_indicator"] = aggregate.usage_indicator
            self.edi_messages[trace_id]["interchange_control_no"] = aggregate.interchange_control_no
            self.edi_messages[trace_id]["error_code"] = aggregate.error_code
            self.edi_messages[trace_id]["status_message"] = aggregate.status_message
            self.edi_messages[trace_id]["error_details"] = aggregate.error_details

    async def save(
        self, aggregate: EdiMessage | InboundRoute | OutboundRoute | TradingPartner
    ) -> list[EventEnvelope]:
        if isinstance(aggregate, TradingPartner):
            self.trading_partners[aggregate.id] = {
                "id": aggregate.id,
                "tenant_id": aggregate.tenant_id,
                "name": aggregate.name,
                "status": aggregate.status.value,
                "contact_name": aggregate.contact_name,
                "contact_email": aggregate.contact_email,
                "functional_ack_mode": aggregate.functional_ack_mode.value,
                "created_at": aggregate.created_at,
                "updated_at": aggregate.updated_at,
                "deleted_at": aggregate.deleted_at,
            }
            aggregate.clear_domain_events()
            return []
        if isinstance(aggregate, InboundRoute):
            route_dict: dict[str, object] = {
                "id": aggregate.id,
                "tenant_id": aggregate.tenant_id,
                "trading_partner_id": aggregate.trading_partner_id,
                "partner_account_id": aggregate.partner_account_id,
                "name": aggregate.name,
                "direction": "INBOUND",
                "isa_sender_id": aggregate.isa_sender_id,
                "isa_receiver_id": aggregate.isa_receiver_id,
                "gs_sender_id": aggregate.gs_sender_id,
                "gs_receiver_id": aggregate.gs_receiver_id,
                "transaction_type": aggregate.transaction_type,
                "content_match_rule": aggregate.content_match_rule,
                "processing_mode": aggregate.processing_mode.value
                if aggregate.processing_mode
                else None,
                "webhook_id": aggregate.webhook_id,
                "as2_connection_id": aggregate.as2_connection_id,
                "sftp_connection_id": aggregate.sftp_connection_id,
                "connection_type": aggregate.connection_type.value
                if aggregate.connection_type
                else None,
                "destination_name": aggregate.destination_name,
                "functional_ack_mode": (
                    aggregate.functional_ack_mode.value
                    if aggregate.functional_ack_mode is not None
                    else None
                ),
                "webhook_payload_format": aggregate.webhook_payload_format.value,
                "active": aggregate.active,
                "created_at": aggregate.created_at,
                "updated_at": aggregate.updated_at,
            }
            self.routes = [r for r in self.routes if r.get("id") != aggregate.id]
            self.routes.append(route_dict)
            aggregate.clear_domain_events()
            return []
        if isinstance(aggregate, OutboundRoute):
            out_dict: dict[str, object] = {
                "id": aggregate.id,
                "tenant_id": aggregate.tenant_id,
                "trading_partner_id": aggregate.trading_partner_id,
                "partner_account_id": aggregate.partner_account_id,
                "name": aggregate.name,
                "direction": "OUTBOUND",
                "transaction_type": aggregate.transaction_type,
                "edi_envelope_id": aggregate.edi_envelope_id,
                "as2_connection_id": aggregate.as2_connection_id,
                "sftp_connection_id": aggregate.sftp_connection_id,
                "connection_type": aggregate.connection_type.value
                if aggregate.connection_type
                else None,
                "destination_name": aggregate.destination_name,
                "active": aggregate.active,
                "created_at": aggregate.created_at,
                "updated_at": aggregate.updated_at,
            }
            self.routes = [r for r in self.routes if r.get("id") != aggregate.id]
            self.routes.append(out_dict)
            aggregate.clear_domain_events()
            return []

        trace_id = aggregate.trace_id or str(uuid.uuid4())
        aggregate.trace_id = trace_id
        msg = self.edi_messages.setdefault(trace_id, {})
        msg["id"] = str(aggregate.id) if aggregate.id else str(uuid.uuid4())
        msg["trace_id"] = trace_id
        msg["tenant_id"] = aggregate.tenant_id
        msg["parent_trace_id"] = aggregate.parent_trace_id
        msg["original_trace_id"] = aggregate.original_trace_id
        msg["interchange_control_no"] = aggregate.interchange_control_no
        msg["direction"] = aggregate.direction.value if aggregate.direction else None
        msg["status"] = aggregate.status.value if aggregate.status else None
        msg["format_standard"] = aggregate.format_standard
        msg["transaction_type"] = aggregate.transaction_type
        msg["connection_type"] = aggregate.connection_type
        msg["sender_id"] = aggregate.sender_id
        msg["receiver_id"] = aggregate.receiver_id
        msg["gs_sender_id"] = aggregate.gs_sender_id
        msg["gs_receiver_id"] = aggregate.gs_receiver_id
        msg["edi_data"] = aggregate.edi_data
        msg["trading_partner_id"] = aggregate.trading_partner_id
        msg["as2_connection_id"] = aggregate.as2_connection_id
        msg["storage_uri"] = aggregate.storage_uri
        msg["envelope_version"] = aggregate.envelope_version
        msg["usage_indicator"] = aggregate.usage_indicator
        msg["status_message"] = aggregate.status_message
        msg["error_code"] = aggregate.error_code
        msg["error_details"] = aggregate.error_details

        for event in aggregate.domain_events:
            event_type = event.event_name
            payload = serialize_domain_event(event)
            if self.outbox_repo:
                await self.outbox_repo.append_event(
                    event_type=event_type,
                    payload=payload,
                    idempotency_key=event.idempotency_key,
                    tenant_id=aggregate.tenant_id,
                )
            else:
                self.outbox.append(
                    {
                        "idempotency_key": event.idempotency_key,
                        "event_type": event_type,
                        "payload": payload,
                    }
                )
        await self._persist_trace_events(aggregate)
        aggregate.clear_domain_events()
        return []

    async def save_events_for(self, aggregate: EdiMessage | EdiJson | BusinessJson) -> None:
        for event in aggregate.domain_events:
            event_type = event.event_name
            payload = serialize_domain_event(event)
            if self.outbox_repo:
                await self.outbox_repo.append_event(
                    event_type=event_type,
                    payload=payload,
                    idempotency_key=event.idempotency_key,
                    tenant_id=aggregate.tenant_id,
                )
            else:
                self.outbox.append(
                    {
                        "idempotency_key": event.idempotency_key,
                        "event_type": event_type,
                        "payload": payload,
                    }
                )
        await self._persist_trace_events(aggregate)
        aggregate.clear_domain_events()

    async def save_json(self, aggregate: EdiJson) -> list[EventEnvelope]:
        trace_id = aggregate.trace_id or str(uuid.uuid4())
        aggregate.trace_id = trace_id
        record = self.edi_json.setdefault(trace_id, {})
        record["id"] = str(aggregate.id) if aggregate.id else str(uuid.uuid4())
        record["trace_id"] = trace_id
        record["tenant_id"] = aggregate.tenant_id
        record["direction"] = aggregate.direction.value if aggregate.direction else None
        record["status"] = aggregate.status.value if aggregate.status else None
        record["trading_partner_id"] = aggregate.trading_partner_id
        record["partner_account_id"] = aggregate.partner_account_id
        record["account_id"] = aggregate.account_id
        record["account_name"] = aggregate.account_name
        record["transaction_type"] = aggregate.transaction_type
        record["standard"] = aggregate.standard
        record["business_metadata"] = aggregate.business_metadata
        record["payload"] = aggregate.payload

        for event in aggregate.domain_events:
            event_type = event.event_name
            payload = serialize_domain_event(event)
            if self.outbox_repo:
                await self.outbox_repo.append_event(
                    event_type=event_type,
                    payload=payload,
                    idempotency_key=event.idempotency_key,
                    tenant_id=aggregate.tenant_id,
                )
            else:
                self.outbox.append(
                    {
                        "idempotency_key": event.idempotency_key,
                        "event_type": event_type,
                        "payload": payload,
                    }
                )
        await self._persist_trace_events(aggregate)
        aggregate.clear_domain_events()
        return []

    async def get_edi_message(
        self, trace_id: str, tenant_id: str | None = None
    ) -> EdiMessage | None:
        _ = tenant_id
        raw = self.edi_messages.get(trace_id)
        if not raw:
            return None
        msg = dict(raw)
        msg.setdefault("id", uuid.uuid4())
        msg.setdefault("tenant_id", "1")
        msg.setdefault("created_at", datetime.now(UTC))
        msg.setdefault("updated_at", datetime.now(UTC))
        msg.setdefault("status", MessageStatus.RECEIVED)
        if not msg.get("direction"):
            msg["direction"] = "INBOUND"
        try:
            uuid.UUID(str(msg.get("trace_id", trace_id)))
            msg["trace_id"] = str(msg.get("trace_id", trace_id))
        except ValueError:
            hashed = hashlib.md5(
                str(msg.get("trace_id", trace_id)).encode(), usedforsecurity=False
            ).hexdigest()
            msg["trace_id"] = str(uuid.UUID(hashed))
        return _edi_message_from_dict(msg)

    async def update_edi_message_status(self, trace_id: str, status: MessageStatus) -> None:
        if trace_id in self.edi_messages:
            self.edi_messages[trace_id]["status"] = status.value

    async def resolve_for_inbound(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRouteResolution:
        candidates = [
            InboundRouteCandidate(
                route_id=str(r.get("id") or f"route-{idx}"),
                tenant_id=str(r.get("tenant_id") or tenant_id),
                name=_opt_str(r.get("name")),
                active=bool(r.get("active", True)),
                trading_partner_id=str(r.get("trading_partner_id") or ""),
                partner_account_id=_opt_str(r.get("partner_account_id")),
                isa_sender_id=_opt_str(r.get("isa_sender_id")),
                isa_receiver_id=_opt_str(r.get("isa_receiver_id")),
                gs_sender_id=_opt_str(r.get("gs_sender_id")),
                gs_receiver_id=_opt_str(r.get("gs_receiver_id")),
                transaction_type=_opt_str(r.get("transaction_type")),
                content_match_rule=_parse_fake_content_rule(r.get("content_match_rule")),
            )
            for idx, r in enumerate(self.routes)
            if r.get("direction", "INBOUND") == "INBOUND" and r.get("tenant_id") == tenant_id
        ]
        return resolve_inbound_route_candidates(
            candidates,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            isa_sender=isa_sender_id,
            isa_receiver=isa_receiver_id,
            gs_sender=gs_sender_id,
            gs_receiver=gs_receiver_id,
            transaction_type=transaction_type,
            payload=payload,
        )

    async def list_inbound_routes(self, tenant_id: str) -> list[InboundRoute]:
        result: list[InboundRoute] = []
        for r in self.routes:
            if r.get("direction") == "OUTBOUND":
                continue
            if r.get("tenant_id") != tenant_id:
                continue
            route = _inbound_route_from_dict(r)
            if route is not None:
                result.append(route)
        return result

    async def get_inbound_route(
        self,
        isa_sender_id: str | None,
        isa_receiver_id: str | None,
        tenant_id: str,
        transaction_type: str | None = None,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRoute | None:
        res = await self.resolve_for_inbound(
            tenant_id,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            isa_sender_id=isa_sender_id,
            isa_receiver_id=isa_receiver_id,
            gs_sender_id=gs_sender_id,
            gs_receiver_id=gs_receiver_id,
            transaction_type=transaction_type,
            payload=payload,
        )
        if res.status != InboundRouteResolutionStatus.ACTIVE or not res.route_id:
            return None
        for idx, r in enumerate(self.routes):
            rid = str(r.get("id") or f"route-{idx}")
            if rid == res.route_id and r.get("tenant_id") == tenant_id:
                return _inbound_route_from_dict(r)
        return None

    async def get_inbound_route_by_id(self, tenant_id: str, route_id: str) -> InboundRoute | None:
        for r in self.routes:
            if (
                r.get("direction", "INBOUND") == "INBOUND"
                and r.get("tenant_id") == tenant_id
                and r.get("id") == route_id
            ):
                return _inbound_route_from_dict(r)
        return None

    async def get_outbound_route_by_trading_partner_id(
        self,
        tenant_id: str,
        trading_partner_id: str,
        *,
        transaction_type: str | None = None,
        partner_account_id: str | None = None,
    ) -> OutboundRoute | None:
        raw_candidates = [
            r
            for r in self.routes
            if r.get("direction") == "OUTBOUND"
            and r.get("tenant_id") == tenant_id
            and r.get("active", True) is True
            and (
                r.get("trading_partner_id") == trading_partner_id
                or r.get("sftp_connection_id") == trading_partner_id
                or r.get("as2_connection_id") == trading_partner_id
            )
        ]
        routes = [
            route for r in raw_candidates if (route := _outbound_route_from_dict(r)) is not None
        ]
        return select_outbound_route(
            routes,
            transaction_type=transaction_type,
            partner_account_id=partner_account_id,
        )

    async def get_webhook(self, tenant_id: str, partner_id: str) -> Webhook | None:
        _ = tenant_id
        return _webhook_from_dict(self.webhooks.get(partner_id))

    async def get_by_id(self, tenant_id: str, entity_id: str) -> object | None:
        _ = tenant_id
        if entity_id in self.edi_envelopes:
            return _edi_envelope_from_dict(self.edi_envelopes[entity_id])
        if entity_id in self.trading_partners:
            return _trading_partner_from_dict(self.trading_partners[entity_id])
        if entity_id in self.as2_connections:
            return _as2_connection_from_dict(self.as2_connections[entity_id])
        if entity_id in self.sftp_connections:
            return _sftp_connection_from_dict(self.sftp_connections[entity_id])
        if entity_id in self.local_as2_profiles:
            return _local_as2_profile_from_dict(self.local_as2_profiles[entity_id])
        return None

    async def get_with_local_profile(
        self, tenant_id: str, connection_id: str
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        _ = tenant_id
        raw_conn = self.as2_connections.get(connection_id)
        if not raw_conn:
            return None
        conn = _as2_connection_from_dict(raw_conn)
        if conn is None:
            return None
        raw_prof = self.local_as2_profiles.get(conn.local_profile_id)
        prof = _local_as2_profile_from_dict(raw_prof)
        if prof is None:
            return None
        return (conn, prof)

    async def get_by_as2_headers(
        self, *, tenant_id: str, local_as2_id: str, remote_as2_id: str
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        for raw_conn in self.as2_connections.values():
            conn = _as2_connection_from_dict(raw_conn)
            if conn is None or conn.tenant_id != tenant_id or not conn.active:
                continue
            if conn.remote_as2_id != remote_as2_id:
                continue
            partner = _trading_partner_from_dict(self.trading_partners.get(conn.trading_partner_id))
            if (
                partner is None
                or partner.tenant_id != tenant_id
                or partner.status != TradingPartnerStatus.ACTIVE
            ):
                continue
            prof = _local_as2_profile_from_dict(self.local_as2_profiles.get(conn.local_profile_id))
            if prof and prof.tenant_id == tenant_id and prof.active and prof.as2_id == local_as2_id:
                return (conn, prof)
        return None

    async def list_connections(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> list[As2Connection]:
        res: list[As2Connection] = []
        for raw in self.as2_connections.values():
            conn = _as2_connection_from_dict(raw)
            if (
                conn
                and conn.tenant_id == tenant_id
                and (trading_partner_id is None or conn.trading_partner_id == trading_partner_id)
            ):
                res.append(conn)
        return res


class FakeHttpDeliveryAdapter:
    def __init__(self, status_code: int = 200) -> None:
        self.delivered: list[dict[str, object]] = []
        self.status_code = status_code

    async def deliver(
        self,
        url: str,
        payload: bytes,
        auth_token: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[int, str]:
        self.delivered.append(
            {
                "url": url,
                "payload": payload,
                "auth_token": auth_token,
                "idempotency_key": idempotency_key,
            }
        )
        return self.status_code, "Fake response body"


class FakeSftpDeliveryAdapter:
    def __init__(self) -> None:
        self.delivered: list[dict[str, object]] = []
        self.raise_on_deliver = False

    async def deliver(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        host_key: str | None,
        client_key: str | None,
        remote_path: str,
        filename: str,
        payload: bytes,
    ) -> None:
        self.delivered.append(
            {
                "host": host,
                "port": port,
                "username": username,
                "password": password,
                "host_key": host_key,
                "client_key": client_key,
                "outbound_remote_path": remote_path,
                "inbound_remote_path": remote_path,
                "filename": filename,
                "payload": payload,
            }
        )


class FakeAS2DeliveryAdapter:
    def __init__(
        self,
        status_code: int = 200,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {
            "Content-Type": 'multipart/report; report-type=disposition-notification; boundary="----=_MDNBoundary"'
        }
        self.delivered: list[dict[str, object]] = []
        self.raise_on_deliver = False
        if body is not None:
            self.body = body
        else:
            self.body = (
                b"------=_MDNBoundary\r\n"
                b"Content-Type: text/plain; charset=us-ascii\r\n\r\n"
                b"The AS2 message has been processed.\r\n"
                b"------=_MDNBoundary\r\n"
                b"Content-Type: message/disposition-notification\r\n\r\n"
                b"Original-Message-ID: <msg-123>\r\n"
                b"Disposition: automatic-action/MDN-sent-automatically; processed\r\n"
                b"------=_MDNBoundary--\r\n"
            )

    async def deliver(
        self, url: str, body: bytes, headers: dict[str, str]
    ) -> tuple[int, dict[str, str], bytes]:
        self.delivered.append({"url": url, "body": body, "headers": headers})
        if self.raise_on_deliver:
            raise RuntimeError("Fake delivery failure")

        digest = hashlib.sha256(body).digest()
        mic = base64.b64encode(digest).decode("ascii") + ", sha256"

        resp_body = self.body
        if b"Received-content-MIC" not in resp_body:
            resp_body = resp_body.replace(
                b"Disposition: automatic-action/MDN-sent-automatically; processed\r\n",
                f"Disposition: automatic-action/MDN-sent-automatically; processed\r\nReceived-content-MIC: {mic}\r\n".encode(),
            )

        return self.status_code, self.headers, resp_body


class FakeVault:
    def __init__(self, secrets: dict[str, str] | None = None) -> None:
        self.secrets: dict[str, str] = secrets or {}

    async def get_secret(self, ref: str) -> str:
        if ref not in self.secrets:
            raise KeyError(f"FakeVault: unknown secret ref '{ref}'")
        return self.secrets[ref]

    async def retrieve_secret(self, ref: str) -> bytes:
        return (await self.get_secret(ref)).encode("utf-8")

    async def store_private_key(self, private_key_pem: bytes, category: str = "as2_key") -> str:
        ref = f"vault://{category}/{uuid.uuid4().hex}"
        self.secrets[ref] = private_key_pem.decode("utf-8")
        return ref

    async def delete_secret(self, ref: str) -> None:
        self.secrets.pop(ref, None)


class NullVault:
    async def get_secret(self, ref: str) -> str:
        raise AssertionError(f"NullVault.get_secret called unexpectedly with ref='{ref}'")


class FakeDataPlaneOutboxRepository:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []
        self.leased: dict[str, str] = {}
        self.processed: set[str] = set()
        self.failed: set[str] = set()

    async def append_event(
        self,
        tenant_id: str,
        event_type: str,
        payload: dict[str, JsonValue],
        idempotency_key: str | None = None,
    ) -> EventEnvelope:
        if idempotency_key is not None:
            for existing in self.events:
                if existing["idempotency_key"] == idempotency_key:
                    return EventEnvelope(
                        id=str(existing.get("id", generate_id(SystemIdPrefix.EVENT))),
                        source="edi",
                        event_type=event_type,
                        payload=payload,
                        idempotency_key=idempotency_key,
                        tenant_id=tenant_id,
                    )

        event_id = generate_id(SystemIdPrefix.EVENT)
        self.events.append(
            {
                "id": event_id,
                "idempotency_key": idempotency_key,
                "event_type": event_type,
                "payload": payload,
            }
        )
        return EventEnvelope(
            id=event_id,
            source="edi",
            event_type=event_type,
            payload=payload,
            idempotency_key=idempotency_key,
            tenant_id=tenant_id,
        )

    async def mark_completed(self, event_id: str, worker_id: str | None = None) -> None:
        _ = worker_id
        self.processed.add(event_id)

    async def claim_delivery_outbox_event(self, key_str: str) -> str | None:
        if key_str in self.processed or key_str in self.leased:
            return None
        owner_token = generate_id(SystemIdPrefix.GENERIC)
        self.leased[key_str] = owner_token
        return owner_token

    async def mark_delivery_success(self, key_str: str, owner_token: str) -> None:
        if self.leased.get(key_str) == owner_token:
            del self.leased[key_str]
            self.processed.add(key_str)

    async def mark_delivery_failure(self, key_str: str, owner_token: str) -> None:
        if self.leased.get(key_str) == owner_token:
            del self.leased[key_str]
            self.failed.add(key_str)


class FakeEdiMessageRepository:
    def __init__(self, backing: InMemoryRepositoryAdapter) -> None:
        self._backing = backing

    async def get_edi_message(
        self, trace_id: str, tenant_id: str | None = None
    ) -> EdiMessage | None:
        return await self._backing.get_edi_message(trace_id, tenant_id=tenant_id)

    async def find_outbound_for_ack_reconciliation(
        self,
        *,
        tenant_id: str,
        control_number: str,
        trading_partner_id: str | None = None,
        functional_group_id: str | None = None,
    ) -> EdiMessage | None:
        for trace_id in reversed(list(self._backing.edi_messages.keys())):
            msg = await self._backing.get_edi_message(trace_id, tenant_id=tenant_id)
            if msg is None or msg.direction != EdiDirection.OUTBOUND:
                continue
            if msg.status in (MessageStatus.FAILED, MessageStatus.ERROR):
                continue
            if trading_partner_id and msg.trading_partner_id != trading_partner_id:
                continue
            if outbound_message_matches_ack(
                msg.edi_data,
                msg.interchange_control_no,
                control_number=control_number,
                functional_group_id=functional_group_id,
            ):
                return msg
        return None

    async def get_edi_messages_by_traces(
        self, tenant_id: str, trace_ids: Sequence[str]
    ) -> Sequence[EdiMessage]:
        results: list[EdiMessage] = []
        for trace_id in trace_ids:
            msg = await self._backing.get_edi_message(trace_id, tenant_id=tenant_id)
            if msg is not None and msg.tenant_id == tenant_id:
                results.append(msg)
        return results

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[EdiMessage]:
        items: list[EdiMessage] = []
        for trace_id in list(self._backing.edi_messages.keys()):
            msg = await self._backing.get_edi_message(trace_id, tenant_id=tenant_id)
            if (
                msg is not None
                and msg.tenant_id == tenant_id
                and (
                    msg.original_trace_id == original_trace_id or msg.trace_id == original_trace_id
                )
                and msg.direction == direction
            ):
                items.append(msg)
        return items[:limit]

    async def save(self, aggregate: EdiMessage) -> Sequence[EventEnvelope]:
        return await self._backing.save(aggregate)

    async def save_all(self, aggregates: Sequence[EdiMessage]) -> Sequence[EventEnvelope]:
        envelopes: list[EventEnvelope] = []
        for agg in aggregates:
            envelopes.extend(await self._backing.save(agg))
        return envelopes

    async def flush_events(self, aggregate: EdiMessage) -> Sequence[EventEnvelope]:
        return await self._backing.flush_events(aggregate)

    async def update_edi_message_metadata(
        self,
        trace_id: str,
        gs_sender_id: str | None,
        gs_receiver_id: str | None,
        transaction_type: str | None,
    ) -> None:
        await self._backing.update_edi_message_metadata(
            trace_id, gs_sender_id or "", gs_receiver_id or "", transaction_type=transaction_type
        )

    async def update_edi_message_status(self, trace_id: str, status: MessageStatus) -> None:
        await self._backing.update_edi_message_status(trace_id, status)

    async def update_outbound_delivery_metadata(self, aggregate: EdiMessage) -> None:
        await self._backing.update_outbound_delivery_metadata(aggregate)

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        _ = tenant_id
        for trace_id in trace_ids:
            if trace_id in self._backing.edi_messages:
                curr = self._backing.edi_messages[trace_id].get("replay_count", 0)
                self._backing.edi_messages[trace_id]["replay_count"] = (
                    curr if isinstance(curr, int) else 0
                ) + 1


class FakeEdiJsonRepository:
    def __init__(self, backing: InMemoryRepositoryAdapter) -> None:
        self._backing = backing

    async def get_edi_json(self, trace_id: str, tenant_id: str | None = None) -> EdiJson | None:
        return await self._backing.get_edi_json(trace_id, tenant_id=tenant_id)

    async def get_edi_jsons_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[EdiJson]:
        return await self._backing.get_edi_jsons_by_trace_id(trace_id, tenant_id=tenant_id)

    async def get_edi_json_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> EdiJson | None:
        _ = (tenant_id, idempotency_key)
        return None

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[EdiJson]:
        results: list[EdiJson] = []
        for trace_id in list(self._backing.edi_json.keys()):
            model = await self._backing.get_edi_json(trace_id, tenant_id=tenant_id)
            if (
                model is not None
                and model.tenant_id == tenant_id
                and (
                    model.original_trace_id == original_trace_id
                    or model.trace_id == original_trace_id
                )
                and model.direction == direction
            ):
                results.append(model)
        return results[:limit]

    async def save(self, aggregate: EdiJson) -> Sequence[EventEnvelope]:
        return await self._backing.save_json(aggregate)

    async def flush_events(self, aggregate: EdiJson) -> Sequence[EventEnvelope]:
        return await self._backing.flush_events(aggregate)

    async def update_edi_json_routing_metadata(
        self,
        trace_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        account_id: str | None = None,
        account_name: str | None = None,
        standard: str | None = None,
        doc_index: int | None = None,
        record_id: str | None = None,
    ) -> None:
        await self._backing.update_edi_json_routing_metadata(
            trace_id,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            account_id=account_id,
            account_name=account_name,
            standard=standard,
            doc_index=doc_index,
            record_id=record_id,
        )

    async def update_edi_json_status(self, trace_id: str, status: MessageStatus) -> None:
        await self._backing.update_edi_json_status(trace_id, status)

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        _ = tenant_id
        for trace_id in trace_ids:
            if trace_id in self._backing.edi_json:
                curr = self._backing.edi_json[trace_id].get("replay_count", 0)
                self._backing.edi_json[trace_id]["replay_count"] = (
                    curr if isinstance(curr, int) else 0
                ) + 1


class FakeBusinessJsonRepository:
    def __init__(self, backing: InMemoryRepositoryAdapter) -> None:
        self._backing = backing

    async def get_by_id(self, tenant_id: str, business_json_id: str) -> BusinessJson | None:
        item = self._backing.business_json.get(business_json_id)
        if item is not None and (not item.tenant_id or item.tenant_id == tenant_id):
            return item
        return None

    async def get_by_trace_id(
        self, trace_id: str, tenant_id: str | None = None
    ) -> list[BusinessJson]:
        items = [
            b
            for b in self._backing.business_json.values()
            if b.trace_id == trace_id and (tenant_id is None or b.tenant_id == tenant_id)
        ]
        return sorted(items, key=lambda b: (b.doc_index, b.created_at))

    async def get_by_idempotency_key(
        self, tenant_id: str, idempotency_key: str
    ) -> BusinessJson | None:
        for b in self._backing.business_json.values():
            if (
                b.tenant_id == tenant_id
                and b.business_metadata
                and b.business_metadata.get("_idempotency_key") == idempotency_key
            ):
                return b
        return None

    async def list_by_original_trace_id(
        self,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        limit: int = 50,
    ) -> Sequence[BusinessJson]:
        results = [
            b
            for b in self._backing.business_json.values()
            if b.tenant_id == tenant_id
            and (b.original_trace_id == original_trace_id or b.trace_id == original_trace_id)
            and b.direction == direction
        ]
        return results[:limit]

    async def save(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]:
        self._backing.business_json[aggregate.id] = aggregate
        await self._backing.save_events_for(aggregate)
        return []

    async def flush_events(self, aggregate: BusinessJson) -> Sequence[EventEnvelope]:
        return await self._backing.flush_events(aggregate)

    async def update_routing_metadata(
        self,
        trace_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        account_id: str | None = None,
        account_name: str | None = None,
        standard: str | None = None,
        doc_index: int | None = None,
        record_id: str | None = None,
    ) -> None:
        for b in self._backing.business_json.values():
            if b.trace_id != trace_id:
                continue
            if doc_index is not None and b.doc_index != doc_index:
                continue
            if record_id is not None and b.id != record_id:
                continue
            if trading_partner_id is not None:
                b.trading_partner_id = trading_partner_id
            if partner_account_id is not None:
                b.partner_account_id = partner_account_id
            if account_id is not None:
                b.account_id = account_id
            if account_name is not None:
                b.account_name = account_name
            if standard is not None:
                b.standard = standard

    async def update_status(
        self,
        trace_id: str,
        status: MessageStatus,
        *,
        status_message: str | None = None,
        error_code: str | None = None,
        error_details: JsonDict | None = None,
    ) -> None:
        for b in self._backing.business_json.values():
            if b.trace_id == trace_id:
                b.status = status
                if status not in (MessageStatus.FAILED, MessageStatus.ERROR):
                    b.status_message = status_message
                    b.error_code = error_code
                    b.error_details = error_details
                else:
                    if status_message is not None:
                        b.status_message = status_message
                    if error_code is not None:
                        b.error_code = error_code
                    if error_details is not None:
                        b.error_details = error_details

    async def update_non_failed_status(self, trace_id: str, status: MessageStatus) -> None:
        for b in self._backing.business_json.values():
            if b.trace_id == trace_id and b.status not in (
                MessageStatus.FAILED,
                MessageStatus.ERROR,
            ):
                b.status = status

    async def increment_replay_count(self, tenant_id: str, trace_ids: Sequence[str]) -> None:
        for b in self._backing.business_json.values():
            if b.tenant_id == tenant_id and b.trace_id in trace_ids:
                b.replay_count += 1


class FakeDataPlaneEdiEnvelopeRepository:
    def __init__(self, backing: InMemoryRepositoryAdapter) -> None:
        self._backing = backing

    async def save(self, aggregate: EdiEnvelope) -> None:
        self._backing.edi_envelopes[aggregate.id] = {
            "id": aggregate.id,
            "tenant_id": aggregate.tenant_id,
            "trading_partner_id": aggregate.trading_partner_id,
            "name": aggregate.name,
            "standard": aggregate.standard.value,
            "version": aggregate.version,
            "usage_indicator": aggregate.usage_indicator.value,
            "interchange_sender_qualifier": aggregate.interchange_sender_qualifier,
            "interchange_sender_id": aggregate.interchange_sender_id,
            "interchange_receiver_qualifier": aggregate.interchange_receiver_qualifier,
            "interchange_receiver_id": aggregate.interchange_receiver_id,
            "gs_sender_id": aggregate.gs_sender_id,
            "gs_receiver_id": aggregate.gs_receiver_id,
            "syntax_identifier": aggregate.syntax_identifier,
            "segment_terminator": aggregate.segment_terminator,
            "element_separator": aggregate.element_separator,
            "subelement_separator": aggregate.subelement_separator,
            "created_at": aggregate.created_at,
            "updated_at": aggregate.updated_at,
        }

    async def get_by_id(self, tenant_id: str, envelope_id: str) -> EdiEnvelope | None:
        raw = self._backing.edi_envelopes.get(envelope_id)
        if not raw:
            return None
        env = _edi_envelope_from_dict(raw)
        if env is not None and env.tenant_id and env.tenant_id != tenant_id:
            return None
        return env

    async def list_by_tenant(self, tenant_id: str) -> list[EdiEnvelope]:
        return await self._backing.list_by_tenant(tenant_id)

    async def list_by_partner(self, tenant_id: str, trading_partner_id: str) -> list[EdiEnvelope]:
        return await self._backing.list_by_partner(tenant_id, trading_partner_id)


class InMemoryPartnerAccountRepository:
    def __init__(self, backing: InMemoryRepositoryAdapter) -> None:
        self._backing = backing

    async def save(self, account: PartnerAccount) -> None:
        self._backing.partner_accounts[account.id] = {
            "id": account.id,
            "tenant_id": account.tenant_id,
            "trading_partner_id": account.trading_partner_id,
            "account_id": account.account_id,
            "name": account.name,
            "status": account.status.value,
            "created_at": account.created_at,
            "updated_at": account.updated_at,
            "deleted_at": account.deleted_at,
        }

    async def delete(self, account: PartnerAccount) -> None:
        if account.id in self._backing.partner_accounts:
            self._backing.partner_accounts[account.id]["deleted_at"] = datetime.now(UTC)

    async def get_by_id(self, tenant_id: str, partner_account_id: str) -> PartnerAccount | None:
        raw = self._backing.partner_accounts.get(partner_account_id)
        acct = _partner_account_from_dict(raw)
        if acct is None or acct.deleted_at is not None:
            return None
        if acct.tenant_id and acct.tenant_id != tenant_id:
            return None
        return acct

    async def get_by_account_id(self, tenant_id: str, account_id: str) -> PartnerAccount | None:
        norm = account_id.strip().lower()
        for raw in self._backing.partner_accounts.values():
            acct = _partner_account_from_dict(raw)
            if (
                acct is not None
                and acct.deleted_at is None
                and (not acct.tenant_id or acct.tenant_id == tenant_id)
                and acct.account_id.strip().lower() == norm
            ):
                return acct
        return None

    async def list_accounts(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> list[PartnerAccount]:
        results: list[PartnerAccount] = []
        for raw in self._backing.partner_accounts.values():
            acct = _partner_account_from_dict(raw)
            if (
                acct is not None
                and acct.deleted_at is None
                and (not acct.tenant_id or acct.tenant_id == tenant_id)
                and (trading_partner_id is None or acct.trading_partner_id == trading_partner_id)
            ):
                results.append(acct)
        return results

    async def is_in_use(self, tenant_id: str, partner_account_id: str) -> bool:
        return any(
            r.get("tenant_id") == tenant_id and r.get("partner_account_id") == partner_account_id
            for r in self._backing.routes
        )


class FakeTransactionQueryRepository(TransactionQueryRepositoryPort):
    def __init__(self) -> None:
        self.items: list[TransactionSummary] = []

    async def list_transactions(self, criteria: TransactionListCriteria) -> TransactionPage:
        filtered = list(self.items)
        if criteria.directions:
            allowed = {d.upper() for d in criteria.directions}
            filtered = [i for i in filtered if i.direction.upper() in allowed]
        if criteria.statuses:
            allowed_statuses = set(criteria.statuses)
            filtered = [i for i in filtered if i.overall_status in allowed_statuses]
        if criteria.trading_partner_ids:
            allowed_partners = set(criteria.trading_partner_ids)
            filtered = [i for i in filtered if i.trading_partner_id in allowed_partners]
        if criteria.transaction_types:
            allowed_types = set(criteria.transaction_types)
            filtered = [i for i in filtered if i.transaction_type in allowed_types]
        if criteria.created_after is not None:
            filtered = [
                i for i in filtered if i.created_at.astimezone(UTC) >= criteria.created_after
            ]
        if criteria.created_before is not None:
            filtered = [
                i for i in filtered if i.created_at.astimezone(UTC) < criteria.created_before
            ]
        if criteria.search and criteria.search.strip():
            q = criteria.search.strip().lower()
            filtered = [
                i
                for i in filtered
                if q in i.trace_id.lower()
                or (i.business_reference and q in i.business_reference.lower())
                or (i.trading_partner_name and q in i.trading_partner_name.lower())
                or (i.account_id and q in i.account_id.lower())
                or (i.sender_id and q in i.sender_id.lower())
            ]
        total = len(filtered)
        page_items = tuple(filtered[criteria.offset : criteria.offset + criteria.limit])
        return TransactionPage(
            items=page_items,
            total_count=total,
            limit=criteria.limit,
            offset=criteria.offset,
        )

    async def get_dashboard_summary(
        self, criteria: TransactionDashboardCriteria
    ) -> TransactionDashboardSummary:
        in_window = [
            item
            for item in self.items
            if criteria.created_after <= item.created_at.astimezone(UTC) <= criteria.created_before
        ]
        delivered = sum(1 for i in in_window if i.overall_status in SUCCEEDED_OVERALL_STATUSES)
        failed = sum(1 for i in in_window if i.overall_status == TransactionOverallStatus.FAILED)
        in_progress = sum(
            1 for i in in_window if i.overall_status == TransactionOverallStatus.IN_PROGRESS
        )
        stalled = sum(
            1
            for i in in_window
            if i.overall_status == TransactionOverallStatus.IN_PROGRESS
            and i.created_at.astimezone(UTC) <= criteria.stalled_cutoff
        )
        inbound = sum(1 for i in in_window if i.direction.upper() == EdiDirection.INBOUND.value)
        outbound = sum(1 for i in in_window if i.direction.upper() == EdiDirection.OUTBOUND.value)
        replayed = sum(1 for i in in_window if i.replay_count > 0)

        kpis = DashboardKpis(
            total_transactions=len(in_window),
            inbound_count=inbound,
            outbound_count=outbound,
            delivered_count=delivered,
            failed_count=failed,
            in_progress_count=in_progress,
            stalled_count=stalled,
            replayed_count=replayed,
            success_rate_pct=compute_success_rate_pct(delivered, failed),
            failed_by_stage=StageFailureBreakdown(
                ingest=sum(1 for i in in_window if i.failed_stage == TransactionStageName.INGEST),
                transform=sum(
                    1 for i in in_window if i.failed_stage == TransactionStageName.TRANSFORM
                ),
                delivery=sum(
                    1 for i in in_window if i.failed_stage == TransactionStageName.DELIVERY
                ),
            ),
        )

        by_doc: dict[str, list[TransactionSummary]] = {}
        for item in in_window:
            key = (item.transaction_type or "").strip() or UNKNOWN_TRANSACTION_TYPE
            by_doc.setdefault(key, []).append(item)

        sorted_docs = sorted(
            by_doc.items(),
            key=lambda kv: (-len(kv[1]), kv[0]),
        )
        doc_types = tuple(
            DocumentTypeBreakdownItem(
                transaction_type=doc_type,
                total_count=len(doc_items),
                inbound_count=sum(
                    1 for i in doc_items if i.direction.upper() == EdiDirection.INBOUND.value
                ),
                outbound_count=sum(
                    1 for i in doc_items if i.direction.upper() == EdiDirection.OUTBOUND.value
                ),
                delivered_count=sum(
                    1 for i in doc_items if i.overall_status in SUCCEEDED_OVERALL_STATUSES
                ),
                failed_count=sum(
                    1 for i in doc_items if i.overall_status == TransactionOverallStatus.FAILED
                ),
                in_progress_count=sum(
                    1 for i in doc_items if i.overall_status == TransactionOverallStatus.IN_PROGRESS
                ),
            )
            for doc_type, doc_items in sorted_docs[: criteria.doc_type_limit]
        )
        top_chart_doc_types = tuple(
            doc_type for doc_type, _ in sorted_docs[: criteria.chart_doc_type_limit]
        )

        by_bucket: dict[datetime, list[TransactionSummary]] = {}
        for item in in_window:
            bucket_dt = truncate_to_utc_bucket(item.created_at, criteria.granularity)
            by_bucket.setdefault(bucket_dt, []).append(item)

        bucket_step = get_bucket_step(criteria.granularity)
        volume_buckets: list[VolumeSeriesBucket] = []
        for bucket_start in criteria.bucket_starts:
            bucket_items = by_bucket.get(bucket_start, [])
            doc_counts: dict[str, int] = {}
            for item in bucket_items:
                key = (item.transaction_type or "").strip() or UNKNOWN_TRANSACTION_TYPE
                doc_counts[key] = doc_counts.get(key, 0) + 1
            volume_buckets.append(
                VolumeSeriesBucket(
                    bucket_start=bucket_start,
                    bucket_end=bucket_start + bucket_step,
                    total=len(bucket_items),
                    inbound=sum(
                        1 for i in bucket_items if i.direction.upper() == EdiDirection.INBOUND.value
                    ),
                    outbound=sum(
                        1
                        for i in bucket_items
                        if i.direction.upper() == EdiDirection.OUTBOUND.value
                    ),
                    delivered=sum(
                        1 for i in bucket_items if i.overall_status in SUCCEEDED_OVERALL_STATUSES
                    ),
                    failed=sum(
                        1
                        for i in bucket_items
                        if i.overall_status == TransactionOverallStatus.FAILED
                    ),
                    in_progress=sum(
                        1
                        for i in bucket_items
                        if i.overall_status == TransactionOverallStatus.IN_PROGRESS
                    ),
                    by_document_type=fold_bucket_document_types(
                        doc_counts,
                        top_doc_types=top_chart_doc_types,
                    ),
                )
            )

        attention_items = sorted(
            [
                i
                for i in in_window
                if i.overall_status == TransactionOverallStatus.FAILED
                or (
                    i.overall_status == TransactionOverallStatus.IN_PROGRESS
                    and i.created_at.astimezone(UTC) <= criteria.stalled_cutoff
                )
            ],
            key=lambda i: (
                0 if i.overall_status == TransactionOverallStatus.FAILED else 1,
                -i.created_at.timestamp(),
            ),
        )[: criteria.recent_limit]

        recent_items = sorted(
            in_window,
            key=lambda i: -i.created_at.timestamp(),
        )[: criteria.recent_limit]

        return TransactionDashboardSummary(
            window=criteria.window,
            granularity=criteria.granularity,
            window_start=criteria.created_after,
            window_end=criteria.created_before,
            stalled_threshold_minutes=criteria.stalled_threshold_minutes,
            kpis=kpis,
            volume_series=tuple(volume_buckets),
            document_types=doc_types,
            attention_transactions=tuple(attention_items),
            recent_transactions=tuple(recent_items),
        )


class FakeDataPlaneUnitOfWork:
    def __init__(
        self,
        repository: InMemoryRepositoryAdapter | None = None,
        outbox: FakeDataPlaneOutboxRepository | None = None,
    ) -> None:
        self.repository = repository or InMemoryRepositoryAdapter()
        self.edi_messages = FakeEdiMessageRepository(self.repository)
        self.edi_jsons = FakeEdiJsonRepository(self.repository)
        self.business_jsons = FakeBusinessJsonRepository(self.repository)
        self.api_gateway_receipts = FakeApiGatewayRepository()
        self.ack_receipts = FakeAckReceiptRepository()
        self.transactions = FakeTransactionQueryRepository()
        self.traces = InMemoryTraceRepository()
        self.outbound_routes = self.repository
        self.inbound_routes = self.repository
        self.edi_envelopes = FakeDataPlaneEdiEnvelopeRepository(self.repository)
        self.partner_accounts = InMemoryPartnerAccountRepository(self.repository)
        self.local_as2_profiles = self.repository
        self.trading_partners = self.repository
        self.as2_connections = self.repository
        self.sftp_connections = self.repository
        self.webhooks = self.repository
        self.outbox = outbox or FakeDataPlaneOutboxRepository()
        self.repository.outbox_repo = self.outbox
        self.repository.trace_repo = self.traces
        self.committed = False
        self.rolled_back = False
        self.processed_idempotency_keys: set[tuple[str, str]] = set()

    async def __aenter__(self) -> FakeDataPlaneUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: object | None,
    ) -> None:
        if exc_type is not None:
            await self.rollback()

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        if not tenant_id or not idempotency_key:
            return True
        key = (tenant_id, idempotency_key)
        if key in self.processed_idempotency_keys:
            return False
        self.processed_idempotency_keys.add(key)
        return True

    async def has_been_processed(self, tenant_id: str, idempotency_key: str) -> bool:
        if not tenant_id or not idempotency_key:
            return False
        return (tenant_id, idempotency_key) in self.processed_idempotency_keys

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        if tenant_id and idempotency_key:
            self.processed_idempotency_keys.discard((tenant_id, idempotency_key))


class FakeControlPlaneUnitOfWork:
    def __init__(self, repository: InMemoryRepositoryAdapter) -> None:
        self.repository = repository
        self.inbound_routes = repository
        self.outbound_routes = repository
        self.edi_envelopes = repository
        self.webhooks = repository
        self.local_as2_profiles = repository
        self.trading_partners = repository
        self.partner_accounts = InMemoryPartnerAccountRepository(repository)
        self.as2_connections = repository
        self.sftp_connections = repository

    async def __aenter__(self) -> FakeControlPlaneUnitOfWork:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: object | None,
    ) -> None:
        pass


class FakeApiGatewayRepository(ApiGatewayRepositoryPort):
    def __init__(self) -> None:
        self.api_gateway: dict[str, dict[str, JsonValue]] = {}

    async def save(self, receipt: ApiGatewayReceipt) -> str:
        trace_id = receipt.trace_id or str(uuid.uuid4())
        record_id = receipt.id or str(uuid.uuid4())
        self.api_gateway[trace_id] = {
            "id": record_id,
            "trace_id": trace_id,
            "tenant_id": receipt.tenant_id,
            "direction": receipt.direction.value if receipt.direction else None,
            "status": receipt.status.value if receipt.status else None,
            "transaction_type": receipt.transaction_type,
            "webhook_url": receipt.webhook_url,
            "http_status_code": receipt.http_status_code,
            "payload": receipt.payload,
            "response": receipt.response,
            "error_code": receipt.error_code,
            "error_details": receipt.error_details,
        }
        return record_id

    async def get_api_gateways_by_trace_id(
        self, tenant_id: str, trace_id: str
    ) -> list[ApiGatewayReceipt]:
        data = self.api_gateway.get(trace_id)
        if not data:
            return []
        if data.get("tenant_id") and data.get("tenant_id") != tenant_id:
            return []
        raw_dir = data.get("direction")
        raw_status = data.get("status")
        raw_http = data.get("http_status_code")
        return [
            ApiGatewayReceipt(
                id=str(data.get("id") or str(uuid.uuid4())),
                tenant_id=tenant_id,
                trace_id=trace_id,
                direction=EdiDirection(str(raw_dir)) if raw_dir else EdiDirection.INBOUND,
                status=MessageStatus(str(raw_status)) if raw_status else MessageStatus.PENDING,
                transaction_type=_opt_str(data.get("transaction_type")),
                webhook_url=_opt_str(data.get("webhook_url")),
                http_status_code=raw_http if isinstance(raw_http, int) else None,
                payload=data.get("payload"),
                response=_opt_str(data.get("response")),
            )
        ]

    async def get_api_gateways_by_trace_ids(
        self, tenant_id: str, trace_ids: Sequence[str]
    ) -> dict[str, list[ApiGatewayReceipt]]:
        grouped: dict[str, list[ApiGatewayReceipt]] = {}
        for tid in trace_ids:
            items = await self.get_api_gateways_by_trace_id(tenant_id, tid)
            if items:
                grouped[tid] = items
        return grouped

    async def update_api_payload_status(
        self,
        trace_id: str,
        status: MessageStatus,
        webhook_url: str | None = None,
        http_status_code: int | None = None,
        response: str | None = None,
        error_code: str | None = None,
        error_details: JsonDict | None = None,
        record_id: str | None = None,
    ) -> None:
        _ = (error_code, error_details, record_id)
        if trace_id in self.api_gateway:
            self.api_gateway[trace_id]["status"] = status.value
            if webhook_url is not None:
                self.api_gateway[trace_id]["webhook_url"] = webhook_url
            if http_status_code is not None:
                self.api_gateway[trace_id]["http_status_code"] = http_status_code
            if response is not None:
                self.api_gateway[trace_id]["response"] = response


class FakeAckReceiptRepository(AckReceiptRepositoryPort):
    def __init__(self) -> None:
        self.receipts: dict[str, AckReceipt] = {}

    async def save(self, receipt: AckReceipt) -> AckReceipt:
        self.receipts[receipt.id] = receipt
        return receipt

    async def save_inbound_idempotent(self, receipt: AckReceipt) -> bool:
        ctrl_key = receipt.control_number or ""
        for existing in self.receipts.values():
            if (
                existing.tenant_id == receipt.tenant_id
                and existing.trace_id == receipt.trace_id
                and existing.ack_trace_id == receipt.ack_trace_id
                and existing.direction == EdiDirection.INBOUND
                and (existing.control_number or "") == ctrl_key
            ):
                return False
        self.receipts[receipt.id] = receipt
        return True

    async def get_by_trace_id(self, tenant_id: str, trace_id: str) -> Sequence[AckReceipt]:
        return [
            r for r in self.receipts.values() if r.tenant_id == tenant_id and r.trace_id == trace_id
        ]

    async def get_all_by_ack_trace_id(
        self, tenant_id: str, ack_trace_id: str
    ) -> Sequence[AckReceipt]:
        return [
            r
            for r in self.receipts.values()
            if r.tenant_id == tenant_id and r.ack_trace_id == ack_trace_id
        ]

    async def get_by_ack_trace_id(self, tenant_id: str, ack_trace_id: str) -> AckReceipt | None:
        rows = await self.get_all_by_ack_trace_id(tenant_id, ack_trace_id)
        return rows[0] if rows else None

    async def get_by_trace_and_ack_trace(
        self,
        tenant_id: str,
        trace_id: str,
        ack_trace_id: str,
        direction: EdiDirection,
    ) -> AckReceipt | None:
        return next(
            (
                r
                for r in self.receipts.values()
                if r.tenant_id == tenant_id
                and r.trace_id == trace_id
                and r.ack_trace_id == ack_trace_id
                and r.direction == direction
            ),
            None,
        )

    async def update_status_by_ack_trace_id(
        self,
        tenant_id: str,
        ack_trace_id: str,
        status: AckReceiptStatus,
    ) -> None:
        for receipt in self.receipts.values():
            if (
                receipt.tenant_id == tenant_id
                and receipt.ack_trace_id == ack_trace_id
                and receipt.direction == EdiDirection.OUTBOUND
            ):
                receipt.status = status
                break
